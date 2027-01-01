"""Optional DLSS5Tool v3.1.7 offline adapter for trusted local SDR H3 exports."""
import argparse
import asyncio
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import threading
import time
import traceback

import av
import cv2
import httpx
import numpy as np
from av.video.reformatter import VideoReformatter

from .offline_gpu import check_idle, guarded_worker, device_metrics

FILES = {
    "dlss5tool/dlss_engine.py": "71882eebbba75ab62bd678b15ba799b07b3514ed4570392ff3de945d906b928a",
    "runtime/dlssnr_host_v2.dll": "c37ce9ba3abe70831abdb8f605b4f172b1bdee0d4c9d83e40a2210d38faaa53b",
    "runtime/nvngx_dlssnr.dll": "ceb6432f6fbdf44d886014bcd47241932bf8b67439feef9bbdd0961436662650",
}


VSR_FILES = {
    "dlss5tool/super_resolution.py": "6926d52544235e691bc887160fa5dd5d8c01bd559ca4d3fc9a72e97707f5826d",
    "runtime/vsr_host.dll": "7ac4df9d1f44afd1854d8877bb78705f305dd1ea7596624c58328f253b3f12a8",
    "runtime/nvngx_vsr.dll": "c3d88eea5ff7a548edefa66414cf6e77464d0947277c904f324dd23abf58a1ed",
}


def inspect_tool(root, vsr=False, *, rtx50=False):
    errors = []
    files = FILES | (VSR_FILES if vsr else {})
    if rtx50:
        # v3.1.7 dlss_runtime.PROFILES['rtx50']. Never substitute the RTX 40 DLL.
        files["runtime/nvngx_dlssnr.dll"] = "e16bcf15e16e13f527491cdf7845b2fe6521a738d8f7c9c721866a8496e1fc8e"
    for name, expected in files.items():
        path = root / name
        if not path.is_file():
            errors.append(f"Missing {path}")
            continue
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                errors.append(f"Unexpected v3.1.7 file hash for {path}")
    return errors


def hardware(*, live=False):
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64"):
        raise RuntimeError("DLSS5Tool requires Windows x64")
    result = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                            capture_output=True, text=True, timeout=5, check=True,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    name = result.stdout.strip()
    if live and re.fullmatch(r"NVIDIA GeForce RTX 50[5-9]0(?: [A-Za-z]+)*", name):
        return name
    if not re.fullmatch(r"NVIDIA GeForce RTX 40[5-9]0(?: [A-Za-z]+)*", name):
        raise RuntimeError(f"The pinned NR runtime requires a single GeForce RTX 40 series card, found {name!r}")
    return name


def required_memory(width, height):
    return 3584 if width * height <= 384 * 672 else 8192


def enough_vram(meta):
    sample = device_metrics()
    # The worker enforces its own hard preflight even when NVML is missing.
    return not sample or sample[2] - sample[1] >= required_memory(meta["width"], meta["height"])


def doctor(root, minimum_mib=3584, vsr=False):
    """Check the lab without importing external Python or initializing D3D."""
    errors = inspect_tool(root, vsr)
    report = dict(files_verified=not errors, minimum_mib=minimum_mib, errors=errors)
    try:
        report["gpu"] = hardware()
        with httpx.Client(timeout=.5, trust_env=False) as client:
            used, total = check_idle(client, 0)
        report["free_mib"] = total - used
        if total - used < minimum_mib:
            errors.append(f"Only {total-used} MiB free, need {minimum_mib} MiB")
    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError, httpx.HTTPError) as exc:
        errors.append(str(exc))
    report["admitted"] = not errors
    return report


