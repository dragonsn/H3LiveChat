"""One camera per snapshot. Movement and timed cuts live only on the head."""

import re

CHAT = ('Stationary eye-level video call camera, straight on. Centered head and shoulders, '
        'face clearly visible, looking into the lens.')
LEGACY = ('framing', 'user_framing', 'camera_mode', 'world_camera_default')
TRANSIENT = ('path', 'opening', 'cuts')


def native(mode):
    # A fixed legacy rig can contain a contradictory tracking clause.
    if re.search(r'\b(?:fixed|locked|stationary|static)\b', mode, re.I):
        mode = re.split(r'[,;.]?\s+(?:tracking|following|panning|zooming)\b', mode, 1, flags=re.I)[0]
    return re.sub(r',\s*tracking turns and movement\b', ', following only actual movement', mode, flags=re.I)


def read(fields):
    if 'camera' in fields:
        return fields['camera']
    default = CHAT
    if fields.get('world'):
        default = fields.get('world_camera_default') or fields.get('camera_mode')
    result = dict(default=native(default or CHAT))
    view = fields.get('framing')
    if view and (fields.get('user_framing') or not fields.get('world')):
        parts = re.split(r'(?<=[.!?])\s+', view)
        geometry = ' '.join(p for p in parts if not re.match(
            r'^(?:(?:locked|fixed|static) camera|maintain (?:this|current) framing)[.!]?$', p, re.I))
        return direct(result, geometry or result['default'])
    return result


def view(cam):
    return cam.get('target') or cam.get('default')


def direct(cam, target, path=''):
    result = dict(default=cam['default'])
    if target:
        if not path:
            result['locked'] = True
        if target != cam['default']:
            result['target'] = target
        if path:
            result['path'] = path
    return result


def settled(fields):
    """Copy on write so publication and splits cannot change a pending head."""
    current = read(fields)
    cam = {k: v for k, v in current.items() if k not in TRANSIENT}
    if current.get('path'):
        cam['locked'] = True
    return dict({k: v for k, v in fields.items() if k not in LEGACY}, camera=cam)


def directed(shot):
    cam = shot.get('fields', {}).get('camera', {})
    return bool(cam.get('path') or cam.get('cuts') or 'framing' in shot.get('explicit_fields', ())
                or shot.get('camera'))


def moving(fields):
    cam = read(fields)
    return bool(cam.get('path') or cam.get('cuts'))


def needs_cut(before, shot):
    """A new static composition cannot start with a different frozen view."""
    fields = shot['fields']
    if not directed(shot) or moving(fields):
        return False
    previous, current = read(before), read(fields)
    return view(previous) != view(current)


def valid(cam):
    return (isinstance(cam, dict) and cam.keys() <= {'default', 'target', 'locked'}
            and ('locked' not in cam or cam['locked'] is True)
            and ('target' not in cam or cam.get('locked'))
            and all(isinstance(v, str) and v.strip() and v.isascii() and v.isprintable()
                    and not set(v) & set('<>|') for v in (cam.get('default'), view(cam))))
