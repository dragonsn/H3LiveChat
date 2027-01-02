"""Dual history for seven-slot latent continuations. No global fallback."""
from . import camera
import hashlib
import json
import logging
from math import prod
import os
from pathlib import Path
from typing import NamedTuple

import numpy as np


class Scheme(NamedTuple):
    interval: int
    mix: float
    target: str


WORLD_CAMERA = 7
CHAT_CAMERA_VERSION = 4
DEFAULT = 'near80'
# Fallback geometry for older split-history builds.
SPLIT_SIZE = '384x640'
SCHEMES = {
    'current': Scheme(8, .90, 'root'),
    'frequent': Scheme(4, .80, 'root'),
    'near90': Scheme(8, .90, 'near'),
    'near80': Scheme(8, .80, 'near'),
    'blend90': Scheme(8, .90, 'blend'),
}


TWO = 'two'
PLAIN = 'plain'
MODES = {*SCHEMES, TWO, PLAIN}


class Link(NamedTuple):
    root: str
    sha: str
    age: int
    auto: bool
    scope: str
    parent_sha: str
    ticket: str | None = None
    near: str | None = None
    near_sha: str | None = None


def enabled():
    from . import handoff
    return (os.getenv('H3_PREFIX_REFRESH') == 'pulse'
            and os.getenv('H3_SPLIT_HISTORY') == '1'
            and handoff.mode() == 'latent' and handoff.PREFIX_STEPS == 7)


def split_supported(p):
    from . import engine
    size = p.get('size')
    if size == SPLIT_SIZE:
        return engine.split_history_dynamic is not False
    if engine.split_history_dynamic is not True or not isinstance(size, str):
        return False
    try:
        width, height = map(int, size.split('x'))
    except ValueError:
        return False
    return min(width, height) > 0 and width % 32 == 0 and height % 32 == 0


def active(p, session=None):
    from . import handoff
    mode = getattr(session, 'reanchor', DEFAULT)
    if mode == TWO:
        return (handoff.PREFIX_STEPS == 7 and p.get('_handoff') == 'latent'
                and p.get('steps') in (4, 8) and p.get('denoise', 1) == 1
                and not p.get('sigmas'))
    return (mode != PLAIN and enabled() and p.get('_handoff') == 'latent'
            and split_supported(p) and p.get('steps') in (4, 8)
            and p.get('denoise', 1) == 1 and not p.get('sigmas'))


def scope(cid, fields):
    # Actions don't change the set. Never cross casts, outfits or sets.
    from . import director
    held = {k: v for k, v in camera.settled(fields).items() if k not in
            ('active_action', 'active_action_silent', 'pose')}
    actor = director.active_catalog().get(cid, {})
    if actor.get('temporary'):
        held['portrait_hash'] = actor['portrait_hash']
    if fields.get('world'):
        held['camera_policy'] = f'world-v{WORLD_CAMERA}'
        if camera.rear_player_view(fields):
            held['camera_policy'] += '-rear-player-v1'
    else:
        # A saved pre-fix refresh root may carry a different actual crop
        # even when the stored framing string never changed.
        held['camera_policy'] = f'chat-v{CHAT_CAMERA_VERSION}'
    return digest(json.dumps([cid, held], sort_keys=True).encode())


def motion_scope(cid, fields):
    # Keep the displayed tail for smooth transitions, but never re-inject
    # a long-term reference from a different sustained action.
    base = scope(cid, fields)
    if not fields.get('active_action'):
        return base
    return digest(json.dumps([base, fields['active_action'],
                              bool(fields.get('active_action_silent'))]).encode())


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
    if not active(p, session):
        return
    parent = p.get('_context')
    ticket = getattr(session, 'redraw_pending', None)
    if getattr(session, 'reanchor', DEFAULT) == TWO:
        # The first two windows are unmodified. Age follows accepted parents,
        # never the order in which speculative renders complete.
        scope = digest(f'{TWO}:{p["size"]}:{scope}'.encode())
        link = pending if '_candidate' in p else getattr(session, 'refresh_roots', {}).get(parent)
        if parent and link and link.scope == scope and link.parent_sha == p['_digest']:
            manual = ticket if ticket != link.ticket and enabled() and split_supported(p) else None
            p['_refresh'] = dict(root=link.root, sha=link.sha, age=link.age,
                                 n=7 if manual else 2 if link.age >= 2 else 0,
                                 auto=True, scope=scope, ticket=manual, reanchor=TWO)
        else:
            p['_refresh'] = dict(root=None, age=0, n=0, auto=True, scope=scope, reanchor=TWO)
            if '_anchor' in p:
                p['_anchor']['reference'] = None
        return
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
    # Freeze the session choice for this render, including speculative children.
    mode = getattr(session, 'reanchor', DEFAULT)
    scheme = SCHEMES[mode]
    collect = scheme.target != 'root' and 2 <= link.age <= 4
    near, near_sha = link.near, link.near_sha
    fire = False
    if ticket or collect or link.age >= (4 if mode == 'current' else scheme.interval):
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
        fire = bool(ticket) or (due(x, r, link.age) if mode == 'current' else link.age >= scheme.interval)
        if collect and not fire and highpass(x) < 1.075 * max(1.e-5, highpass(r)):
            near, near_sha = parent, link.parent_sha
    p['_refresh'] = dict(root=link.root, sha=link.sha, age=link.age,
                         n=7 if fire else 0, auto=True, scope=scope, ticket=ticket)
    # Keep the default payload (and therefore existing idle cache keys) unchanged.
    if mode != 'current':
        p['_refresh']['reanchor'] = mode
    if scheme.target != 'root' and near and not ticket:
        p['_refresh'].update(near=near, near_sha=near_sha)


