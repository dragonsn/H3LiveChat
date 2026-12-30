"""Opt-in bridge to a trusted local SelfLift 3D worker. Never import its runtime."""

import asyncio
import hashlib
import os
from pathlib import Path
import shutil
import sys
import threading

import av

from . import dlss5, offline_gpu, production_media as movie, upscale


class SelfLiftUnavailable(RuntimeError):
    pass


def _local(name):
    path = Path(os.environ[name])
    if (not path.is_absolute() or path.drive.startswith('\\') or '..' in path.parts
            or any(c in str(path)[len(path.drive):] for c in ':\r\n\0')):
        raise ValueError(name)
    path = path.resolve(strict=True)
    repo = Path(__file__).resolve().parents[1]
    if path.drive.startswith('\\') or any(path.is_relative_to(repo / d)
                                         for d in ('static', 'characters', 'runtime', 'production')):
        raise ValueError(name)
    return path


def _present(path):
    return path.is_file() and path.stat().st_size > 0


def configuration():
    """Return only a complete, explicitly selected lab setup. No device probes."""
    if sys.platform != 'win32' or not os.getenv('H3_SELFLIFT_ADAPTER'):
        return None
    try:
        python = _local('H3_SELFLIFT_PYTHON')
        adapter = _local('H3_SELFLIFT_ADAPTER')
        root = _local('H3_SELFLIFT_COMFY_ROOT')
        if (python.name.lower() != 'python.exe' or not upscale.python_packages(python, ('av', 'torch'))
                or adapter.suffix.lower() != '.py' or not _present(adapter)):
            return None
        required = ('comfy/sd.py', 'comfy/utils.py', 'custom_nodes/comfyui-SelfLift/h3_upscaler.py',
                    'models/vae/minimax_h3_video_vae_int8_convrot.safetensors')
        if not all(_present(root / item) for item in required):
            return None
        if not any(_present(p) for p in (root / 'models').glob(
                '*/minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors')):
            return None
        return python, adapter, root
    except (KeyError, OSError, ValueError, RuntimeError):
        return None


def _mux(source, silent, target, meta, stop):
    """Take only video from the worker. Reuse and verify the original AAC packets."""
    audio = hashlib.sha256()
    with (av.open(str(source)) as original, av.open(str(silent), format='mp4') as picture,
          av.open(str(target), 'w', options=movie.MP4_OPTIONS) as out):
        if len(picture.streams.video) != 1 or picture.streams.video[0].name != 'h264':
            raise ValueError('Expected one H.264 video')
        v = out.add_stream_from_template(picture.streams.video[0])
        a = out.add_stream_from_template(original.streams.audio[0])
        out.start_encoding()
        for packets, stream in ((picture.demux(video=0), v), (original.demux(audio=0), a)):
            for packet in packets:
                if stop.is_set():
                    raise RuntimeError('Cancelled during remux')
                if packet.dts is not None:
                    if stream is a:
                        dlss5.hash_audio(audio, packet)
                    packet.stream = stream
                    out.mux(packet)
    dlss5.validate_output(target, dict(meta, video=True, scale=2), dict(audio_sha256=[audio.hexdigest()]), stop)


def enough_vram():
    metrics = offline_gpu.device_metrics()
    return metrics is not None and metrics[2] - metrics[1] >= 5000


def _run(source, target, meta, stop, update):
    if target.exists() or target.is_symlink():
        raise FileExistsError('Expected a fresh SelfLift staging file')
    config = configuration()
    if not config:
        raise SelfLiftUnavailable()
    python, adapter, root = config
    with dlss5.staging_folder(target.parent) as stage:
        # The lab adapter puts its model caches one level above the input.
        work = stage / 'work'
        work.mkdir()
        copy, silent = work / 'input.mp4', work / 'video.mp4'
        shutil.copyfile(source, copy)
        if movie.sha256(copy) != meta['sha256']:
            raise ValueError('SelfLift input changed')
        command = [str(python), '-IBu', str(adapter), str(root), str(copy), str(silent), '256']
        def report():
            # Progress reflects completed stages only, never elapsed wall time.
            marker = work / 'progress'
            if marker.exists():
                value = marker.read_text('ascii').strip()
                if value.isdecimal() and 0 < int(value) < 95:
                    update(int(value), 100)

        update(2, 100)
        stats = offline_gpu.guarded_worker(command, 5000, timeout=600, stop=stop, offline_dir=work, tick=report)
        if silent.is_symlink() or not silent.is_file() or silent.resolve().parent != work.resolve():
            raise ValueError('Missing or invalid SelfLift video')
        update(95, 100)
        _mux(source, silent, target, meta, stop)
        return {k: stats[k] for k in ('seconds', 'peak_card_mib', 'samples') if stats and k in stats}


async def export(source, target, meta, update=lambda *_: None):
    stop = threading.Event()
    task = asyncio.create_task(asyncio.to_thread(_run, source, target, meta, stop, update))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        stop.set()
        await asyncio.gather(task, return_exceptions=True)
        raise
