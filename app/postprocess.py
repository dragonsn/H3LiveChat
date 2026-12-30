"""Causal playback correction. State follows the selected parent, never a global cursor."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from fractions import Fraction
import io
import logging
import multiprocessing
import os
from pathlib import Path
from queue import Full, Queue
import subprocess
import threading
import time

import cv2 as cv
import numpy as np

from . import handoff, storage

VERSION = b'color-soft-v2'
LEVELS = np.arange(256)[:, None]
KERNEL = cv.getGaussianKernel(49, 8, cv.CV_32F)
SOFT_START = 118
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


def with_tail(post, path):
    from . import engine
    # The model grid belongs to the Web process. The worker survives a switch.
    return (*post, (path, engine.resolution))


def _save_tail(frame, path, size):
    """Convert the native frame itself, before color correction or frame removal."""
    from . import media, latent
    started = time.perf_counter()
    raw = frame.to_ndarray(format='bgr24')
    media.write_png(path, latent.fit_reference(raw, size))
    return round(1000 * (time.perf_counter() - started), 3)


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
        weight = .20 * min(1., max(0., (i - SOFT_START) / 833))
        # Keep the full ramp for over-sharpened chains. Don't progressively blur
        # an already soft picture. Older v1 parents have no edge reference.
        if self.edge_ref is not None:
            self.edge_avg += (edges-self.edge_avg)/36.
            weight = min(weight, max(0., (self.edge_avg - self.edge_ref) * .025))
        return np.clip(np.rint(lut), 0, 255).astype('uint8')[:, None, :], weight


def edge_mask(y):
    """Test the original Sobel magnitude threshold on an 8-bit grayscale picture."""
    if y.dtype == np.uint8 and os.getenv('H3_INTEGER_EDGES', '1') == '1':
        # A 3x3 derivative is an integer in [-1020, 1020]. Saturation at
        # 32767 preserves the strict squared-magnitude test against 10000.
        dx = cv.Sobel(y, cv.CV_16S, 1, 0)
        dy = cv.Sobel(y, cv.CV_16S, 0, 1)
        cv.multiply(dx, dx, dst=dx)
        cv.multiply(dy, dy, dst=dy)
        cv.add(dx, dy, dst=dx)
        return cv.compare(dx, 10000, cv.CMP_GT)
    grad = cv.magnitude(cv.Sobel(y, cv.CV_32F, 1, 0), cv.Sobel(y, cv.CV_32F, 0, 1))
    return cv.compare(grad, 100, cv.CMP_GT)


def features(frame):
    small = cv.resize(frame, (48, 48), interpolation=cv.INTER_AREA)
    y = cv.cvtColor(frame, cv.COLOR_BGR2GRAY)
    return small, 100. * cv.countNonZero(edge_mask(y)) / y.size


def transform(frame, lut, weight):
    if lut is None:
        return frame
    matched = cv.LUT(frame, lut)
    if not weight:
        return matched
    base = cv.sepFilter2D(matched, -1, KERNEL, KERNEL, borderType=cv.BORDER_REPLICATE)
    return cv.addWeighted(matched, 1-weight, base, weight, 0)


def prepare(frame, color_only=False):
    bgr = cv.cvtColor(frame.to_ndarray(format='yuv420p'), cv.COLOR_YUV2BGR_I420)
    start = time.perf_counter()
    stats = (cv.resize(bgr, (48, 48), interpolation=cv.INTER_AREA), 0.) if color_only else features(bgr)
    return bgr, stats, time.perf_counter() - start


_converters = threading.local()


def _video_frame(bgr):
    """Apply the same swscale flags as the FFmpeg publication filter."""
    import av
    from av.video.reformatter import Interpolation as Flags, VideoReformatter
    if not hasattr(_converters, 'scale'):
        _converters.scale = VideoReformatter()
    frame = av.VideoFrame.from_numpy_buffer(bgr, format='bgr24')
    return _converters.scale.reformat(frame, format='yuv420p',
        interpolation=Flags.LANCZOS | Flags.ACCURATE_RND | Flags.FULL_CHR_H_INT)


def timed_transform(native, *args):
    start = time.perf_counter()
    result = transform(*args)
    elapsed = time.perf_counter() - start
    return (_video_frame(result) if native else result), elapsed


@contextmanager
def _av_writer(src, size, fps, audio, output):
    """Give each codec a single owner. Only the mux thread writes packets."""
    import av
    from .media import _head_audio
    width, height = size
    options = dict(zip(output[:-1:2], output[1:-1:2], strict=True))
    expected = {'-vf', '-c:v', '-preset', '-crf', '-pix_fmt', '-g', '-c:a', '-b:a', '-ac', '-movflags'}
    if options['-crf'] != '0':
        expected.update(('-maxrate', '-bufsize', '-profile:v'))
    silent = audio in (['-an'], ['-an', '-r', str(fps)])
    if (set(options) != expected or options['-vf'] !=
            f'scale={width}:{height}:flags=lanczos+accurate_rnd+full_chroma_int'
            or options['-ac'] != '1' or (audio and not silent and (len(audio) != 2 or audio[0] != '-af'))):
        raise ValueError('Use FFmpeg for nonstandard filters')
    with av.open(str(src)) as raw, av.open(str(output[-1]), 'w', options={'movflags':options['-movflags']}) as out:
        video = out.add_stream(options['-c:v'], rate=fps)
        video.thread_type = 'FRAME'
        video.width, video.height, video.pix_fmt = width, height, options['-pix_fmt']
        params = {key:options['-'+key] for key in ('preset', 'crf', 'g')}
        if params['crf'] != '0':
            params.update(maxrate=options['-maxrate'], bufsize=options['-bufsize'], profile=options['-profile:v'])
        video.options = params
        track = next(iter(raw.streams.audio), None) if not silent else None
        if track:
            sound = out.add_stream(options['-c:a'], rate=track.rate)
            sound.layout = 'mono'
            sound.bit_rate = int(options['-b:a'].removesuffix('k')) * 1000
        out.start_encoding()
        clock = Fraction(1, fps)

        def write(index, frame):
            frame.pts, frame.time_base = index, clock
            out.mux(video.encode(frame))

        with ThreadPoolExecutor(1) as pool:
            packets = pool.submit(_head_audio, raw, track, sound, audio[1] if audio else 'anull') if track else None
            yield write
            out.mux(video.encode())
            if packets:
                out.mux(packets.result())


@contextmanager
def _queued_writer(writer):
    """Give one thread the entire encoder lifetime, including the final mux."""
    frames = Queue(maxsize=6)

    def consume():
        with writer as write:
            while (item := frames.get()) is not None:
                write(*item)

    with ThreadPoolExecutor(1) as pool:
        finished = pool.submit(consume)

        def send(item):
            # A failed open/encode can leave a full queue with no reader.
            while not finished.done():
                try:
                    frames.put(item, timeout=.05)
                    return
                except Full:
                    continue
            finished.result()

        try:
            yield lambda index, frame: send((index, frame))
        finally:
            send(None)
            finished.result()


@contextmanager
def _pipe_writer(args):
    with subprocess.Popen(args, stdin=subprocess.PIPE) as proc:
        yield lambda _, frame: proc.stdin.write(memoryview(frame).cast('B'))
    if proc.returncode:
        raise RuntimeError(f'FFmpeg failed: {proc.returncode}')


def _encode(src, state, drop, fps, target, audio, output):
    if os.getenv('H3_INLINE_ENCODER', '1') == '1':
        try:
            return _stream(src, state, drop, fps, target, audio, output, True)
        except Exception:
            LOG.exception('Retrying the complete corrected publication with FFmpeg')
    return _stream(src, state, drop, fps, target, audio, output, False)


def encode_replay(*args):
    """Use only the shot's color LUT. Never take the Live worker or its lock."""
    return _stream(*args, native=False, color_only=True)


