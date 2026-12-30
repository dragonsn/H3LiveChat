"""Offline motion-compensated sampling on the recorded grid, before 2x VSR."""
import json

import av
import cv2
import numpy as np

from . import production_media as movie


def boundaries(source, meta):
    """Do not sample across joins, including visually similar independent takes."""
    doc = json.loads((source.parent / 'manifest.json').read_bytes())
    if doc['result']['sha256'] != meta['sha256']:
        raise ValueError('Recording manifest changed')
    ends, count = set(), 0
    for clip in doc['segments']:
        if type(clip['frames']) is not int or clip['frames'] <= 0:
            raise ValueError('Invalid recording segment')
        count += clip['frames']
        ends.add(count)
    if count != meta['frames']:
        raise ValueError('Recording timeline changed')
    return ends


class Sampler:
    """Keep only adjacent source luma planes. Never feed enhanced pixels back in."""

    def __init__(self, width, height):
        self.flow = cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_ULTRAFAST)
        self.grid = np.empty((height, width, 2), np.float32)
        self.grid[:, :, 0] = np.arange(width)
        self.grid[:, :, 1] = np.arange(height)[:, None]

    def sample(self, y, previous, following):
        # Warp real neighboring observations back to this frame at subpixel
        # positions. Downweight local disagreement at motion/occlusion edges.
        base = y.astype(np.float32)
        fused = base.copy()
        for neighbor in (previous, following):
            if neighbor is None:
                continue
            motion = self.flow.calc(y, neighbor, None)
            aligned = cv2.remap(neighbor, self.grid + motion, None, cv2.INTER_CUBIC,
                                borderMode=cv2.BORDER_REPLICATE)
            error = aligned - base
            disagreement = cv2.blur(cv2.absdiff(aligned, y), (3, 3)).astype(np.float32)
            weight = np.maximum(0, 1 - disagreement / 12)
            fused += .22 * weight * np.clip(error, -8, 8)
        # Two bounded inverse-filter steps compensate for resampling blur.
        # Keep the original chroma and limit overshoot on high-contrast edges.
        estimate = fused
        for _ in range(2):
            estimate = estimate + .55 * (fused - cv2.GaussianBlur(estimate, (3, 3), .6))
        delta = np.clip(np.rint(estimate - base), -8, 8)
        return np.clip(base + delta, 0, 255).astype(np.uint8)


def second_pass(source, dest, meta, progress):
    """Lossless YUV intermediate and packet-copied AAC, one output per input frame."""
    ends = boundaries(source, meta)
    size = meta['width'], meta['height']
    sampler = Sampler(*size)
    count = 0
    with av.open(str(source)) as inp, av.open(str(dest), 'w', options=movie.MP4_OPTIONS) as out:
        video, audio = inp.streams.video[0], inp.streams.audio[0]
        v = movie.encoder(out, size)
        v.options = dict(preset='ultrafast', crf='0', g='48')
        a = out.add_stream_from_template(audio)
        out.start_encoding()
        previous = pending = None

        def emit(following):
            nonlocal count, previous
            progress(count, meta['frames'])
            current = pending[:video.height].copy()
            pending[:video.height] = sampler.sample(current, previous, following)
            previous = current
            picture = av.VideoFrame.from_ndarray(pending, format='yuv420p')
            picture.pts, picture.time_base = count, movie.CLOCK
            out.mux(v.encode(picture))
            count += 1

        for packet in inp.demux(video, audio):
            if packet.stream == audio:
                if packet.dts is not None:
                    packet.stream = a
                    out.mux(packet)
                continue
            for frame in packet.decode():
                if (frame.width, frame.height) != size:
                    raise ValueError('Recording geometry changed')
                pixels = frame.to_ndarray(format='yuv420p')
                if pending is not None:
                    emit(pixels[:video.height])
                pending = pixels
                if count + 1 in ends:
                    emit(None)
                    previous = pending = None
        if pending is not None or count != meta['frames']:
            raise ValueError('Incomplete recording')
        out.mux(v.encode())
    movie.probe(dest, count)
    return dict(algorithm='DIS cubic luma', neighbors=2, iterations=2, segments=len(ends),
                frames=count, audio='copy', intermediate_bytes=dest.stat().st_size)
