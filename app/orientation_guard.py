"""Offline benchmark analysis only. Generation and publication do not call this module."""
from collections import Counter
from functools import lru_cache
import threading

import cv2
import numpy as np


class OrientationError(RuntimeError):
    def __init__(self, reason, **metadata):
        self.details = dict(reason=reason, **metadata)
        super().__init__(reason)


@lru_cache(maxsize=1)
def _detector():
    from . import portrait_tone
    try:
        return portrait_tone.detector()
    except (OSError, ValueError, cv2.error, AttributeError):
        return None


_haar_lock = threading.Lock()


@lru_cache(maxsize=1)
def _haar():
    if hasattr(cv2, 'CascadeClassifier') and hasattr(cv2, 'data'):
        cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalface_default.xml')
        if not cascade.empty():
            return cascade
    return None


def face_score(frame):
    """Reuse the verified local CPU model under the same lock as portrait tracking."""
    from . import portrait_tone
    with portrait_tone.SLOT:
        net = _detector()
        if net is not None:
            net.setInputSize(frame.shape[1::-1])
            faces = net.detect(frame)[1]
            if faces is None:
                return 0.
            return max((float(f[-1]) for f in faces if min(f[2:4]) >= 26), default=0.)
    with _haar_lock:
        if _haar() is None:
            return 0.
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        return float(bool(len(_haar().detectMultiScale(gray, 1.12, 7, minSize=(36,36)))))


def upright(frame):
    """Return the corrective angle as evidence, or None for an inconclusive image."""
    h, w = frame.shape[:2]
    scale = min(1., 480/max(w,h))
    size = tuple(max(32, round(d*scale/32)*32) for d in (w,h))
    image = cv2.resize(frame, size)
    if np.std(image[:,:,1]) < 3:
        return None
    scores = [face_score(image)]
    if scores[0] >= .87:
        return 0
    for turn in (cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE):
        scores.append(face_score(cv2.rotate(image, turn)))
    winner = int(np.argmax(scores))
    if scores[winner] >= .85 and scores[winner] - sorted(scores)[-2] >= .08:
        return 90 * winner
    return None


def check_geometry(actual, expected, rotation=0):
    width, height = map(int, expected.split('x'))
    w, h = actual
    if w*height != h*width or rotation % 360:
        raise OrientationError('geometry', expected=expected, decoded=f'{w}x{h}', rotation=rotation)


def inspect(path, size, skip=0, *, require_upright=False):
    """Sample the actual visible interval. A single tilted face cannot reject a clip."""
    import av
    votes = Counter()
    with av.open(str(path)) as source:
        stream = source.streams.video[0]
        stream.thread_count = 1
        check_geometry((stream.width, stream.height), size, int(stream.metadata.get('rotate', 0)))
        if stream.sample_aspect_ratio and stream.sample_aspect_ratio != 1:
            raise OrientationError('pixel_aspect', pixel_aspect=str(stream.sample_aspect_ratio))
        count = max(1, (stream.frames or 100) - skip)
        picks = {skip + int(count * fraction) for fraction in (.08, .49, .88)}
        for i, frame in enumerate(source.decode(stream)):
            if i < skip:
                continue
            if i == skip:
                check_geometry((frame.width, frame.height), size, getattr(frame, 'rotation', 0))
            if i in picks:
                votes[upright(frame.to_ndarray(format='bgr24'))] += 1
                if i == max(picks):
                    break
    if not votes:
        raise OrientationError('missing_frames')
    for angle in (90, 180, 270):
        if votes[angle] >= 2 and votes[angle] > votes[0]:
            raise OrientationError('sideways', corrective_degrees=angle, samples=votes[angle])
    if require_upright and not votes[0]:
        raise OrientationError('unverified', samples=sum(votes.values()))
    return dict(verdict='upright' if votes[0] else 'inconclusive', upright=votes[0],
                samples=sum(votes.values()), detector='yunet' if _detector() is not None else 'haar' if _haar() is not None else 'unavailable')
