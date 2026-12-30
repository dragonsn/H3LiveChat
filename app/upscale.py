"""Optional 2x speech export. Only the child process imports CUDA dependencies."""
import atexit
import contextlib
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

DEFAULT_PYTHON = 'C:/AI/ComfyUI_41/ComfyUI-Easy-Install/python_embeded/python.exe'
MODES = ('off', 'bicubic', 'low', 'medium', 'high', 'ultra',
         'highbitrate_low', 'highbitrate_medium', 'highbitrate_high', 'highbitrate_ultra',
         'dlss_reset', 'dlss_history')


def python_packages(python, names):
    """Inspect standard Windows venv and embedded layouts without starting Python."""
    root = python.parent
    if root.name.lower() == 'scripts':
        root = root.parent
    packages = root / 'Lib/site-packages'
    return (python.is_file() and python.stat().st_size > 0
            and all((packages / name / '__init__.py').is_file() for name in names))


def normalize(value):
    if type(value) is bool:
        return 'ultra' if value else 'off'
    if value not in MODES:
        raise ValueError('Unknown RTX upscale mode')
    return value


TIMEOUT = 15
IDLE = 45
_lock = threading.Lock()
_child = _expiry = None
_retire = False
clock = time.perf_counter


def _stop():
    global _child
    child, _child = _child, None
    if child is not None:
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            child.kill()
            child.wait(timeout=1)
        for stream in (child.stdin, child.stdout):
            with contextlib.suppress(OSError):
                stream.close()


def _expire():
    with _lock:
        if _expiry is threading.current_thread():
            _stop()


def _arm():
    global _expiry
    if _expiry:
        _expiry.cancel()
    _expiry = threading.Timer(0 if _retire else IDLE, _expire)
    _expiry.daemon = True
    _expiry.start()


