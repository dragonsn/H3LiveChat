"""Remove delayed copies of a known local game clip from 16 kHz mic blocks.

Browser echo cancellation stays enabled. This extra pass uses the exact
published track as a reference, even if output is on a separate device.
No microphone data or model state is shared between calls.
"""
from collections import deque

import numpy as np
from scipy.linalg import cho_factor, cho_solve
from scipy.signal import correlate, lfilter

RATE = 16_000
BLOCK = RATE // 10
RADIUS = 8               # Samples on either side of one acoustic path.
HISTORY = RATE // 5      # Up to 200 ms of reflections behind the direct path.
MAX_PATHS = 9
MIN_ECHO_MATCH = .45


def _energy(a):
    return float(a @ a)


def _alignment(source, block):
    """Find a delayed copy independent of gain, polarity and relative clock."""
    x = source[1:] - .94 * source[:-1]
    y = block[1:] - .94 * block[:-1]
    dots = correlate(x, y, mode='valid', method='fft')
    sums = np.cumsum(np.r_[0., x*x], dtype=np.float64)
    power = sums[len(y):] - sums[:-len(y)]
    norm = np.sqrt(np.maximum(1.e-7, power) * max(1.e-8, _energy(y)))
    scores = np.abs(dots) / norm
    peak = int(scores.argmax())
    return peak, float(scores[peak])


def _paths(source, start, delays):
    # A few slow decays span low-frequency room and speaker responses
    # that outlive the short, sample-accurate taps.
    x, memory = source
    windows = np.lib.stride_tricks.sliding_window_view(x, RADIUS*2+1)
    return np.ascontiguousarray(np.hstack(
        [a for b in delays for a in (windows[start+b-RADIUS:start+b-RADIUS+BLOCK],
                                     memory[start+b:start+b+BLOCK])]))


def _fit(source, start, block, prior=None):
    """Fit a small FIR per reflection. Only add an independently aligned peak."""
    delays = list(prior) if prior else [0]
    while True:
        x = _paths(source, start, delays)
        lhs = x.T @ x
        # A vowel can make adjacent taps nearly collinear. The direct tap
        # can have little energy when only the end of a reflection remains.
        lhs.flat[::len(lhs)+1] += 1.e-5 * max(1.e-6, float(np.max(lhs.diagonal())))
        # Regularization makes this a positive definite system. Avoid
        # general multi-threaded LU on each small block. Solve in double
        # precision to keep the next path search stable on quiet tails.
        factor = cho_factor(lhs.astype(np.float64), check_finite=False)
        weights = cho_solve(factor, x.T @ block, check_finite=False).astype(np.float32)
        residual = block - x @ weights
        ratio = _energy(residual) / _energy(block)
        if ratio < .0005 or len(delays) >= MAX_PATHS:
            break
        peak, score = _alignment(source[0][start-HISTORY:start+BLOCK+24], residual)
        offset = peak-HISTORY
        if score < .15 or any(abs(offset-k) <= RADIUS for k in delays):
            break
        delays.append(offset)
    return delays, weights, ratio, residual


