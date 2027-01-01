"""Per-anchor continuation. Never look up the last completed job globally."""
import base64
import hashlib
import json
import os

DWD = os.getenv('H3_DWD') == '1'
from pathlib import Path
import struct
import subprocess

import numpy as np
from . import character_pack, storage, refresh, h3_prompt

PREFIX_STEPS = 7
OVERLAP = 22
# Original request -> (native frames, delivered frames). Short dialogue
# keeps its 100-frame player contract. A long shot gets 119 new pictures.
WINDOWS = {100: (124, 100), 102: (124, 102), 124: (141, 119)}
# Silent idle only. 119/24 s rounds to 79 frames at 16 fps. H3 adds
# 17 frames per five positions, so 22 + ceil(79/17)*17 = 107.
IDLE_WINDOW = (107, 79, 16)
# Continuous sessions use every new frame, including the six previously
# removed during silent retiming. The 22-frame frozen prefix is still excluded.
CONTINUOUS_WINDOW = (107, 107 - OVERLAP, 16)
# First successor has only a single speech clip of lead. Use 4 complete
# groups of 17 fresh pictures instead of 5. No temporal subsampling.
FIRST_WINDOW = (90, 90 - OVERLAP, 16)


def publication(payload):
    if '_publish_fps' in payload:
        return payload['_publish_frames'], OVERLAP if payload.get('_context') else 0
    if payload.get('_handoff') == 'latent' and payload.get('_context'):
        return payload['_publish_frames'], OVERLAP
    return payload['frames'], 0


def mode():
    value = os.getenv('H3_HANDOFF', 'latent')
    if value not in ('off', 'latent', 'video'):
        raise ValueError('H3_HANDOFF must be off, latent or video')
    return value


