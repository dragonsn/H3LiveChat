"""Adaptive subtitle removal for the calibrated 512x320, 24 fps I420 portrait."""

import cv2 as cv
import numpy as np


def score(y):
    r = y[260:316, 155:357]
    b = cv.morphologyEx(r, cv.MORPH_BLACKHAT, np.ones((5, 5), np.uint8))
    w = cv.morphologyEx(r, cv.MORPH_TOPHAT, np.ones((5, 5), np.uint8))
    return np.count_nonzero((b | w) > 33)


def window(y):
    z = np.array([score(r) >= 500 for r in y], np.uint8)
    return cv.dilate(z[:, None], np.ones((9, 1), np.uint8))[:, 0].astype(bool)


# y=272..307, x=168..343 opaque, soft surround.
yy, xx = np.mgrid[262:318, 158:354].astype(np.float32)
alpha = np.clip(np.minimum.reduce([xx - 158, 353 - xx, yy - 262, 317 - yy]) / 10, 0, 1)
alpha = alpha * alpha * (3 - 2 * alpha)
masks = [alpha, cv.resize(alpha, (98, 28), interpolation=cv.INTER_AREA)]


def translate(ref, r):
    # Direction from current to clean plate. Fit on buckle and strap outside text.
    s = cv.matchTemplate(ref[222:282, 155:323], r[238:266, 179:299], cv.TM_SQDIFF)
    _, _, (i, j), _ = cv.minMaxLoc(s)

    def peak(z, i):
        if i == 0 or i == len(z) - 1:
            return i
        x, y, w = z[i - 1 : i + 2]
        return i + 0.5 * float(x - w) / max(float(x + w - 2 * y), 1)

    dx = peak(s[j], i) - 24
    dy = peak(s[:, i], j) - 16
    # track horizontal offset at the lower edge, independent of vertical translation
    w = cv.matchTemplate(ref[311:319, 115:292], r[311:319, 155:252], cv.TM_SQDIFF)[0]
    low = peak(w, int(w.argmin())) - 40
    return dx, dy, low


def planes(y):
    return y[:320], y[320:400].reshape(160, 256), y[400:].reshape(160, 256)


def side_score(frame):
    return sum(
        cv.countNonZero(
            (
                cv.morphologyEx(
                    frame[270:308, x : x + 46],
                    cv.MORPH_BLACKHAT,
                    np.ones((5, 5), np.uint8),
                )
                > 33
            ).astype(np.uint8)
        )
        for x in (120, 346)
    )


def wide_window(frames, active):
    wide = np.array(
        [a and side_score(r) > 180 for a, r in zip(active, frames)], np.uint8
    )
    return (
        cv.dilate(wide[:, None], np.ones((9, 1), np.uint8))[:, 0].astype(bool) & active
    )


w_alpha = np.hstack(
    [alpha[:, :96], np.repeat(alpha[:, 96:97], 104, axis=1), alpha[:, 96:]]
)
broad = [w_alpha, cv.resize(w_alpha, (150, 28), interpolation=cv.INTER_AREA)]


def patch(frame, ref, wide=False):
    dx, dy, low = translate(ref, frame)
    # Shear ensures contact with the lower edge of the strap even during sway.
    k = (low - dx - 1.2 * dy) / 56
    for c, (u, v) in enumerate(zip(planes(frame), planes(ref))):
        d = 1 if c == 0 else 2
        m = (broad if wide else masks)[d - 1]
        h, w = m.shape
        y, x = 262 // d, (106 if wide else 158) // d
        r = u[y : y + h, x : x + w]
        mat = np.array([[1, k, x + (dx + 3 * k) / d], [0, 1, y + dy / d]], np.float32)
        warped = cv.warpAffine(
            v,
            mat,
            (w, h),
            flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP,
            borderMode=cv.BORDER_REFLECT,
        )
        r[:] = np.clip(r + (warped.astype(np.float32) - r) * m + 0.5, 0, 255)
    return dx, dy, low


def apply(frames, plate=None):
    """Only mutate private decoder output. Discard this buffer on any failure."""
    active = window(frames)
    if plate is None:
        # Any frame outside the caption window can serve; the first frame is not
        # special and often already carries text.
        clean = next((int(i) for i in np.flatnonzero(~active) if score(frames[i]) < 500), None)
        if clean is None:
            raise ValueError("no clean plate in this segment")
        plate = frames[clean]
    wide = wide_window(frames, active)
    for i in np.flatnonzero(active):
        patch(frames[i], plate, wide[i])
    return int(active.sum()), int(wide.sum())


def decode(src, *, short_head=False):
    # Raw stdin has no per-frame PTS. Never retime VFR, nonzero origins or
    # unsupported geometry. The caller can publish those with the original CLI.
    import av

    with av.open(str(src)) as container:
        video = container.streams.video[0]
        if (video.width, video.height, video.average_rate, video.pix_fmt) != (
            512,
            320,
            24,
            "yuv420p",
        ):
            raise ValueError("unsupported subtitle geometry, fps or pixel format")
        if (
            not 1 <= video.frames <= 360
            or video.duration is None
            or (not short_head and video.duration * video.time_base * 24 != video.frames)
        ):
            raise ValueError("unknown or unsupported native duration")
        video.thread_type = "AUTO"
        video.thread_count = 10
        frames = np.empty((video.frames, 480, 512), np.uint8)
        count = 0
        for count, frame in enumerate(container.decode(video), 1):
            if (
                frame.pts is None
                or frame.pts * frame.time_base * 24 != count - 1
                or (frame.width, frame.height, frame.format.name)
                != (512, 320, "yuv420p")
            ):
                raise ValueError("nonuniform video timeline or format")
            for out, plane in zip(planes(frames[count - 1]), frame.planes):
                out[:] = np.ndarray(
                    out.shape, np.uint8, buffer=plane, strides=(plane.line_size, 1)
                )
        if count != video.frames:
            raise ValueError("incomplete native frame sequence")
        return frames
