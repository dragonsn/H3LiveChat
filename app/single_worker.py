"""One-shot clip enhancement worker. Only the supervisor supplies paths."""
import json
import os
from pathlib import Path
import struct
import sys
from typing import NamedTuple

import av
import cv2

from . import dlss5, live_dlss5, offline_gpu


class Profile(NamedTuple):
    """Immutable worker settings also used as the rendition cache identity."""
    name: str
    encoder: str = "libx264"
    scale: int = 2
    vsr: bool = True
    preserve_tone: bool = True
    nr: tuple[tuple[str, float], ...] = ()
    encoder_options: tuple[tuple[str, str], ...] = (
        ("crf", "20"), ("preset", "veryfast"), ("g", "48"), ("threads", "6"))
    relay: tuple[tuple[str, float], ...] = ()

    @property
    def serial(self):
        return bool(self.nr or self.relay)

    def options(self):
        if self.relay:
            return dict(self.relay)
        return dict(self.nr, scale=self.scale, vsr=self.vsr, preserve_tone=self.preserve_tone)


PROFILES = {
    "vsr2x": Profile("vsr2x"),
    "nr2x": Profile("nr2x", preserve_tone=False,
                    nr=(("intensity", 1.0), ("local_tone", 1.0), ("local_struct", 0.0))),
    "relayvsr": Profile("relayvsr", vsr=False,
                        relay=(("detail", 1.0), ("interval", 15), ("seed", 42))),
}


def relay_profile(raw):
    """Validate native RelayVSR controls without accepting CLI options or paths."""
    import math
    base = PROFILES["relayvsr"]
    if not isinstance(raw, dict) or raw.keys() - base.options().keys():
        raise live_dlss5.Unavailable("options")
    values = base.options() | raw
    detail, interval, seed = (values[k] for k in ("detail", "interval", "seed"))
    if (type(detail) not in (int, float) or not math.isfinite(detail) or not 0 <= detail <= 1
            or type(interval) is not int or not 1 <= interval <= 120
            or type(seed) is not int or not 0 <= seed <= 2147483647):
        raise live_dlss5.Unavailable("options")
    return base._replace(relay=tuple(values.items()))


def nr_profile(raw):
    """Apply the Live validator with single-stream defaults and a stable cache key."""
    base = PROFILES["nr2x"]
    if not isinstance(raw, dict):
        raise live_dlss5.Unavailable("options")
    config = live_dlss5.options(base.options() | raw)
    return base._replace(nr=tuple((key, config[key]) for key in live_dlss5.NR_KEYS),
                         scale=config["scale"], vsr=config["vsr"], preserve_tone=config["preserve_tone"])


def movie_clock(path, *, faststart=False):
    """Read the original edit-list timescale from the movie header of a small H3 MP4."""
    with path.open("rb") as f:
        while header := f.read(8):
            size, box = struct.unpack(">I4s", header)
            if size < 8 or (faststart and box == b"mdat"):
                break
            if box == b"moov":
                # The H3 muxer writes mvhd first. Reject unfamiliar layouts.
                _, child, version = struct.unpack(">I4sB", f.read(9))
                if child != b"mvhd" or version not in (0, 1):
                    break
                f.seek(3 + (16 if version else 8), 1)
                return struct.unpack(">I", f.read(4))[0]
            f.seek(size - 8, 1)
    raise ValueError("Unsupported MP4 layout")


def encode(source, stage, fps, frames, root, profile):
    config = live_dlss5.options(profile.options())
    with av.open(str(source)) as src:
        video, = src.streams.video
        w, h = video.width, video.height
        if (not live_dlss5.eligible(w, h) or video.codec_context.color_trc in (16, 18)
                or fps not in (16, 24) or video.average_rate != fps or video.start_time != 0
                or not 0 < frames <= 600 or video.frames != frames
                or not video.duration or not src.duration
                or len(src.streams.audio) > 1 or len(src.streams) != 1 + len(src.streams.audio)
                or any(s.codec_context.name != "aac" for s in src.streams.audio)):
            raise ValueError("Expected a completed SDR H3 clip")
        # MP4 edit lists can round the last frame's endpoint to the movie timescale.
        ticks = 1 / (fps * video.time_base)
        if ticks.denominator != 1 or not (frames-1)*ticks < video.duration <= frames*ticks:
            raise ValueError("Unsupported video timescale")
        job = dict(width=w, height=h, frames=frames, fps=fps, duration=src.duration,
                   timescale=movie_clock(source), ticks=int(ticks),
                   video_duration=video.duration * video.time_base,
                   video=True, single_stream=True, vsr_only=not profile.nr, **config,
                   encoder=profile.encoder, encoder_options=dict(profile.encoder_options))

    # Both modes verify adapter identity. Only nr2x configures and evaluates NR.
    live = dlss5.open_nr(root, w, h)
    try:
        if profile.nr:
            live.update({k: config[k] for k in live_dlss5.NR_KEYS})
        vsr = None
        try:
            if profile.vsr:
                vsr = dlss5.VideoSuperResolution(job, stage.with_suffix(".log"), live.adapter_info)
            report = dlss5.render(source, stage, job, live, vsr)
        finally:
            if vsr is not None:
                vsr.close()
    finally:
        live.close_guidance()
    if movie_clock(stage, faststart=True) != job["timescale"]:
        raise ValueError("Movie clock changed")
    dlss5.validate_output(stage, job, report)


if __name__ == "__main__":
    offline_gpu.join_worker_scope()
    cv2.setNumThreads(1)
    root = Path(os.environ["H3_DLSS5_ROOT"]).resolve()
    source, target, fps, frames, name, *settings = sys.argv[1:]
    profile = PROFILES[name]
    if settings:
        if name != "nr2x" or len(settings) != 1:
            raise ValueError("Unexpected worker options")
        profile = nr_profile(json.loads(settings[0]))
    live_dlss5.preflight(root, profile.vsr, profile.scale)
    stage = Path(target).with_suffix(".part.mp4")
    encode(Path(source), stage, int(fps), int(frames), root, profile)
    stage.replace(target)