def plan(source, target, scale, vsr=False):
    if vsr and scale == 1:
        raise ValueError("RTX VSR needs 2x or 4x")
    if scale not in (1, 2, 4):
        raise ValueError("Scale must be 1, 2 or 4")
    if target.exists() or target.is_symlink():
        raise FileExistsError(target)
    video = source.suffix.lower() == ".mp4"
    if not source.is_file() or source.suffix.lower() not in (".mp4", ".jpg", ".jpeg", ".png"):
        raise ValueError("Expected a local MP4, PNG or JPEG")
    if target.suffix.lower() != (".mp4" if video else ".png"):
        raise ValueError("Use MP4 for video or PNG for still output")
    with av.open(str(source)) as container:
        if not container.streams.video:
            raise ValueError("Expected a video or image stream")
        stream = container.streams.video[0]
        width, height = stream.width, stream.height
        if video and (not stream.frames or stream.average_rate != 24 or stream.start_time != 0):
            raise ValueError("Expected an H3 24 fps constant frame rate export starting at zero")
        if stream.codec_context.color_trc in (16, 18):
            raise ValueError("HDR is unsupported")
        frames = stream.frames if video else 1
    if min(width, height) < 256 or max(width, height) > 1280 or max(width, height)*scale > 4096:
        raise ValueError("Expected 256..1280 input sides and at most 4096 output per side")
    if video and (width % 2 or height % 2):
        raise ValueError("MP4 dimensions must be even")
    return dict(width=width, height=height, scale=scale, frames=frames, video=video, vsr=vsr,
                minimum_mib=required_memory(width, height),
                pipeline="DLSS5Tool NR + RTX VSR" if vsr else
                "DLSS5Tool NR at input size followed by Lanczos" if scale > 1 else "DLSS5Tool NR")


class VideoSuperResolution:
    """Reuse the external v3.1.7 D3D12 binding inside our disposable process."""

    def __init__(self, job, log, adapter):
        from dlss5tool import super_resolution as sr
        width, height, scale = job["width"], job["height"], job["scale"]
        sr.validate_dimensions(width, height, scale)
        self.lib = sr._load_host()
        info = sr._initialize_host(self.lib, width, height, scale, False, str(log))
        if not info.get("verified") or any(adapter[k] != info[k] for k in ("luid_high", "luid_low")):
            raise RuntimeError("VSR and NR adapter identity mismatch")
        self.output = np.empty((height*scale, width*scale, 4), np.uint8)
        self.shape = (height, width, 4)

    def process(self, frame):
        if frame.shape != self.shape or frame.dtype != np.uint8 or not frame.flags.c_contiguous:
            raise ValueError("Expected contiguous RGBA8 input")
        if not self.lib.vsr_process(frame.ctypes.data, self.output.ctypes.data):
            raise RuntimeError("RTX VSR failed")
        return self.output

    def close(self):
        self.lib.vsr_shutdown()


def local_detail(source, rendered):
    """Limit the neural effect to a bounded, high-frequency luma adjustment."""
    diff = cv2.subtract(cv2.cvtColor(rendered, cv2.COLOR_RGBA2GRAY),
                        cv2.cvtColor(source, cv2.COLOR_RGBA2GRAY), dtype=cv2.CV_16S)
    high = diff - cv2.GaussianBlur(diff, (0, 0), 1.4)
    adjustment = np.clip(np.rint(high * np.float32(.125)), -6, 6).astype(np.int16)
    result = source.copy()
    for channel in range(3):
        result[:, :, channel] = cv2.add(source[:, :, channel], adjustment, dtype=cv2.CV_8U)
    return result


def transform(rgba, live, first, scale, vsr=None, preserve_tone=False):
    """RGBA may point to native output and is valid only until the next evaluation."""
    result = live.process(rgba, reset=first)
    if result is None or result.shape != rgba.shape or result.dtype != np.uint8:
        raise RuntimeError("DLSS5Tool returned an invalid frame")
    if preserve_tone:
        result = local_detail(rgba, result)
    if vsr is not None:
        result = vsr.process(result)
    if scale > 1 and vsr is None:
        result = cv2.resize(result, None, fx=scale, fy=scale, interpolation=cv2.INTER_LANCZOS4)
    return result


