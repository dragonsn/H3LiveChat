"""Incremental MP4 assembly for committed H3 dialogue and directed action."""

import hashlib
import os
from fractions import Fraction
from pathlib import Path

import av
import cv2
import numpy as np

from . import storage

FPS = 24
RATE = 48000
CLOCK = Fraction(1, FPS)
SAMPLES = RATE // FPS
PRESETS = {
    '720p': (736, 1280),
    '768p': (768, 1344),
    '768x1280': (768, 1280),
    '1088p': (1088, 1920),
}
MP4_OPTIONS = {'movflags': '+faststart', 'movie_timescale': '48000'}


def sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def dimensions(preset, width, height):
    if preset in ('2x', '4x'):
        scale = int(preset[0])
        return scale * width, scale * height
    if preset == 'source':
        return width, height
    w, h = PRESETS[preset]
    return (w, h) if width <= height else (h, w)


def probe(path, expected=None):
    """Reject a short writer, wrong time base or missing AAC before promotion."""
    with av.open(str(path)) as src:
        if len(src.streams.video) != 1 or len(src.streams.audio) > 1:
            raise ValueError('Expected one video track and at most one audio track')
        video = src.streams.video[0]
        audio = next(iter(src.streams.audio), None)
        frames = video.frames
        if not frames or video.average_rate != FPS or (expected and frames != expected):
            raise ValueError(f'Expected {expected or "nonempty"} frames at {FPS} fps, found {frames} at {video.average_rate}')
        seconds = frames / FPS
        if abs(float(video.duration * video.time_base) - seconds) > .001:
            raise ValueError('Video duration mismatch')
        if expected and (video.name != 'h264' or not audio or audio.name != 'aac'
                         or abs(float(audio.duration * audio.time_base) - seconds) > .024):
            raise ValueError('Incomplete H.264/AAC timeline')
        return dict(width=video.width, height=video.height, frames=frames, fps=FPS,
                    seconds=seconds, video=video.name, audio=audio.name if audio else None,
                    sample_rate=audio.rate if audio else None, bytes=Path(path).stat().st_size)


def fit(frame, width, height):
    """Keep the full composition. Pad only the difference in aspect ratio."""
    if (frame.width, frame.height) == (width, height):
        return frame
    scale = min(width / frame.width, height / frame.height)
    w, h = (max(2, 2 * round(n * scale / 2)) for n in (frame.width, frame.height))
    scaled = frame.reformat(w, h, 'yuv420p', interpolation='LANCZOS', threads=2)
    if (w, h) == (width, height):
        return scaled
    # Keep chroma aligned when extending the edges of a 4:2:0 picture.
    x, y = (width - w) // 4 * 2, (height - h) // 4 * 2
    src = scaled.to_ndarray().reshape(-1)
    planes = []
    offset = 0
    for div in (1, 2, 2):
        rows, cols = h // div, w // div
        plane = src[offset:offset + rows * cols].reshape(rows, cols)
        planes.append(cv2.copyMakeBorder(plane, y // div, (height - h - y) // div,
                                         x // div, (width - w - x) // div,
                                         cv2.BORDER_REPLICATE).reshape(-1))
        offset += rows * cols
    return av.VideoFrame.from_ndarray(np.concatenate(planes).reshape(-1, width), format='yuv420p')


def encoder(out, size):
    video = out.add_stream('libx264', rate=FPS)
    video.width, video.height = size
    video.pix_fmt = 'yuv420p'
    video.thread_count = 4
    video.options = dict(preset='veryfast', crf='17', g='48')
    return video


def audio_samples(path, frames, silent):
    """Decode each MP4 edit list separately. Remove AAC padding before joining."""
    length = frames * SAMPLES
    pcm = np.zeros((1, length), np.float32)
    if not silent:
        with av.open(str(path)) as src:
            if not src.streams.audio:
                raise ValueError('Published speech has no audio')
            resampler = av.AudioResampler(format='fltp', layout='mono', rate=RATE)
            offset = 0
            for frame in src.decode(audio=0):
                for chunk in resampler.resample(frame):
                    n = min(length - offset, chunk.samples)
                    pcm[:, offset:offset+n] = chunk.to_ndarray()[:, :n]
                    offset += n
            for chunk in resampler.resample(None):
                n = min(length - offset, chunk.samples)
                pcm[:, offset:offset+n] = chunk.to_ndarray()[:, :n]
                offset += n
            if offset < length - 2 * SAMPLES:
                raise ValueError('Published speech is shorter than the picture')
    frame = av.AudioFrame.from_ndarray(pcm, format='fltp', layout='mono')
    frame.sample_rate = RATE
    frame.time_base = Fraction(1, RATE)
    return frame


class Normalize(Exception):
    """Rebuild with a single video encoder when sample descriptions change."""