def _parallel_h264(stream, native):
    return (native and stream.name == 'h264' and os.getenv('H3_CPU_PARTITION', '1') == '0'
            and (os.cpu_count() or 1) >= 32)


def _decode_threads(stream, native):
    """Extra H.264 decode workers help high-rate inputs on an unpartitioned host."""
    if not _parallel_h264(stream, native) or (stream.bit_rate or 0) < 1_000_000:
        return 3
    return 6 if os.getenv('H3_POST_PARALLEL_DECODE', '1') == '1' else 3


def _stream(src, state, drop, fps, target, audio, output, native, *, color_only=False):
    """Stream kept frames into the original encoder. Only the original input supplies audio."""
    import av
    parent, dest = state[:2]
    capture = state[2] if len(state) == 3 else None
    tail_task = None
    shot = Shot(parent)
    start = shot.count
    count = 0
    elapsed = 0.
    with av.open(str(src)) as source:
        stream = source.streams.video[0]
        stream.thread_type = 'AUTO'
        stream.thread_count = _decode_threads(stream, native)
        geometry = f'{stream.width}x{stream.height}'
        args = ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'rawvideo',
                '-pix_fmt', 'bgr24', '-s', geometry, '-r', str(fps), '-i', 'pipe:0',
                '-i', str(src), '-map', '0:v:0', '-map', '1:a:0?', *audio, *output]
        inputs, pending = deque(), deque()
        written = 0

        def write_next():
            nonlocal written
            result, duration = pending.popleft().result()
            write(written, result)
            written += 1
            return duration

        def process_next():
            bgr, stats, duration = inputs.popleft().result()
            before = time.perf_counter()
            lut, weight = shot.advance(*stats)
            duration += time.perf_counter() - before
            pending.append(pool.submit(timed_transform, native, bgr, lut, 0. if color_only else weight))
            if len(pending) == 6:
                duration += write_next()
            return duration

        # Only stateless pixel work can run out of order. Both queues drain in PTS order.
        size = stream.width, stream.height
        writer = _av_writer(src, size, fps, audio, output) if native else _pipe_writer(args)
        if _parallel_h264(stream, native) and os.getenv('H3_POST_QUEUED_WRITER', '1') == '1':
            writer = _queued_writer(writer)
        # Flush x264 while the independent PNG writer finishes. All frame
        # transformations have explicit result barriers before closing the mux.
        # Extra CPU capacity helps continuations in the softening ramp. Keep
        # openings, offline replays and the FFmpeg fallback at four workers.
        workers = 4
        if native and start > SOFT_START:
            workers = {'5': 5, '6': 6}.get(os.getenv('H3_POST_WORKERS'), 4)
        with ThreadPoolExecutor(workers) as pool, writer as write:
            for index, frame in enumerate(source.decode(stream)):
                if index in drop:
                    continue
                inputs.append(pool.submit(prepare, frame, color_only))
                count += 1
                if len(inputs) == 5:
                    elapsed += process_next()
            while inputs:
                elapsed += process_next()
            # All reads of the final native frame by prepare() are done. The
            # remaining transform queue only owns independent BGR buffers.
            if capture and count and stream.name == 'h264' and frame.format.name == 'yuv420p':
                tail_task = pool.submit(_save_tail, frame, *capture)
            while pending:
                elapsed += write_next()
        if not count or count != written or count != (target or stream.frames or count):
            raise RuntimeError(f'publication failed: frames={count}, written={written}')
    shot.save(dest)
    report = dict(start=start, end=shot.count, frames=count, cuts=shot.cuts, light_guard=shot.light_guard,
                  encoder='pyav' if native else 'ffmpeg', ms_per_frame=round(1000*elapsed/count, 3))
    if tail_task:
        try:
            report['raw_tail_ms'] = tail_task.result()
        except Exception:
            LOG.exception('Raw tail unavailable, retrying with the standalone decoder')
    return report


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