class FrameHistory:
    """Keep temporal NR within a shot and hold exactly repeated source frames."""

    def __init__(self):
        self.previous = self.thumbnail = self.output = None
        self.cuts = self.reused = 0

    def process(self, rgba, live, scale, vsr, preserve_tone=False):
        if self.previous is not None and cv2.norm(rgba, self.previous, cv2.NORM_INF) == 0:
            self.reused += 1
            return self.output
        thumb = cv2.resize(rgba, (32, 32), interpolation=cv2.INTER_AREA)
        reset = self.thumbnail is None
        if not reset:
            diff = cv2.absdiff(thumb, self.thumbnail)[:, :, :3]
            # Require a large change distributed across the image. A moving
            # mouth or a local highlight should retain temporal state.
            if diff.mean() >= 25 and np.mean(diff.max(axis=2) > 32) >= .4:
                reset = True
                self.cuts += 1
        self.output = transform(rgba, live, reset, scale, vsr, preserve_tone)
        self.previous, self.thumbnail = rgba, thumb
        return self.output


def encoder_frame(converter, rgba, index):
    # Borrow the host buffer only for synchronous conversion. The encoder may
    # retain the returned YUV planes after the next NR or VSR evaluation.
    borrowed = av.VideoFrame.from_numpy_buffer(rgba, format="rgba")
    picture = converter.reformat(borrowed, format="yuv420p")
    picture.pts = index
    return picture


def hash_audio(digest, packet):
    """Include packet boundaries and absolute times, even if the muxer rescales ticks."""
    timing = [str(t * packet.time_base) if t is not None else "-"
              for t in (packet.pts, packet.dts, packet.duration)]
    digest.update((",".join(timing) + f",{packet.size}\n").encode("ascii"))
    digest.update(packet)


def render(source, stage, job, live, vsr=None):
    """Encode a bounded frame stream. Preserve the original AAC stream by packet copy."""
    scale = job["scale"]
    preserve = job.get("preserve_tone", False)
    if not job["video"]:
        image = cv2.imdecode(np.fromfile(source, np.uint8), cv2.IMREAD_UNCHANGED)
        if image is None or image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] != 3:
            raise ValueError("Expected opaque 8-bit RGB image")
        rgba = transform(cv2.cvtColor(image, cv2.COLOR_BGR2RGBA), live, True, scale, vsr, preserve)
        cv2.imencode(".png", cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR))[1].tofile(stage)
        return {}
    mux_options = {"movflags": "+faststart"}
    # Single-file playback preserves the exact source clock with or without NR.
    single_stream = job.get("single_stream", False)
    if single_stream:
        mux_options["movie_timescale"] = str(job["timescale"])
    with av.open(str(source)) as src, av.open(str(stage), "w", options=mux_options) as dst:
        video = src.streams.video[0]
        fps = job.get("fps", 24)
        options = job.get("encoder_options", {"crf": "15.8", "preset": "faster"})
        out = dst.add_stream(job.get("encoder", "libx264"), rate=fps, options=options)
        out.width, out.height = job["width"]*scale, job["height"]*scale
        out.pix_fmt = "yuv420p"
        if single_stream:
            out.codec_context.time_base = video.time_base
            fractional_end = (job["frames"] * job["timescale"]) % fps != 0
            full_end = video.duration == job["frames"] * job["ticks"]

        def write(picture=None):
            packets = out.encode(picture)
            if single_stream:
                # Represent the source edit-list endpoint in track ticks, even
                # when the final displayed sample ends between whole frames.
                for packet in packets:
                    packet.duration = min(job["ticks"], video.duration - packet.pts)
            dst.mux(packets)

        tracks = {s.index: dst.add_stream_from_template(s) for s in src.streams.audio}
        audio = {index: hashlib.sha256() for index in tracks}
        count = 0
        history = FrameHistory()
        converter = VideoReformatter()
        for packet in src.demux(video, *src.streams.audio):
            if packet.stream.index in tracks:
                if packet.dts is not None:
                    hash_audio(audio[packet.stream.index], packet)
                    packet.stream = tracks[packet.stream.index]
                    dst.mux(packet)
                continue
            for frame in packet.decode():
                if frame.is_corrupt or frame.pts is None or frame.pts * frame.time_base * fps != count:
                    raise ValueError("Damaged input or unexpected frame timing")
                pixels = frame.to_ndarray(format="rgba")
                rgba = (vsr.process(pixels) if job.get("vsr_only") else
                        history.process(pixels, live, scale, vsr, preserve))
                picture = encoder_frame(converter, rgba, count)
                if single_stream:
                    picture.pts, picture.time_base = frame.pts, frame.time_base
                    if fractional_end and full_end and count == 1:
                        # An initial B-frame can round the MP4 edit list down a movie
                        # tick. Keep the first two pictures in presentation order.
                        picture.pict_type = av.video.frame.PictureType.P
                    elif fractional_end and not full_end and count == job["frames"] - 2 and count > 0:
                        # For an already shortened edit, mux the final PTS before
                        # a full-duration packet so the decode clock stays CFR.
                        picture.pict_type = av.video.frame.PictureType.B
                write(picture)
                count += 1
                if count % 24 == 0 or count == job["frames"]:
                    # File length is the number of completed frames. No partial JSON reads.
                    with stage.with_suffix(".progress").open("ab") as progress:
                        progress.truncate(count)
        write()
        if count != job["frames"]:
            raise ValueError("Incomplete input frame count")
    return dict(cut_resets=history.cuts, reused_frames=history.reused,
                audio_sha256=[digest.hexdigest() for digest in audio.values()])


