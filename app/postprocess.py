"""Causal playback correction. State follows the selected parent, never a global cursor."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import io
import logging
import multiprocessing
import os
from pathlib import Path
import subprocess
import threading
import time

import cv2 as cv
import numpy as np

from . import handoff, storage

VERSION = b'color-soft-v2'
LEVELS = np.arange(256)[:, None]
KERNEL = cv.getGaussianKernel(49, 8, cv.CV_32F)
LOG = logging.getLogger('uvicorn.error')


def enabled():
    return os.getenv('H3_POSTPROCESS', '1') == '1'


def paths(payload, tail):
    if not enabled() or payload.get('_handoff') != 'latent':
        return None
    parent = payload.get('_context')
    dest = handoff.context_path(tail, 'latent')
    return (Path(parent).with_suffix('.soft.npz') if parent else None,
            dest.with_suffix('.soft.npz'))


class Shot:
    def __init__(self, parent=None):
        self.count = self.cuts = 0
        self.previous = None
        self.reference = np.zeros((2, 3))
        self.edge_ref = self.edge_avg = None
        self.light_guard = 0
        if parent and parent.is_file():
            with np.load(parent, allow_pickle=False) as state:
                self.count = int(state['count'])
                self.previous = state['previous']
                self.reference = state['reference']
                edges = state.get('edges')
                if edges is not None and edges.size:
                    self.edge_ref, self.edge_avg = edges

    def save(self, path):
        data = io.BytesIO()
        edges = [] if self.edge_ref is None else [self.edge_ref, self.edge_avg]
        np.savez(data, count=self.count, previous=self.previous, reference=self.reference, edges=edges)
        path.parent.mkdir(parents=True, exist_ok=True)
        storage.atomic_bytes(path, data.getvalue())

    def measure(self, frame):
        return self.advance(*features(frame))

    def advance(self, small, edges):
        if self.previous is not None and sum(cv.mean(cv.absdiff(small, self.previous))[:3]) > 3*255*.22:
            self.count = 0
            self.cuts += 1
            self.edge_ref = self.edge_avg = None
        self.previous = small
        mean, std = (x.ravel() for x in cv.meanStdDev(small))
        i = self.count
        self.count += 1
        if i < 12:
            self.reference += (np.array([mean, std]) - self.reference) / self.count
            if self.edge_ref is None:
                self.edge_ref = edges
            self.edge_ref += (edges-self.edge_ref)/self.count
            self.edge_avg = self.edge_ref
            return None, 0.

        # Channel-independent affine match in 8-bit display space. No tone curve.
        target, spread = self.reference
        diff = target - mean
        # A lighting or colour change may be gradual and never trigger the cut detector.
        strength = .5 * min(1., max(0., (40. - np.abs(diff).max()) / 20.))
        self.light_guard += int(strength < .5)
        delta = strength * (np.clip((spread + 6.375) / (std + 6.375), .8, 1.25) - 1)
        shift = strength * np.clip(diff, -30.6, 30.6)
        lut = LEVELS + (LEVELS - mean) * delta + shift
        weight = .20 * min(1., max(0., (i - 118) / 833))
        # Keep the full ramp for over-sharpened chains. Don't progressively blur
        # an already soft picture. Older v1 parents have no edge reference.
        if self.edge_ref is not None:
            self.edge_avg += (edges-self.edge_avg)/36.
            weight = min(weight, max(0., (self.edge_avg - self.edge_ref) * .025))
        return np.clip(np.rint(lut), 0, 255).astype('uint8')[:, None, :], weight


def features(frame):
    small = cv.resize(frame, (48, 48), interpolation=cv.INTER_AREA)
    y = cv.cvtColor(frame, cv.COLOR_BGR2GRAY)
    grad = cv.magnitude(cv.Sobel(y, cv.CV_32F, 1, 0), cv.Sobel(y, cv.CV_32F, 0, 1))
    return small, 100. * cv.countNonZero(cv.compare(grad, 100, cv.CMP_GT)) / y.size


def transform(frame, lut, weight):
    if lut is None:
        return frame
    matched = cv.LUT(frame, lut)
    if not weight:
        return matched
    base = cv.sepFilter2D(matched, -1, KERNEL, KERNEL, borderType=cv.BORDER_REPLICATE)
    return cv.addWeighted(matched, 1-weight, base, weight, 0)


def prepare(frame):
    bgr = cv.cvtColor(frame.to_ndarray(format='yuv420p'), cv.COLOR_YUV2BGR_I420)
    start = time.perf_counter()
    stats = features(bgr)
    return bgr, stats, time.perf_counter() - start


def timed_transform(*args):
    start = time.perf_counter()
    result = transform(*args)
    return result, time.perf_counter() - start


def _encode(src, state, drop, fps, target, audio, output):
    """Stream kept frames into the original encoder. Only the original input supplies audio."""
    import av
    parent, dest = state
    shot = Shot(parent)
    start = shot.count
    count = 0
    elapsed = 0.
    with av.open(str(src)) as source:
        stream = source.streams.video[0]
        stream.thread_type = 'AUTO'
        stream.thread_count = 3
        geometry = f'{stream.width}x{stream.height}'
        args = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'rawvideo',
                '-pix_fmt', 'bgr24', '-s', geometry, '-r', str(fps), '-i', 'pipe:0',
                '-i', str(src), '-map', '0:v:0', '-map', '1:a:0?', *audio, *output]
        inputs, pending = deque(), deque()

        def write_next():
            result, duration = pending.popleft().result()
            proc.stdin.write(memoryview(result).cast('B'))
            return duration

        def process_next():
            bgr, stats, duration = inputs.popleft().result()
            before = time.perf_counter()
            params = shot.advance(*stats)
            duration += time.perf_counter() - before
            pending.append(pool.submit(timed_transform, bgr, *params))
            if len(pending) == 6:
                duration += write_next()
            return duration

        # Only stateless pixel work can run out of order. Both queues drain in PTS order.
        with subprocess.Popen(args, stdin=subprocess.PIPE) as proc, ThreadPoolExecutor(4) as pool:
            for index, frame in enumerate(source.decode(stream)):
                if index in drop:
                    continue
                inputs.append(pool.submit(prepare, frame))
                count += 1
                if len(inputs) == 5:
                    elapsed += process_next()
            while inputs:
                elapsed += process_next()
            while pending:
                elapsed += write_next()
        if proc.returncode or not count or count != (target or stream.frames or count):
            raise RuntimeError(f'publication failed: code={proc.returncode}, frames={count}')
    shot.save(dest)
    return dict(start=start, end=shot.count, frames=count, cuts=shot.cuts, light_guard=shot.light_guard,
                ms_per_frame=round(1000*elapsed/count, 3))


# One CPU worker per Web process. Only filenames, encoder options and a small
# result cross the pipe. The child owns no copy of the parent's end, so even
# a forced Web stop on Windows delivers EOF. Offline callers run in process.
_lock = threading.Lock()
_worker = None


def _serve(pipe):
    cv.setNumThreads(1)
    with pipe:
        while True:
            try:
                args = pipe.recv()
            except (EOFError, OSError):
                return
            try:
                result = _encode(*args)
            except Exception as exc:
                result = {'error': f'{type(exc).__name__}: {exc}'}
            try:
                pipe.send(result)
            except OSError:
                return


def start():
    global _worker
    if not enabled() or handoff.mode() != 'latent':
        return
    with _lock:
        if _worker is not None:
            return
        ctx = multiprocessing.get_context('spawn')
        parent, child = ctx.Pipe()
        proc = ctx.Process(target=_serve, args=(child,), name='h3-publication', daemon=True)
        try:
            proc.start()
            _worker = proc, parent
        except Exception:
            parent.close()
            LOG.exception('postprocess_worker_start_failed')
        finally:
            child.close()


def _close():
    global _worker
    if _worker is not None:
        proc, pipe = _worker
        _worker = None
        pipe.close()
        proc.join(2)
        if proc.is_alive():
            proc.terminate()
            proc.join(2)
        proc.close()


def stop():
    with _lock:
        _close()


def encode(*args):
    with _lock:
        if _worker is not None:
            _, pipe = _worker
            try:
                pipe.send(args)
                if not pipe.poll(8):
                    raise TimeoutError('postprocess timed out')
                result = pipe.recv()
            except (OSError, EOFError):
                _close()
                raise
            if 'error' in result:
                raise RuntimeError(result['error'])
            return result
    return _encode(*args)