class Reference:
    """One clip, one mic, sequential blocks. Leave uncorrelated audio alone."""

    def __init__(self, samples):
        if samples.ndim != 1 or not 0 < len(samples) <= 10*RATE or not np.all(np.isfinite(samples)):
            raise ValueError('Expected a finite mono game clip up to 10 seconds')
        self.signal = np.pad(samples, (RATE, RATE)).astype(np.float32)
        memory = []
        # The negative pole supplies high-frequency responses as well as
        # the slower decays used by the two low-frequency branches.
        for pole in (.82, .95, -.50):
            x = self.signal
            for _ in range(3):
                x = lfilter([1.-pole], [1., -pole], x).astype(np.float32)
                memory.append(x)
        self.basis = self.signal, np.stack(memory, axis=1)
        self.start = self.model = None
        self.misses = 0
        self.blocks = self.filtered = 0

    def block(self, x):
        if x.shape != (BLOCK,) or not np.all(np.isfinite(x)):
            raise ValueError('Expected a finite 100 ms mic block')
        self.blocks += 1
        start = self.start
        low, high = HISTORY + RADIUS, len(self.signal)-64
        if start is not None:
            self.start += BLOCK
            if start < low or start+BLOCK > high:
                self.start = self.model = None
                return x
            low = max(low, start-32)
            high = min(high, start+BLOCK+32)
        power = _energy(x)
        if power < .0002:
            return x
        pos, match = _alignment(self.signal[low:high], x)
        if start is None:
            if match < MIN_ECHO_MATCH:
                return x
            start = low + pos
        best, ratio = x, 1.
        if self.model is not None:
            delays, weights, _ = self.model
            residual = x - _paths(self.basis, start, delays) @ weights
            ratio = _energy(residual) / power
            if ratio <= 1.:
                best = residual
        # A reflection may dominate a block where the direct signal has
        # stopped. Only a confident primary fit can update the room model.
        primary = match >= MIN_ECHO_MATCH or ratio < .18
        if (primary or self.model is not None) and ratio > .0001:
            try:
                delays, weights, error, residual = _fit(self.basis, start, x)
            except np.linalg.LinAlgError:
                return best
            if error < (.37 if primary else .08) and error < ratio:
                best, ratio = residual, error
                if self.model is None or (primary and error <= max(.001, self.model[2])):
                    self.model = delays, weights, error
                    self.start = start+BLOCK
        if self.model is not None and ratio > .0025:
            # Refit the known paths when a late echo outlasts the lead.
            # A second fit must explain over 92 percent of this block. It
            # never trains the model on a possible independent speaker.
            try:
                _, _, error, residual = _fit(self.basis, start, x, self.model[0])
                if error < min(.08, ratio):
                    best, ratio = residual, error
            except np.linalg.LinAlgError:
                pass
        if self.model is None:
            return x
        self.misses = self.misses+1 if ratio >= 1. else 0
        if self.misses >= 3:
            # A route change, seek or stall can invalidate the sample clock.
            self.start = self.model = None
            self.misses = 0
        if best is x:
            return x
        self.filtered += 1
        # After >26 dB cancellation, avoid re-amplifying the quiet residue
        # in the independently normalized VAD. Never shorten the block.
        return best * .01 if ratio < .0025 else best


class Playback:
    """A socket can refer only to the session's approved or displayed clip."""

    def __init__(self):
        self.sequence = 0
        self.wait_for_end = False
        self.track = None
        self.remaining = 0
        # Only aggregate levels. The VAD has a 20 s utterance limit.
        self.levels = deque(maxlen=200)

    def select(self, session, sequence, *, wait_for_end=False):
        """Called off the event loop, serialized with capture by the WS reader."""
        if type(sequence) is not int or not 0 <= sequence <= session.sequence:
            raise ValueError('Invalid playback sequence')
        if not sequence:
            self.sequence = 0
            self.wait_for_end = False
            # A little audio can remain on the return path after playout.
            self.remaining = min(4, self.remaining)
            return
        event = session.pending.get(sequence)
        if event is None:
            from . import game_turn
            event = game_turn.published(session, sequence)
        if event is None and session.displayed != f'speech:{sequence}':
            return
        self.wait_for_end = wait_for_end or bool(event and (
            event.get('cutscene') or event.get('continuous_audio')))
        if self.sequence == sequence:
            return
        self.sequence = sequence
        self.track = None
        self.remaining = 0
        if event and event.get('audio') == 'none':
            return
        from .native_asr import _decode_mono
        try:
            samples = _decode_mono(session.directory / f'{sequence:04d}.mp4')
            self.track = Reference(samples)
            self.remaining = len(samples)//BLOCK + 12
        except (ImportError, OSError, ValueError, IndexError, RuntimeError) as exc:
            return type(exc).__name__

    def filter(self, block):
        result = block
        if self.track is not None and self.remaining:
            self.remaining -= 1
            result = self.track.block(block)
            if not self.remaining:
                self.track = None
        self.levels.append((_energy(block), _energy(result)))
        return result

    def only_echo(self, samples):
        """Confirm a quiet VAD residual against the same span before cancellation."""
        n, remainder = divmod(samples, 4800)
        if remainder or not 4 <= n <= len(self.levels):
            return False
        raw, clean = zip(*list(self.levels)[-n:])
        # Silero receives per-block gain. A tail can sound like speech after
        # that gain even if the known track explains over 99% of its energy.
        # Preserve an independent near-end peak or any substantial residual.
        return (sum(clean) < .01*sum(raw) and max(clean) < .025*max(raw)
                and max(clean) < BLOCK*10**(-36/10))
