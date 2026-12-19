"""CPU-only input guard. The selected cache lineage is the only counter."""
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

from . import storage


VERSION = 'v1'
KERNEL, SIGMA, GAIN, LIMIT = 5, 0.85, 0.25, 5


def gray(bgr):
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)


def metrics(y):
    sigma = float(y.std())
    g = cv2.magnitude(cv2.Sobel(y, cv2.CV_32F, 1, 0), cv2.Sobel(y, cv2.CV_32F, 0, 1))
    return dict(s_sigma=float(g.mean()) / sigma if sigma else 0.,
                e100_pct=float((g > 100).mean() * 100))


def over(base, current):
    return (base['s_sigma'] > 0 and current['s_sigma'] >= base['s_sigma'] * 1.10
            and current['e100_pct'] >= base['e100_pct'] + 1.)


def soften(bgr):
    y = gray(bgr).astype(np.float32)
    delta = GAIN * (cv2.GaussianBlur(y, (KERNEL, KERNEL), SIGMA) - y)
    delta = np.rint(np.clip(delta, -LIMIT, LIMIT))
    return np.clip(bgr.astype(np.float32) + delta[:, :, None], 0, 255).astype(np.uint8)


def _bands(y):
    # Horizontal dark runs between two bright plateaus, indexed by right edge.
    d = np.diff(np.pad((y <= 32).astype(np.int8), ((0, 0), (1, 1))), axis=1)
    rows, left = np.where(d == 1)
    _, right = np.where(d == -1)
    # Sample beyond the gradual shadow on the left and just past the
    # steep rise on the right. Exclude large dark objects.
    valid = (left >= 22) & (right + 8 <= y.shape[1]) & (right - left <= 24)
    rows, left, right = rows[valid], left[valid], right[valid]
    offsets = np.arange(2, 8)
    bright = ((np.median(y[rows[:, None], left[:, None] - 15 - offsets], axis=1) >= 140)
              & (np.median(y[rows[:, None], right[:, None] + offsets], axis=1) >= 150))
    widths = np.zeros(y.shape, np.float32)
    widths[rows[bright], right[bright]] = (right - left)[bright]
    return widths


def wide_band(baseline, previous, current):
    # Conservative native-pixel proxy for the report's cheek scan, without
    # baking the sample's face coordinates into other shots.
    nearby = np.ones((1, 17), np.uint8)
    before = cv2.dilate(_bands(baseline), nearby)

    def support(y):
        width = _bands(y)
        grew = (width >= 12) & (before > 0) & (width >= before * 1.5)
        rows = cv2.dilate(grew.astype(np.uint8), nearby)
        return cv2.boxFilter(rows, -1, (1, 32), normalize=False, borderType=cv2.BORDER_CONSTANT) >= 12

    area = support(current)
    return bool(area.any() and (area & support(previous)).any())


def _lineage(directory, parent, record, preview, cached):
    """Walk only published predecessors, newest first. Never scan sibling IDs."""
    chain = []
    seen = set()
    cid = directory.name
    while parent and parent.get('version') == record['version'] and parent.get('character') == cid:
        token = parent['id']
        if token in seen:
            raise ValueError('Cyclic idle parent chain')
        seen.add(token)
        request = directory / (token + '.request.json')
        if not request.is_file():
            break
        req = json.loads(request.read_bytes())
        if any(req.get(k) != preview[k] for k in ('prompt', 'size')):
            break
        image = req.get('first_frame')
        if not image or req.get('refs') != [image]:
            break
        marker = parent.get('idle_soften', {})
        previous = parent.get('parent')
        if not previous or previous.startswith('speech:'):
            # Each director cut commits a new tail and version.
            if record.get('tail') and Path(image) != directory.parents[1] / record['tail']:
                return []  # This entire branch descends from a different shot.
            chain.append((token, False))
            break
        expected = marker.get('file') if marker.get('applied') else previous + '.tail.png'
        if not expected or Path(image) != directory / expected:
            break
        chain.append((token, bool(marker.get('applied'))))
        parent = cached(previous, cid)
    return chain


def prepare(first, parent, record, preview, cached):
    """Decide for one candidate. Only a selected child can carry a filter marker."""
    chain = _lineage(first.parent, parent, record, preview, cached)
    processed = [i for i, (_, applied) in enumerate(chain) if applied]
    # Distance zero means the selected parent itself used a softened input.
    cooldown = max(0, 2 - processed[0]) if processed else 0
    info = dict(depth=len(chain), baseline=None, current=None, over=False,
                triggered=False, cooldown=cooldown, rounds=len(processed),
                would_escalate=None, applied=False, file=None)
    if not chain:
        return first, info

    def read(token):
        path = first.parent / (token + '.tail.png')
        return gray(cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR))

    data = first.read_bytes()
    bgr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    y = gray(bgr)
    base_id = chain[-1][0]
    baseline = read(base_id) if len(chain) > 1 else y
    base = metrics(baseline)
    current = metrics(y) if len(chain) > 1 else base
    info.update(baseline_id=base_id, baseline=base, current=current, over=over(base, current))
    if len(chain) < 2:
        return first, info
    previous = read(chain[1][0]) if len(chain) >= 3 else baseline
    if len(chain) >= 3 and wide_band(baseline, previous, y):
        info['would_escalate'] = 'wide_band'
    elif not cooldown and info['over'] and len(processed) >= 2:
        info['would_escalate'] = 'two_rounds'
    # The preceding observation must also be outside the two skipped requests.
    elif (info['over'] and len(chain) >= 3 and (not processed or processed[0] > 2)
          and over(base, metrics(previous))):
        digest = hashlib.sha256(data).hexdigest()
        algorithm = f'{VERSION}-k{KERNEL}-s{SIGMA}-g{GAIN}-l{LIMIT}'
        dest = first.with_name(f'soften-{algorithm}-{digest}.png')
        if not dest.exists():
            ok, png = cv2.imencode('.png', soften(bgr))
            if not ok:
                raise ValueError('Cannot encode idle input')
            storage.atomic_bytes(dest, png.tobytes())
        info.update(triggered=True, applied=True, file=dest.name,
                    source_sha256=digest, algorithm=algorithm)
        return dest, info
    return first, info