def _start(mode, size=''):
    global _child
    if _child is None or _child.poll() is not None or _child.mode != mode or (
            size and mode.startswith('dlss_') and _child.size != size):
        _stop()
        python = os.getenv('H3_RTX_PYTHON') or DEFAULT_PYTHON
        _child = subprocess.Popen([python, '-Bu', str(Path(__file__).resolve()), mode, size],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        _child.mode, _child.size = mode, size
    return _child


def prewarm(size, mode):
    """Hide worker initialization behind generation. Retry on demand if unavailable."""
    global _retire
    _retire = False
    def warm():
        with _lock, contextlib.suppress(Exception):
            _start(mode, size)
            _arm()
    with contextlib.suppress(RuntimeError):
        threading.Thread(target=warm, daemon=True).start()


def release():
    """Don't interrupt a publisher or block the settings request on its lock."""
    global _retire
    _retire = True

    def retire():
        with _lock:
            if _retire:
                _stop()

    if _child is not None:
        with contextlib.suppress(RuntimeError):
            threading.Thread(target=retire, daemon=True).start()


def apply(path, frames, mode='ultra'):
    """Run on a joined publication thread. Keep the normal export on any failure."""
    from .storage import temporary
    start = clock()
    temp = temporary(path)
    try:
        if not _lock.acquire(timeout=TIMEOUT):
            raise TimeoutError('upscale busy')
        try:
            child = _start(mode)
            remaining = TIMEOUT - (clock() - start)
            if remaining <= 0:
                raise TimeoutError('upscale busy')
            watchdog = threading.Timer(remaining, child.kill)
            watchdog.daemon = True
            watchdog.start()
            try:
                request = [str(path.resolve()), str(temp.resolve()), frames]
                child.stdin.write((json.dumps(request) + '\n').encode())
                child.stdin.flush()
                reply = child.stdout.readline()
            finally:
                watchdog.cancel()
            if clock() - start >= TIMEOUT:
                raise TimeoutError('upscale timeout')
            if not reply:
                raise RuntimeError('upscale worker exited')
            data = json.loads(reply)
            if 'error' in data:
                raise RuntimeError(data['error'])
            if data.get('frames') != frames or not temp.stat().st_size:
                raise ValueError('incomplete upscale output')
            stats = dict(upscaled=True, output_size=data['size'], upscale_stages=data['ms'])
            _arm()
            os.replace(temp, path)
        except Exception:
            _stop()
            raise
        finally:
            _lock.release()
    except Exception as exc:
        reason = f'{type(exc).__name__}: {exc}'[:240]
        logging.getLogger('uvicorn.error').warning('upscale_fallback %s', reason)
        stats = dict(upscaled=False, upscale_error=reason)
    finally:
        with contextlib.suppress(OSError):
            temp.unlink(missing_ok=True)
    stats['upscale_ms'] = round((clock() - start) * 1000, 2)
    return stats


def _dlss(mode):
    import ctypes
    import numpy as np

    default = Path(__file__).resolve().parents[1] / 'tools' / 'dlss'
    folder = Path(os.getenv('H3_DLSS_DIR') or default).resolve()
    # NGX uses the worker directory for feature discovery and logs.
    os.chdir(folder)
    dll = ctypes.CDLL(str(folder / 'h3_dlss.dll'))
    dll.init_dlss.argtypes = [ctypes.c_uint, ctypes.c_uint]
    dll.upscale_frame.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int]
    current = None

    def effect(w, h):
        nonlocal current
        if current is None:
            rc = dll.init_dlss(w // 2, h // 2)
            if rc:
                raise RuntimeError(f'NGX init failed {rc}')
            current = w, h
        if current != (w, h):
            raise ValueError('DLSS size changed')

        def run(rgb, index):
            buf = np.empty((h, w, 4), dtype=np.uint8)
            if dll.upscale_frame(rgb.ctypes.data, buf.ctypes.data, mode == 'dlss_reset' or index == 0):
                raise RuntimeError('NGX evaluation failed')
            return buf
        return run
    return effect


def _convert(src, dst, expected, av, torch, effect, progress=None, *, exact_clock=False):
    from concurrent.futures import ThreadPoolExecutor
    begin = clock()
    decode = vsr = convert = encode = write = 0.
    count = 0
    with av.open(src) as inp:
        video, audio = inp.streams.video[0], inp.streams.audio[0]
        if video.average_rate != 24 or video.frames != expected:
            raise ValueError('expected CFR 24 speech')
        w, h = video.width * 2, video.height * 2
        sr = effect(w, h)
        load = clock() - begin
        options = {'movflags': '+faststart'}
        if exact_clock:
            options['movie_timescale'] = '48000'  # Keep sub-millisecond AAC edit boundaries.
        with av.open(dst, 'w', options=options) as out, ThreadPoolExecutor(1) as pool:
            v = out.add_stream('libx264', rate=24)
            v.width, v.height, v.pix_fmt = w, h, 'yuv420p'
            v.options = dict(preset='veryfast', crf='20', maxrate='2400k',
                             bufsize='2400k', profile='main', g='24')
            if progress is not None:
                # The offline writer targets a local master, independent of
                # the live relay bitrate and the live publication timeout.
                v.options = dict(preset='veryfast', crf='17', g='48')
            a = out.add_stream_from_template(audio)
            out.start_encoding()
            decoder = av.video.reformatter.VideoReformatter()
            encoder = av.video.reformatter.VideoReformatter()

            def compress(frame):
                t = clock()
                if frame is not None:
                    frame = encoder.reformat(frame, format='yuv420p', threads=4)
                packets = v.encode(frame)
                return packets, clock() - t

            def mux(result):
                nonlocal encode, write
                packets, duration = result
                encode += duration
                t = clock()
                out.mux(packets)
                write += clock() - t

            # Bound buffering to one outstanding RGB frame. Only this thread muxes.
            fmt = 'rgba' if torch is None else 'rgb24'
            pending = None
            start = clock()
            for packet in inp.demux(video, audio):
                if packet.stream == audio:
                    if packet.dts is not None:
                        decode += clock() - start
                        m = clock()
                        packet.stream = a
                        out.mux(packet)
                        start = clock()
                        write += start - m
                    continue
                for frame in packet.decode():
                    rgb = decoder.reformat(frame, format=fmt, threads=1).to_ndarray()
                    t = clock()
                    decode += t - start
                    if torch is None:
                        u = t
                        buf = sr(rgb, count)
                        z = clock()
                    else:
                        x = torch.from_numpy(rgb).cuda().permute(2, 0, 1).float().contiguous().div_(255)
                        torch.cuda.synchronize()
                        u = clock()
                        y = torch.from_dlpack(sr.run(x).image)
                        torch.cuda.synchronize()
                        z = clock()
                        buf = y.permute(1, 2, 0).mul(255).round_().clamp_(0, 255).byte().contiguous().cpu().numpy()
                    vsr += z - u
                    scaled = av.VideoFrame.from_numpy_buffer(buf, format=fmt)
                    scaled.pts = count
                    count += 1
                    if progress is not None and count % 8 == 0:
                        progress(count)
                    e = clock()
                    convert += u - t + e - z
                    if pending is not None:
                        mux(pending.result())
                    pending = pool.submit(compress, scaled)
                    start = clock()
            if pending is not None:
                mux(pending.result())
            mux(compress(None))
            m = clock()
        write += clock() - m
    with av.open(dst) as check:
        stream = check.streams.video[0]
        if (stream.frames != count or stream.average_rate != 24 or
                not check.streams.audio or (stream.width, stream.height) != (w, h)):
            raise ValueError('upscale output mismatch')
    times = dict(load=load, decode=decode, vsr=vsr, convert=convert, encode=encode, write=write)
    if torch is None:
        times['dlss'] = times.pop('vsr')
    return dict(frames=count, size=f'{w}x{h}', ms={k:round(t*1000, 2) for k,t in times.items()})


def _serve():
    # Reserve the original pipe for JSON even if SDK libraries log to stdout.
    with os.fdopen(os.dup(1), 'w', encoding='ascii') as pipe:
        os.dup2(2, 1)
        try:
            import av
            mode, size = sys.argv[1:3]
            progress = None
            exact_clock = sys.argv[3:] == ['--offline-exact']
            if exact_clock or sys.argv[3:] == ['--offline']:
                def progress(count):
                    print(json.dumps(dict(progress=count)), file=pipe, flush=True)
            with contextlib.ExitStack() as stack:
                if mode.startswith('dlss_'):
                    torch = None
                    effect = _dlss(mode)
                else:
                    import torch
                    import nvvfx
                    torch.cuda.init()
                    quality = nvvfx.effects.QualityLevel[mode.upper()]
                    current = sr = None

                    def effect(w, h):
                        nonlocal current, sr
                        if current != (w, h):
                            stack.close()
                            sr = stack.enter_context(nvvfx.VideoSuperRes(quality))
                            sr.output_width, sr.output_height = w, h
                            sr.load()
                            torch.cuda.synchronize()
                            current = (w, h)
                        return sr

                if size:
                    w, h = map(int, size.split('x'))
                    effect(w * 2, h * 2)
                for line in sys.stdin:
                    result = _convert(*json.loads(line), av, torch, effect, progress=progress,
                                      exact_clock=exact_clock)
                    print(json.dumps(result), file=pipe, flush=True)
        except Exception as exc:
            print(json.dumps(dict(error=f'{type(exc).__name__}: {exc}')), file=pipe, flush=True)


if __name__ == '__main__':
    _serve()
else:
    atexit.register(_stop)
