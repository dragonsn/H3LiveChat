"""Optional CPU face landmarks for the browser's display-only portrait finish."""
import asyncio
from functools import lru_cache
import hashlib
import os
from pathlib import Path
import threading

import cv2
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
import numpy as np

from .config import ROOT


DIGEST = 'ebafce4e3c118d6554634be5c27ab333b4c047a9a8c3faf1d7cf93101c22f0f0'
NAME = 'face_detection_yunet_2026may.onnx'
SLOT = threading.Lock()


class Busy(Exception):
    pass


def model_path():
    if os.getenv('H3_PORTRAIT_YUNET'):
        return Path(os.environ['H3_PORTRAIT_YUNET'])
    base = ROOT.parents[1] if ROOT.parent.name == 'releases' else ROOT
    return base / 'tools' / 'vision' / NAME


@lru_cache(maxsize=1)
def detector():
    path = model_path()
    if path.stat().st_size != 229738 or hashlib.sha256(path.read_bytes()).hexdigest() != DIGEST:
        raise ValueError('Unexpected YuNet weights')
    return cv2.FaceDetectorYN.create(str(path), '', (192, 320), .72, .3, 100,
                                     cv2.dnn.DNN_BACKEND_OPENCV, cv2.dnn.DNN_TARGET_CPU)


def landmarks(faces, scale):
    """Return five points for one unambiguous face, otherwise no mask."""
    if faces is None or not len(faces):
        return []
    ordered = sorted(faces, key=lambda f: float(f[2])*float(f[3]), reverse=True)
    first = ordered[0]
    if len(ordered)>1 and ordered[1][2]*ordered[1][3] > .35*first[2]*first[3]:
        return []
    points = first[4:14].reshape(5, 2) * scale
    left, right, nose, a, b = points
    axis = right-left
    distance = float(np.linalg.norm(axis))
    if not np.isfinite(points).all() or distance < 32 or axis[0] < .7*distance:
        return []
    middle = (right+left)*.5
    # Reject large yaw, implausible landmarks and profiles. No face color prior.
    x, y = axis/distance
    mouth = (a+b)*.5-middle
    if not .45*distance < mouth[1]*x-mouth[0]*y < 1.65*distance:
        return []
    if abs(np.dot(nose-middle, axis)) > .48*distance**2:
        return []
    return np.rint(points).astype(int).ravel().tolist()


def track(path):
    """Bound work to one ordinary H3 clip. Never queue against generation."""
    import av

    if not SLOT.acquire(blocking=False):
        raise Busy()
    try:
        net = detector()
        with av.open(str(path)) as movie:
            stream = movie.streams.video[0]
            stream.thread_count = 1
            w, h = stream.width, stream.height
            if not (128 <= w <= 768 and 128 <= h <= 1024 and stream.average_rate in (16, 24)
                    and 0 < stream.frames <= 360 and stream.start_time == 0):
                raise ValueError('Unsupported portrait clip')
            factor = min(1., 352/max(w, h))
            size = tuple(max(32, round(d*factor/32)*32) for d in (w, h))
            scale = np.array([w/size[0], h/size[1]], np.float32)
            net.setInputSize(size)
            stride = int(stream.average_rate)//4
            samples = []
            count = 0
            for i, frame in enumerate(movie.decode(stream)):
                if i >= stream.frames or frame.width != w or frame.height != h:
                    raise ValueError('Unexpected frame geometry')
                count += 1
                if i % stride and i != stream.frames-1:
                    continue
                small = frame.reformat(width=size[0], height=size[1], format='bgr24').to_ndarray()
                row = landmarks(net.detect(small)[1], scale)
                samples.append([round(float(frame.pts*frame.time_base)*1000), *row])
            if count != stream.frames:
                raise ValueError('Incomplete portrait clip')
            return dict(width=w, height=h, fps=int(stream.average_rate), samples=samples)
    finally:
        SLOT.release()


def install(app, sessions):
    from . import lifecycle

    @app.get('/api/sessions/{sid}/portrait/{seq}')
    async def portrait(sid: str, seq: int, revision: int, request: Request):
        # No attach, last-seen update, settings mutation, user paths or raw frames.
        session = sessions.get(sid)
        token = request.headers.get('X-H3-Attachment')

        def current():
            return (session is not None and sessions.get(sid) is session
                    and lifecycle.current(session) and not lifecycle.switching
                    and token and token == session.attachment and session.revision == revision)

        if not current() or not 0 < seq <= session.sequence:
            raise HTTPException(404)
        if not any(e.get('event') == 'segment' and e.get('sequence') == seq
                   and e.get('revision') == revision for e in reversed(session.events)):
            raise HTTPException(404)
        path = session.directory / f'{seq:04d}.mp4'
        try:
            samples = await asyncio.to_thread(track, path)
        except Busy:
            raise HTTPException(429, 'Portrait detector busy') from None
        except (ValueError, OSError, RuntimeError, cv2.error, ImportError, IndexError):
            raise HTTPException(503, 'Portrait detector unavailable') from None
        if not current() or await request.is_disconnected():
            raise HTTPException(409)
        return JSONResponse(samples, headers={'Cache-Control': 'private, no-store'})
