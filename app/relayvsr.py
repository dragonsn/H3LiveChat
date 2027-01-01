"""Experimental file delivery through Tela's native RelayVSR renderer.

The live H3 frames and source MP4 remain untouched. Tela owns input decoding,
neural enhancement and final encoding of the separately requested rendition.
"""
import json
import logging
import os
from pathlib import Path
import subprocess
import tempfile
import time
import uuid

import av
import httpx

from . import live_dlss5, offline_gpu

ROOT = Path(__file__).resolve().parents[1]
LOG = logging.getLogger("uvicorn.error")


def settings():
    """Operator configuration only; playback requests cannot supply executables."""
    exe = Path(os.getenv("H3_RELAYVSR_TELA", str(ROOT / "bin/tela.exe")))
    models = Path(os.getenv("H3_RELAYVSR_MODELS", str(ROOT / "runtime/relayvsr/models")))
    checkpoint = models / "diffusion_models/relayvsr_x2_lightx2v_int8_convrot.safetensors"
    vae = models / "vae/relayvsr_flash_vae_x2_fp32.safetensors"
    if not all(p.is_file() for p in (exe, checkpoint, vae)):
        raise live_dlss5.Unavailable("tool")
    return exe.resolve(), models.resolve(), checkpoint.resolve(), vae.resolve()


def command(source, target, profile):
    exe, models, checkpoint, vae = settings()
    config = profile.options()
    spec = (f"{checkpoint}:x2:vae={vae}:quant=int8:detail={config['detail']}"
            f":interval={config['interval']}:seed={config['seed']}")
    return [str(exe), "render", "-i", str(source), "--upscaler", spec,
            "--models", str(models), "--vram-budget", "3gb", "--preview", "off",
            "--spill-dir", str(ROOT / "runtime/relayvsr/spill"),
            "--crf", "20", "--pix-fmt", "yuv420p", "-o", str(target)]


def validate(source, target, clip, check=lambda: None):
    """Verify the completed native output before publishing any rendition bytes."""
    with av.open(str(source)) as original, av.open(str(target)) as enhanced:
        src, = original.streams.video
        dst, = enhanced.streams.video
        if (not live_dlss5.eligible(src.width, src.height)
                or (dst.width, dst.height) != (src.width * 2, src.height * 2)
                or src.frames != clip.frames or dst.frames != clip.frames
                or src.average_rate != clip.fps or dst.average_rate != clip.fps
                or dst.start_time != 0 or dst.codec_context.name != "h264"
                or len(original.streams.audio) != len(enhanced.streams.audio)
                or abs(float(dst.duration * dst.time_base - src.duration * src.time_base)) > 1 / clip.fps):
            raise ValueError("Native RelayVSR output geometry or timing mismatch")
        count = 0
        for frame in enhanced.decode(video=0):
            check()
            if (frame.is_corrupt or frame.pts is None
                    or frame.pts * frame.time_base * clip.fps != count):
                raise ValueError("Native RelayVSR frame timing or decode error")
            count += 1
        if count != clip.frames:
            raise ValueError("Native RelayVSR output failed full decode")
    def audio(path):
        with av.open(str(path)) as media:
            streams = list(media.streams.audio)
            if any(s.codec_context.name != "aac" for s in streams):
                raise ValueError("Expected native AAC output")
            timing = []
            for packet in media.demux(*streams) if streams else ():
                check()
                if packet.dts is not None:
                    timing.append(tuple(t * packet.time_base if t is not None else None
                                        for t in (packet.pts, packet.dts, packet.duration)))
            # Native Tela owns final AAC encoding (including stereo normalization).
            # Require the same timeline; packet bytes need not be identical.
            return ([s.codec_context.sample_rate for s in streams], timing)
    if audio(source) != audio(target):
        raise ValueError("Native RelayVSR changed audio packet timing")


def supervise(source, clip, tela, stop, deadline, profile):
    """Serialize at the caller and drain only our own native child on cancellation.

    /free releases H3 VRAM without stopping Tela. Tela restores its retained
    configuration on its next render; no service start/stop is performed here.
    """
    from .single_stream import LIMIT, digest

    def check():
        if stop.is_set() or time.monotonic() >= deadline:
            raise offline_gpu.YieldGPU("RelayVSR cancelled or expired")

    settings()  # Missing dependencies must never evict an otherwise usable H3.
    folder = ROOT / "runtime/relayvsr/jobs" / uuid.uuid4().hex
    folder.mkdir(parents=True)
    started = time.monotonic()
    report = dict(profile=profile.name, options=profile.options(), status="failed")
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as scratch:
            original, target = Path(scratch) / "source.mp4", Path(scratch) / "enhanced.mp4"
            fingerprint = digest(source)
            report["source_sha256"] = fingerprint.hex()
            original.write_bytes(source.read_bytes())
            if digest(original) != fingerprint:
                raise ValueError("Source changed")
            cmd = command(original, target, profile)
            check()
            with offline_gpu.worker_scope() as env, httpx.Client(timeout=10, trust_env=False) as client:
                env.setdefault("TELA_CACHE", str(ROOT / "runtime/relayvsr/cache"))
                health = offline_gpu.read_health(client, tela.rstrip("/") + "/health")
                if (not health.get("ready") or health.get("jobs_in_progress") != 0
                        or health.get("jobs_queued") != 0 or health.get("residency", {}).get("degraded_reason")):
                    raise offline_gpu.YieldGPU("Tela busy or degraded")
                report["health_before"] = health
                check()
                freed = time.monotonic()
                client.post(tela.rstrip("/") + "/free").raise_for_status()
                report["h3_free_seconds"] = time.monotonic() - freed
                check()
                # Tela is the actual child; kill-on-close also protects abrupt app exit.
                import win32api
                import win32job
                job = win32job.OpenJobObject(win32job.JOB_OBJECT_ASSIGN_PROCESS, False, env["H3_NR_JOB"])
                with (folder / "tela.log").open("wb") as log:
                    native_start = time.monotonic()
                    child = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    try:
                        process = win32api.OpenProcess(0x0100 | 0x0001, False, child.pid)
                        try:
                            win32job.AssignProcessToJobObject(job, process)
                        finally:
                            process.Close()
                        while child.poll() is None:
                            check()
                            health = offline_gpu.read_health(client, tela.rstrip("/") + "/health")
                            if (health.get("jobs_in_progress") != 0 or health.get("jobs_queued") != 0):
                                raise offline_gpu.YieldGPU("Another Tela render started")
                            metrics = offline_gpu.device_metrics()
                            if metrics:
                                report["peak_card_mib"] = max(report.get("peak_card_mib", 0), metrics[1])
                            stop.wait(.1)
                        if child.returncode:
                            raise ValueError("Tela RelayVSR failed; see native job log")
                    finally:
                        if child.poll() is None:
                            child.kill()
                            child.wait()
                        job.Close()
                        report["native_seconds"] = time.monotonic() - native_start
                        report["child_returncode"] = child.returncode
            check()
            if not 0 < target.stat().st_size <= LIMIT:
                raise ValueError("RelayVSR output missing or oversized")
            validate(original, target, clip, check)
            if digest(source) != fingerprint:
                raise ValueError("Source changed")
            report.update(status="ready", bytes=target.stat().st_size)
            return fingerprint, target.read_bytes()
    except Exception as error:
        report["error_type"] = type(error).__name__
        raise
    finally:
        report["elapsed_seconds"] = time.monotonic() - started
        (folder / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        LOG.info("Experimental RelayVSR %s (%.2f s); native evidence %s",
                 report["status"], report["elapsed_seconds"], folder.name)