def successor(p, tail, data=None, *, sha=None):
    from .handoff import context_path
    state = p.get('_refresh')
    if not state:
        return None
    path = context_path(tail, 'latent')
    sha = sha or digest(data if data is not None else path.read_bytes())
    return next_link(state, path, sha)


def next_link(state, path, sha):
    return Link(state['root'] or str(path), state.get('sha', sha),
                1 if state['n'] == 7 else state['age'] + 1, state['auto'],
                state['scope'], sha, state.get('ticket'),
                None if state['n'] else state.get('near'),
                None if state['n'] else state.get('near_sha'))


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
            if saved.get('reference') is not None and hasattr(session, 'anchor_refs'):
                ref = np.asarray(saved['reference'], dtype=np.float32)
                if ref.shape == (24, 2) and np.isfinite(ref).all() and (ref[:, 1] >= 0).all():
                    session.anchor_refs[saved['parent']] = saved['reference']
    except (OSError, ValueError, KeyError, TypeError):
        pass


def commit(session, p, tail, segment, job, *, idle=False, sha=None):
    from . import handoff, storage
    state = p.get('_refresh')
    if not state:
        return
    path = str(handoff.context_path(tail, 'latent'))
    try:
        link = successor(p, tail, sha=sha)
    except OSError:
        return
    roots = session.refresh_roots
    roots[path] = link
    while len(roots) > 512:
        del roots[next(iter(roots))]
    if not idle:
        try:
            saved = dict(parent=path, link=link)
            if state.get('reanchor') == TWO:
                saved['reference'] = getattr(session, 'anchor_refs', {}).get(path)
            storage.atomic_json(snapshot(session), saved)
        except OSError:
            logging.getLogger('uvicorn.error').warning('Cannot save redraw lineage sid=%s', session.id)
    if state['n'] != 7:
        return
    if link.ticket and session.redraw_pending == link.ticket:
        session.redraw_pending = None
    session.redraw_count += 1
    session.emit('reanchor', count=session.redraw_count, segment_index=segment,
                 source='idle' if idle else 'speech', clip=Path(tail).name.split('.')[0],
                 job=job, mode='manual' if link.ticket else 'auto',
                 reanchor=state.get('reanchor', 'current'),
                 parent_age=state['age'], age=link.age, slots=state['n'])


def append_read(grid, x, r, mix=.90):
    import struct
    n = int.from_bytes(grid[:8], 'little')
    header = json.loads(grid[8:8+n])
    offset = len(grid)-8-n
    video = header['video']
    shape = video['shape']
    if (len(shape) != 4 or shape[0] != 24 or shape[1] < 7
            or video['dtype'] != 'F32' or video['data_offsets'] != [0, offset]
            or offset != 4 * prod(shape) or x.shape != (24, 7, *shape[2:]) or x.shape != r.shape):
        raise ValueError('invalid split canvas')
    read = np.ascontiguousarray(x + mix*(r-x), dtype='<f4')
    header['h3_read_v1'] = dict(dtype='F32', shape=read.shape, data_offsets=[offset,offset+read.nbytes])
    buf = json.dumps(header).encode()
    buf += b' ' * (-len(buf) % 8)
    return b''.join((struct.pack('<Q', len(buf)), buf, memoryview(grid)[8+n:], read))


def early_slots(state, size):
    from .handoff import read_tail
    if state and state['n'] == 2 and state.get('reanchor') == TWO:
        try:
            return read_tail(verified(state['root'], state['sha']), size)[:, :2]
        except (OSError, ValueError, KeyError, TypeError):
            # A pruned optional root must not invalidate the actual parent.
            state.update(root=None, age=0, n=0)
            state.pop('sha', None)
    return None


def condition_grid(raw, data, size, state):
    if not state or state['n'] != 7:
        return raw
    from .handoff import read_tail
    # Explicit redraws always return to the original root at the usual strength.
    scheme = SCHEMES['current' if state.get('ticket') else state.get('reanchor', 'current')]
    recent = None
    if scheme.target != 'root' and state.get('near'):
        try:
            recent = read_tail(verified(state['near'], state['near_sha']), size)
        except (OSError, ValueError, KeyError, TypeError):
            pass  # An intermediate tail may have been pruned.
    if recent is not None and scheme.target == 'near':
        target = recent
    else:
        root = data if digest(data) == state['sha'] else verified(state['root'], state['sha'])
        target = read_tail(root, size)
        if recent is not None:
            target = .5 * (target + recent)
    return append_read(raw, read_tail(data, size), target, scheme.mix)