def validate_output(stage, job, report, stop=None):
    """Check timing, complete decoded pictures and copied audio in a single pass."""
    size = job["width"] * job["scale"], job["height"] * job["scale"]
    with av.open(str(stage)) as output:
        if len(output.streams.video) != 1:
            raise RuntimeError("Expected a single output video stream")
        stream = output.streams.video[0]
        if (stream.width, stream.height) != size:
            raise RuntimeError("Incorrect output dimensions")
        if job["video"]:
            stream.thread_type = "AUTO"
            fps = job.get("fps", 24)
            if stream.average_rate != fps:
                raise RuntimeError("Incorrect output frame rate")
            if job.get("single_stream") and (
                    stream.codec_context.name != "h264" or stream.frames != job["frames"]
                    or stream.duration * stream.time_base != job["video_duration"]
                    or output.duration != job["duration"]
                    or len(output.streams) != 1 + len(output.streams.audio)
                    or any(s.codec_context.name != "aac" for s in output.streams.audio)):
                raise RuntimeError("Output tracks or duration changed")
        audio = {s.index: hashlib.sha256() for s in output.streams.audio}
        count = 0
        for packet in output.demux(stream, *output.streams.audio):
            if stop and stop.is_set():
                raise RuntimeError("Cancelled during output validation")
            if packet.stream.index in audio:
                if packet.dts is not None:
                    hash_audio(audio[packet.stream.index], packet)
                continue
            for frame in packet.decode():
                if frame.is_corrupt or (frame.width, frame.height) != size:
                    raise RuntimeError("Damaged output frame")
                if job["video"] and (frame.pts is None or frame.pts * frame.time_base * fps != count):
                    raise RuntimeError("Unexpected output frame timing")
                count += 1
        if count != job["frames"]:
            raise RuntimeError("Incomplete output")
        if job["video"] and [h.hexdigest() for h in audio.values()] != report["audio_sha256"]:
            raise RuntimeError("Output audio or packet timing changed")


def open_nr(root, width, height):
    sys.path.insert(0, str(root))
    from dlss5tool.dlss_engine import Live
    return Live(width, height, dict(
        host_backend="v2", dlss_runtime="__bundled__", guidance_mode=0,
        frame_format="rgba8", color_profile="srgb", intensity=1.0, use_intensity=True))