def read_tail(data, size):
    w, h = map(int, size.split('x'))
    if min(w, h) <= 0 or w % 32 or h % 32:
        raise ValueError('unaligned latent geometry')
    shape = [24, 7, h // 16, w // 16]
    n = int.from_bytes(data[:8], 'little')
    if not 0 < n <= 65536 or len(data) != 8 + n + 4 * np.prod(shape):
        raise ValueError('wrong tail length')
    info = json.loads(data[8:8+n])['video']
    if info != dict(dtype='F32', shape=shape, data_offsets=[0, len(data)-8-n]):
        raise ValueError('wrong tail format')
    tail = np.frombuffer(data, '<f4', offset=8+n).reshape(shape)
    if not np.isfinite(tail).all():
        raise ValueError('non-finite tail')
    return tail


def plan_anchor(session, payload, *, idle=False, pending=None):
    """Follow the selected parent in this session, never a global last render."""
    settings = getattr(session, 'anchor', None)
    if getattr(session, 'anchor_auto', False) and payload.get('_handoff') == 'latent':
        from . import engine
        settings = engine.default_anchor(*map(int, payload['size'].split('x')))
    if not settings or not settings['enabled'] or payload.get('_handoff') != 'latent':
        return
    ref = pending if '_candidate' in payload else session.anchor_refs.get(payload.get('_context'))
    if ref is not None or not idle or getattr(session, 'anchor_auto', False):
        payload['_anchor'] = dict(strength=settings['strength'], reference=ref)


def remember_anchor(session, payload, tail_path, result=None):
    refs = getattr(session, 'anchor_refs', None)
    if refs is None or payload.get('_handoff') != 'latent':
        return
    # Idle cache hits follow the same lineage. Keep the reference across a
    # temporary disable, but never apply it unless explicitly enabled.
    ref = refs.get(payload.get('_context'))
    state = payload.get('_refresh', {})
    if state.get('reanchor') == refresh.TWO and not state['age']:
        ref = None
    if result and 'anchor_reference' in result:
        ref = result.pop('anchor_reference')
    if ref is not None:
        refs[str(context_path(tail_path, 'latent'))] = ref


def request_log(payload):
    """Keep full channel statistics out of the public runtime directory."""
    if '_refresh' in payload:
        payload = dict(payload)
        state = payload.pop('_refresh')
        payload['_refresh'] = dict(n=state['n'], age=state['age'],
                                   automatic=state['auto'], manual=bool(state.get('ticket')))
        if state.get('reanchor') == refresh.TWO:
            payload['_refresh']['scheme'] = refresh.TWO
    if '_candidate' in payload:
        payload = dict(payload)
        del payload['_candidate']
    anchor = payload.get('_anchor')
    if not anchor:
        return payload
    ref = anchor['reference']
    return dict(payload, _anchor=dict(strength=anchor['strength'],
                mode='apply' if ref is not None else 'capture',
                reference_sha256=hashlib.sha256(json.dumps(ref).encode()).hexdigest() if ref is not None else None))


def anchor_reference(data):
    length = int.from_bytes(data[:8], 'little')
    if not 0 < length <= 65536:
        raise ValueError('invalid Anchor tail header')
    raw = json.loads(data[8:8+length]).get('__metadata__', {}).get('h3_anchor_v1')
    if not raw:
        raise ValueError('渲染器未返回 Anchor 首段统计')
    ref = np.asarray(json.loads(raw), dtype=np.float32)
    if ref.shape != (24, 2) or not np.isfinite(ref).all() or (ref[:, 1] < 0).any():
        raise ValueError('invalid Anchor statistics')
    return ref.tolist()


def canvas(data, size, frames, *, speech=False, anchor=None, early=None):
    if frames not in (90, 107, 124, 141) or (speech and frames < 124):
        raise ValueError('unsupported handoff window')
    tail = read_tail(data, size)
    positions = PREFIX_STEPS + (frames - OVERLAP) // 17 * 5
    shape = (len(tail), positions, *tail.shape[2:])
    padding = bytes((positions - PREFIX_STEPS) * tail[0, 0].nbytes)
    nbytes = tail.nbytes + len(tail) * len(padding)
    metadata = {'h3_live_prefix_v1': str(PREFIX_STEPS)}
    # Only opt in on a live canvas whose first 22 pictures are discarded.
    decode = os.getenv('H3_LIVE_DECODE', 'off')
    if decode in ('reuse', 'skip') and OVERLAP == 22 and PREFIX_STEPS == 7:
        metadata['h3_live_decode_v1'] = decode
    if anchor and anchor['reference'] is not None:
        metadata['h3_anchor_v1'] = json.dumps(anchor, separators=(',', ':'), allow_nan=False)
    if speech:
        metadata['h3_live_quiet_v1'] = str(OVERLAP)
    header = json.dumps(dict(__metadata__=metadata,
                             video=dict(dtype='F32', shape=shape,
                                        data_offsets=[0, nbytes]))).encode()
    header += b' ' * (-len(header) % 8)
    # H3 stores one contiguous prefix per channel. Reuse its zero padding
    # while joining the channel views directly into the final request.
    parts = [struct.pack('<Q', len(header)), header]
    for i, channel in enumerate(tail):
        if early is not None:
            parts.extend((early[i], channel[2:], padding))
        else:
            parts.extend((channel, padding))
    return b''.join(parts)


def context_path(anchor, kind):
    # Ordinary media needs a separate cache. The private runtime subtree is
    # excluded from /media, so a replaceable idle can own all its sidecars.
    root = Path(__file__).resolve().parents[1]
    relative = Path(anchor).resolve().relative_to((root/'runtime').resolve())
    base = 'runtime' if relative.parent == Path('private/temp-idle') else 'handoff-cache'
    return (root/base/relative).with_suffix(
        '.safetensors' if kind == 'latent' else '.mp4')


def video_tail(src, dest):
    temp = storage.temporary(dest)
    try:
        subprocess.run(['ffmpeg', '-v', 'error', '-sseof', '-1.55', '-i', str(src),
                        '-an', '-vf', 'reverse,trim=end_frame=24,reverse,setpts=N/(24*TB)',
                        '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '16',
                        '-pix_fmt', 'yuv420p', str(temp)], check=True, timeout=8)
        os.replace(temp, dest)
    finally:
        temp.unlink(missing_ok=True)


def without_picture(prompt, *, continuing):
    """Remove reference cues when a cut or a latent tail replaces the image."""
    if h3_prompt.TEXT_LEAD.search(prompt):
        prompt = prompt.replace(h3_prompt.PICTURE_CUE, '')
    for noun in ('person', 'character'):
        cue = f'The same {noun}.' if continuing else f'One {noun}.'
        prompt = prompt.replace(f'The {noun} in <Picture 1>.', cue)
    return prompt


def condition(payload, anchor, kind):
    """One explicit bootstrap for legacy inputs, then require the selected sidecar."""
    payload['_handoff'] = kind
    if not anchor:
        return 'bootstrap'
    path = context_path(anchor, kind)
    marker = Path(anchor).with_suffix('.handoff')
    if not marker.exists():
        if path.exists():
            raise ValueError('incomplete handoff for selected parent')
        return 'bootstrap'
    saved = json.loads(marker.read_bytes())
    if saved['kind'] != kind:
        raise ValueError('context mode changed, reset the shot to start a new chain')
    data = path.read_bytes() if path.is_file() else None
    if not data or hashlib.sha256(data).hexdigest() != saved['sha256']:
        raise ValueError('missing or corrupt handoff for selected parent')
    # A resumed call can have a different grid after an engine restart.
    # Earlier markers omitted geometry, so read it from the tensor header.
    previous = saved.get('size')
    if kind == 'latent' and not previous:
        length = int.from_bytes(data[:8], 'little')
        if not 0 < length <= 65536:
            raise ValueError('invalid tail header')
        _, _, rows, cols = json.loads(data[8:8+length])['video']['shape']
        previous = f'{cols*16}x{rows*16}'
    if previous and previous != payload['size']:
        if character_pack.portrait_id(payload):
            payload.pop('first_frame', None)
            return 'bootstrap'
        from .latent import portrait_path
        ref = str(portrait_path(anchor, tuple(map(int, payload['size'].split('x')))))
        payload['refs'] = [ref]
        if 'first_frame' in payload:
            payload['first_frame'] = ref
        return 'bootstrap'
    return _continue(payload, path, kind, saved['sha256'])


def candidate(payload, anchor, data):
    # Forward the immutable native tensor. The marker, PNG and postprocess
    # history only become usable after the parent's publication succeeds.
    read_tail(data, payload['size'])
    payload['_handoff'] = 'latent'
    payload['_candidate'] = data
    return _continue(payload, context_path(anchor, 'latent'), 'latent', hashlib.sha256(data).hexdigest())


def _continue(payload, path, kind, digest):
    # A video would replace the only picture slot. Start a fresh pack shot.
    if kind == 'video' and (character_pack.portrait_id(payload) or payload.get('_prop_refs')):
        payload.pop('first_frame', None)
        return 'bootstrap'
    payload['_context'] = str(path)
    payload['_digest'] = digest
    payload.pop('first_frame', None)
    # A pack portrait conditions identity independently of the seven-slot tail.
    # Video continuation instead occupies the reference slot itself.
    if kind == 'latent' and (character_pack.portrait_id(payload) or payload.get('_prop_refs')):
        payload['frames'], payload['_publish_frames'] = WINDOWS[payload['frames']]
        return kind
    if kind == 'video':
        payload.pop('ref_audio', None)
    if h3_prompt.structured(payload['prompt']):
        payload['prompt'] = h3_prompt.continuation(payload['prompt'], kind)
    if kind == 'video':
        payload['refs'] = [str(path)]
        payload['prompt'] = payload['prompt'].replace('<Picture 1>', '<Video 1>')
    else:
        payload['frames'], payload['_publish_frames'] = WINDOWS[payload['frames']]
        payload.pop('refs', None)
        payload['prompt'] = without_picture(payload['prompt'], continuing=True)
    return kind


def prepare(wire, *, binary=False):
    state = wire.pop('_refresh', None)
    kind = wire.pop('_handoff')
    anchor = wire.pop('_anchor', None)
    path = wire.pop('_context', None)
    idle = '_publish_fps' in wire
    if idle:
        spec = wire['frames'], wire.pop('_publish_frames'), wire.pop('_publish_fps')
        if kind != 'latent' or wire['audio'] != 'none' or spec not in (IDLE_WINDOW, CONTINUOUS_WINDOW, FIRST_WINDOW) or (not path and spec != IDLE_WINDOW):
            raise ValueError('invalid silent idle window')
    if not path:
        return
    data = wire.pop('_candidate', None)
    if data is None:
        data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != wire.pop('_digest'):
        raise ValueError('parent changed')
    if kind == 'latent':
        if not idle and (wire['frames'], wire.pop('_publish_frames')) not in WINDOWS.values():
            raise ValueError('invalid live publication window')
        raw = canvas(data, wire['size'], wire['frames'], speech=wire['audio'] == 'generate',
                     anchor=anchor, early=refresh.early_slots(state, wire['size']))
        raw = refresh.condition_grid(raw, data, wire['size'], state)
        wire['canvas'] = raw if binary else 'data:application/x-safetensors;base64,' + base64.b64encode(raw).decode()
    else:
        wire['refs'] = ['data:video/mp4;base64,' + base64.b64encode(data).decode()]


def save(anchor, kind, src, result, size, marker=None, world_scope=None, destination=None):
    path = destination or context_path(anchor, kind)
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind == 'latent':
        data = result.pop('tail_bytes')
        read_tail(data, size)
        storage.atomic_bytes(path, data)
    else:
        video_tail(src, path)
    sha = hashlib.sha256(data if kind == 'latent' else path.read_bytes()).hexdigest()
    if kind == 'latent':
        result['tail_sha256'] = sha
    storage.atomic_json(marker or Path(anchor).with_suffix('.handoff'),
                        dict(kind=kind, size=size, sha256=sha,
                               **({'world_scope': world_scope} if world_scope else {})))