class StreamJoin:
    """Single owner. One open muxer, one continuous audio encoder, bounded by one clip."""

    def __init__(self, path, *, transcode=False, size=None):
        self.path = Path(path)
        self.temp = storage.temporary(self.path)
        self.transcode = transcode
        self.size = size
        self.out = None
        self.frames = 0
        self.signature = None
        self.last_dts = None

    def _start(self, source):
        self.out = av.open(str(self.temp), 'w', options=MP4_OPTIONS)
        self.size = self.size or (source.width, source.height)
        self.video = encoder(self.out, self.size) if self.transcode else self.out.add_stream_from_template(source)
        self.audio = self.out.add_stream('aac', rate=RATE)
        self.audio.layout = 'mono'
        self.audio.bit_rate = 128000
        self.out.start_encoding()

    def append(self, path, frames, silent):
        metadata = probe(path)
        if metadata['frames'] != frames:
            raise ValueError('Published frame count changed')
        with av.open(str(path)) as src:
            source = src.streams.video[0]
            signature = source.name, source.width, source.height, source.codec_context.extradata
            if not self.transcode and (source.name != 'h264' or self.signature not in (None, signature)):
                raise Normalize()
            if self.transcode and self.size and source.width * source.height > self.size[0] * self.size[1]:
                raise Normalize()
            if self.out is None:
                self.signature = signature
                self._start(source)
            count = 0
            if self.transcode:
                for decoded in src.decode(source):
                    frame = fit(decoded, *self.size)
                    frame.pts, frame.time_base = self.frames + count, CLOCK
                    self.out.mux(self.video.encode(frame))
                    count += 1
            else:
                # Rebase PTS and DTS independently. Keep B-frame ordering and skip
                # AAC priming offsets, which differ between silent and spoken clips.
                for packet in src.demux(source):
                    if packet.dts is None:
                        continue
                    pts = (packet.pts - (source.start_time or 0)) * source.time_base * FPS
                    dts = (packet.dts - (source.start_time or 0)) * source.time_base * FPS
                    if (pts.denominator != 1 or dts.denominator != 1 or not 0 <= pts < frames
                            or (not count and not packet.is_keyframe)
                            or (self.last_dts is not None and self.frames + dts != self.last_dts + 1)):
                        raise Normalize()
                    self.last_dts = self.frames + int(dts)
                    packet.stream = self.video
                    packet.pts, packet.dts = self.frames + int(pts), self.last_dts
                    packet.time_base, packet.duration = CLOCK, 1
                    self.out.mux(packet)
                    count += 1
            if count != frames:
                raise ValueError('Short video while joining')
        audio = audio_samples(path, count, silent)
        audio.pts = self.frames * SAMPLES
        self.out.mux(self.audio.encode(audio))
        self.frames += count
        return metadata

    def finish(self):
        if not self.frames:
            raise ValueError('No committed segments')
        try:
            if self.transcode:
                self.out.mux(self.video.encode())
            self.out.mux(self.audio.encode())
            self.out.close()
            self.out = None
            info = probe(self.temp, self.frames)
            info.update(sha256=sha256(self.temp), join='normalize' if self.transcode else 'copy')
            os.replace(self.temp, self.path)
            return info
        finally:
            self.abort()

    def abort(self):
        try:
            if self.out is not None:
                self.out.close()
        finally:
            self.out = None
            self.temp.unlink(missing_ok=True)


def replay(folder, manifest, destination, *, transcode=False, check=None):
    # Live RTX can increase the grid after the silent opening. Rebuild only
    # mixed inputs and preserve the first framing when pixel counts tie.
    size = None
    if transcode:
        for clip in manifest['segments']:
            if check:
                check()
            meta = probe(folder / clip['file'])
            if size is None or meta['width'] * meta['height'] > size[0] * size[1]:
                size = meta['width'], meta['height']
    join = StreamJoin(destination, transcode=transcode, size=size)
    try:
        for clip in manifest['segments']:
            if check:
                check()
            path = folder / clip['file']
            if sha256(path) != clip['sha256']:
                raise ValueError('Archived segment checksum mismatch')
            join.append(path, clip['frames'], clip['audio'] == 'none')
        return join
    except Normalize:
        join.abort()
        if transcode:
            raise
        return replay(folder, manifest, destination, transcode=True, check=check)
    except BaseException:
        join.abort()
        raise


_DETAIL_GAIN = np.clip(np.rint(np.maximum(np.arange(256) - 2, 0) * .45), 0, 8).astype(np.uint8)


def detail_frame(frame, width, height):
    """Apply a limited luma boost at native size before integer enlargement."""
    if (width, height) not in ((2*frame.width, 2*frame.height), (4*frame.width, 4*frame.height)):
        raise ValueError('Detail export requires 2x or 4x geometry')
    picture = frame.reformat(format='yuv420p')
    picture.make_writable()
    plane = picture.planes[0]
    y = np.ndarray((picture.height, picture.width), np.uint8, buffer=plane,
                   strides=(plane.line_size, 1))
    blur = cv2.GaussianBlur(y, (0, 0), .61, borderType=cv2.BORDER_REPLICATE)
    # Ignore small residuals from the input codec. The LUT bounds both signs.
    positive = cv2.LUT(cv2.subtract(y, blur), _DETAIL_GAIN)
    negative = cv2.LUT(cv2.subtract(blur, y), _DETAIL_GAIN)
    cv2.add(y, positive, dst=y)
    cv2.subtract(y, negative, dst=y)
    return picture.reformat(width, height, 'yuv420p', interpolation='SPLINE', threads=1)


def resize(src, dst, size, progress, *, detail=False, detail_fit=False):
    """Offline CPU export. Never open the recording for writing."""
    count = 0
    with av.open(str(src)) as inp, av.open(str(dst), 'w', options=MP4_OPTIONS) as out:
        video, audio = inp.streams.video[0], inp.streams.audio[0]
        v, a = encoder(out, size), out.add_stream_from_template(audio)
        out.start_encoding()
        for packet in inp.demux(video, audio):
            if packet.stream == audio:
                if packet.dts is not None:
                    packet.stream = a
                    out.mux(packet)
                continue
            for frame in packet.decode():
                progress(count, video.frames)
                if detail_fit:
                    picture = fit(detail_frame(frame, 2 * frame.width, 2 * frame.height), *size)
                else:
                    picture = detail_frame(frame, *size) if detail else fit(frame, *size)
                picture.pts, picture.time_base = count, CLOCK
                out.mux(v.encode(picture))
                count += 1
        out.mux(v.encode())
        if count != video.frames:
            raise ValueError('Export frame count mismatch')