def worker(root, source, stage, job):
    live = open_nr(root, job["width"], job["height"])
    vsr = None
    try:
        if job["vsr"]:
            vsr = VideoSuperResolution(job, stage.with_suffix(".log"), live.adapter_info)
        counts = render(source, stage, job, live, vsr)
        report = dict(adapter=live.adapter_info, backend=live.backend, runtime=live.runtime_path, **counts)
        stage.with_suffix(".tmp").write_text(json.dumps(report))
        stage.with_suffix(".tmp").replace(stage.with_suffix(".json"))
    except Exception:
        stage.with_suffix(".error").write_text(traceback.format_exc(), encoding="utf-8")
        raise
    finally:
        if vsr is not None:
            vsr.close()
        # Follow v3.1.7 dlss_host_process. After evaluation the native NR
        # shutdown call can hang. This process owns exactly one D3D12 session
        # and exits after the job, so Windows releases its native resources.
        live.close_guidance()


@contextmanager
def staging_folder(parent):
    """A Windows venv launcher can exit before its worker has released the MP4."""
    directory = tempfile.TemporaryDirectory(dir=parent)
    try:
        yield Path(directory.name)
    finally:
        for attempt in range(21):
            try:
                directory.cleanup()
                break
            except PermissionError:
                if attempt == 20:
                    raise
                time.sleep(.05)


def enhance(root, source, target, scale=1, dry_run=False, *, stop=None, vsr=False, update=None,
            preserve_tone=False):
    job = plan(source, target, scale, vsr)
    job["preserve_tone"] = preserve_tone
    errors = inspect_tool(root, vsr)
    if errors:
        raise RuntimeError(", ".join(errors))
    if dry_run:
        return {**job, "preflight": doctor(root, job["minimum_mib"], vsr)}
    hardware()
    with staging_folder(target.parent) as directory:
        stage = directory / ("render" + target.suffix.lower())
        marker = stage.with_suffix(".json")
        progress = stage.with_suffix(".progress")

        def tick():
            if update and progress.is_file():
                update(progress.stat().st_size, job["frames"])

        command = [sys.executable, "-B", "-m", "app.dlss5_worker",
                   str(root.resolve()), str(source.resolve()), str(stage.resolve()), json.dumps(job)]
        try:
            stats = guarded_worker(command, job["minimum_mib"], completed=marker, stop=stop, tick=tick)
        except RuntimeError as error:
            failure = stage.with_suffix(".error")
            if failure.is_file():
                raise RuntimeError(failure.read_text(encoding="utf-8")[-1500:]) from error
            raise
        report = json.loads(marker.read_text())
        validate_output(stage, job, report, stop)
        if stop and stop.is_set():
            raise RuntimeError("Cancelled before publication")
        os.link(stage, target)
        return {**job, **report, **stats}


async def export(source, target, *, scale, vsr, update, preserve_tone):
    """Await worker cleanup before releasing the studio GPU lock."""
    stop = threading.Event()
    root = Path(os.environ["H3_DLSS5_ROOT"])
    task = asyncio.create_task(asyncio.to_thread(
        enhance, root, source, target, scale, stop=stop, vsr=vsr, update=update, preserve_tone=preserve_tone))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        stop.set()
        await asyncio.gather(task, return_exceptions=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool", required=True, type=Path, help="External v3.1.7 source root")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--preserve-tone", action="store_true", help="Apply only local NR detail before scaling")
    parser.add_argument("--vsr", action="store_true", help="Use RTX VSR instead of Lanczos for 2x or 4x")
    parser.add_argument("--scale", type=int, choices=(1, 2, 4), default=1)
    parser.add_argument("source", type=Path, nargs="?")
    parser.add_argument("target", type=Path, nargs="?")
    args = parser.parse_args()
    try:
        if args.check:
            report = doctor(args.tool, vsr=args.vsr)
            print(json.dumps(report, indent=2))
            return int(not report["admitted"])
        if not args.source or not args.target:
            parser.error("source and target required")
        result = enhance(args.tool, args.source, args.target, args.scale, args.dry_run, vsr=args.vsr,
                         preserve_tone=args.preserve_tone)
        print(json.dumps(result, indent=2))
    except (ValueError, RuntimeError, OSError, IndexError, httpx.HTTPError, subprocess.SubprocessError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    sys.exit(main())
