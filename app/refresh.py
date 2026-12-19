"""Dual history for seven-slot latent continuations. No global fallback."""
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import NamedTuple

import numpy as np


class Link(NamedTuple):
    root: str
    sha: str
    age: int
    auto: bool
    scope: str
    parent_sha: str
    ticket: str | None = None


def enabled():
    from . import handoff
    return (os.getenv('H3_PREFIX_REFRESH') == 'pulse'
            and os.getenv('H3_SPLIT_HISTORY') == '1'
            and handoff.mode() == 'latent' and handoff.PREFIX_STEPS == 7)


def active(p):
    return (enabled() and p.get('_handoff') == 'latent'
            and p.get('size') == '384x640' and p.get('steps') in (4, 8)
            and p.get('denoise', 1) == 1 and not p.get('sigmas'))


def scope(cid, fields):
    # Actions don't change the set. Never cross casts, outfits or sets.
    held = {k: v for k, v in fields.items() if k not in
            ('active_action', 'active_action_silent', 'pose')}
    if fields.get('world'):
        held['camera_policy'] = 'world-v2'
    return digest(json.dumps([cid, held], sort_keys=True).encode())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def highpass(x):
    h = x - .25 * (np.roll(x, 1, 2) + np.roll(x, -1, 2) +
                   np.roll(x, 1, 3) + np.roll(x, -1, 3))
    return float(np.sqrt(np.mean(h*h)))


def due(x, root, age):
    if age >= 8:
        return True
    if age < 4:
        return False
    ratio = highpass(x) / max(1.e-5, highpass(root))
    distance = float(np.sqrt(np.mean((x-root)**2)))
    return ratio >= 1.075 and distance >= .46


def verified(path, expected):
    data = Path(path).read_bytes()
    if digest(data) != expected:
        raise ValueError('refresh root changed')
    return data


def plan(session, p, *, scope, pending=None):
    """Only read session state here. A cancelled render consumes nothing."""
    from .handoff import read_tail
    if not active(p):
        return
    parent = p.get('_context')
    ticket = getattr(session, 'redraw_pending', None)
    if not parent:
        p['_refresh'] = dict(root=None, age=0, n=0, auto=True, scope=scope)
        return
    candidate = p.get('_candidate')
    link = pending if candidate is not None else getattr(session, 'refresh_roots', {}).get(parent)
    if not link:
        # Start age at the newly rendered output, never promote an unknown input.
        p['_refresh'] = dict(root=None, age=0, n=0, auto=True, scope=scope)
        return
    if link.scope != scope or link.parent_sha != p['_digest']:
        return
    if ticket == link.ticket:
        ticket = None  # Speculative child of a not-yet-committed redraw.
    # Older same-shot links may still carry the former manual-only bit.
    fire = False
    if ticket or link.age >= 4:
        try:
            # Early-tail overlap can precede the very first disk write.
            clean = (candidate if candidate is not None and parent == link.root
                     else verified(link.root, link.sha))
            if digest(clean) != link.sha:
                return
            r = read_tail(clean, p['size'])
        except (OSError, ValueError, KeyError, TypeError):
            return
        x = read_tail(candidate or verified(parent, p['_digest']), p['size'])
        fire = bool(ticket) or due(x, r, link.age)
    p['_refresh'] = dict(root=link.root, sha=link.sha, age=link.age,
                         n=7 if fire else 0, auto=True, scope=scope, ticket=ticket)


def successor(p, tail, data=None):
    from .handoff import context_path
    state = p.get('_refresh')
    if not state:
        return None
    path = context_path(tail, 'latent')
    sha = digest(data if data is not None else path.read_bytes())
    return Link(state['root'] or str(path), state.get('sha', sha),
                1 if state['n'] else state['age'] + 1, state['auto'],
                state['scope'], sha, state.get('ticket'))


def snapshot(session):
    return Path(__file__).resolve().parents[1]/'handoff-cache'/session.id/'refresh.json'


def restore(session):
    # Reopen only this call's last committed speech branch, never pending work.
    try:
        saved = json.loads(snapshot(session).read_bytes())
        link = Link(*saved['link'])
        if (Path(saved['parent']).parent == snapshot(session).parent
                and type(link.age) is int and link.age > 0 and type(link.auto) is bool
                and isinstance(link.root, str) and isinstance(link.sha, str)):
            session.refresh_roots[saved['parent']] = link
    except (OSError, ValueError, KeyError, TypeError):
        pass


def commit(session, p, tail, segment, job, *, idle=False):
    from . import handoff, storage
    state = p.get('_refresh')
    if not state:
        return
    path = str(handoff.context_path(tail, 'latent'))
    try:
        link = successor(p, tail)
    except OSError:
        return
    roots = session.refresh_roots
    roots[path] = link
    while len(roots) > 512:
        del roots[next(iter(roots))]
    if not idle:
        try:
            storage.atomic_json(snapshot(session), dict(parent=path, link=link))
        except OSError:
            logging.getLogger('uvicorn.error').warning('Cannot save redraw lineage sid=%s', session.id)
    if not state['n']:
        return
    if link.ticket and session.redraw_pending == link.ticket:
        session.redraw_pending = None
    session.redraw_count += 1
    session.emit('reanchor', count=session.redraw_count, segment_index=segment,
                 source='idle' if idle else 'speech', clip=Path(tail).name.split('.')[0],
                 job=job, mode='manual' if link.ticket else 'auto',
                 parent_age=state['age'], age=link.age, slots=state['n'])


def append_read(grid, x, r):
    import struct
    n = int.from_bytes(grid[:8], 'little')
    header = json.loads(grid[8:8+n])
    offset = len(grid)-8-n
    if header['video']['data_offsets'] != [0, offset] or x.shape != (24,7,40,24) or x.shape != r.shape:
        raise ValueError('invalid split canvas')
    read = np.ascontiguousarray(x + .90*(r-x), dtype='<f4')
    header['h3_read_v1'] = dict(dtype='F32', shape=read.shape, data_offsets=[offset,offset+read.nbytes])
    buf = json.dumps(header).encode()
    buf += b' ' * (-len(buf) % 8)
    return struct.pack('<Q', len(buf)) + buf + grid[8+n:] + read.tobytes()


def condition_grid(raw, data, size, state):
    if not state or not state['n']:
        return raw
    from .handoff import read_tail
    root = data if digest(data) == state['sha'] else verified(state['root'], state['sha'])
    return append_read(raw, read_tail(data, size), read_tail(root, size))
