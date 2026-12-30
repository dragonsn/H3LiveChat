"""Opt-in, reply-local speech leveling before the existing AAC encode."""
from dataclasses import dataclass
import math
import time

import numpy as np


def eligible(parts):
    """One uninterrupted dialogue performance by a single lead."""
    from . import camera, pipeline

    if len(parts) < 2:
        return False
    previous = None
    for part in parts:
        shot = part['shot']
        if (not part.get('text') or shot.get('vocal', 'speech') != 'speech'
                or shot.get('action_mode') != 'keep' or camera.directed(shot)
                or any(shot.get(k) for k in ('supporting_speaker', 'entry_frames', 'cutscene', 'sound',
                                            'music', 'mode_change', 'action', 'reset', 'changed', 'edits',
                                            'conflicts_active'))
                or shot['fields'].get('world') or shot['fields'].get('active_action_silent')):
            return False
        if previous is not None and not pipeline.same_shot(previous, shot):
            return False
        previous = shot
    return True


def measure(path, skip, detector):
    """Read native mono peak at full rate and speech energy at 16 kHz."""
    import av

    with av.open(str(path)) as movie:
        stream = movie.streams.audio[0]
        if stream.start_time != 0 or stream.channels not in (1, 2) or not 16000 <= stream.rate <= 48000:
            raise ValueError('Expected zero-based H3 audio')
        resample = av.AudioResampler(format='flt', layout='mono', rate=16000)
        blocks = []
        peak = 0.
        for frame in movie.decode(stream):
            if frame.format.name != 'fltp' or frame.time is None or frame.time > 8:
                raise ValueError('Unsupported speech track')
            # Use the mono matrix of the native float audio filter graph.
            data = frame.to_ndarray()
            mono = data.sum(axis=0)/math.sqrt(len(data))
            peak = max(peak, float(np.abs(mono).max(initial=0)))
            blocks.extend(r.to_ndarray().ravel() for r in resample.resample(frame))
        blocks.extend(r.to_ndarray().ravel() for r in resample.resample(None))
    pcm = np.concatenate(blocks)[round(skip*16000/24):]
    if not len(pcm) or not np.isfinite(pcm).all():
        raise ValueError('Invalid speech audio')
    detector.reset()
    voiced = np.asarray(detector.feed(pcm)) >= .5
    samples = pcm[:len(voiced)*512].reshape(-1, 512)[voiced]
    if len(samples) < 32:
        return None
    db = 10*math.log10(max(1.e-12, np.mean(samples.astype(np.float64)**2)))
    return db, peak


@dataclass
class Balance:
    """A new instance for each answer. Publication is serial within the answer."""
    first: float | None = None
    last: float | None = None
    volume: float | None = None
    detector: object = None

    def reset(self):
        self.first = self.last = self.volume = None

    def adjust(self, db, peak, volume):
        if (not all(map(math.isfinite, (db, peak, volume))) or db < -40 or peak <= 0
                or not 0 < volume <= 100):
            self.reset()
            return 0.
        if self.first is None or self.volume != volume:
            self.first = self.last = db
            self.volume = volume
            return 0.
        # Favor a smooth join while keeping the first voice as a fixed reference.
        # Leave small expressive variations alone. Never amplify to fill silence.
        target = .6*self.last+.4*self.first
        gap = target-db
        gain = math.copysign(.85*max(0, abs(gap)-1.25), gap)
        if gain > 0:
            # Reserve nearly 2 dB before AAC for peaks and encoder overshoot.
            headroom = 20*math.log10(.8/(peak*volume/100))
            gain = min(gain, 3., max(0., headroom))
        gain = round(max(-5., gain), 2) if abs(gain) >= .15 else 0.
        self.last = db+gain
        return gain

    def process(self, path, skip, volume):
        started = time.perf_counter()
        reason, gain = 'steady', 0.
        try:
            if self.detector is None:
                from .audio_input import SpeechDetector
                self.detector = SpeechDetector()
            reading = measure(path, skip, self.detector)
            if reading is None:
                self.reset()
                reason = 'short'
            else:
                gain = self.adjust(*reading, volume)
                if gain:
                    reason = 'adjusted'
        except Exception:
            # An unavailable analyzer must not prevent normal publication.
            self.detector = None
            self.reset()
            reason = 'unavailable'
        return dict(db=gain, status=reason, ms=round((time.perf_counter()-started)*1000, 2))
