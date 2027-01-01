"""One camera per snapshot. Only directed windows carry motion. Publication always settles."""

import re

from . import camera_focus, game_player

CHAT = ('Stationary eye-level video call camera, straight on. Centered head and shoulders, '
        'face clearly visible, looking into the lens.')
LEGACY = ('framing', 'user_framing', 'camera_mode', 'world_camera_default')
TRANSIENT = ('path', 'progress', 'opening', 'cuts')
RETIRED_MOTION_FIELD = 'active_full_body'


def migrate_snapshot(fields):
    """Drop the obsolete motion hint before validation, without editing the source."""
    if not isinstance(fields, dict):
        return fields
    current = fields.copy()
    current.pop(RETIRED_MOTION_FIELD, None)
    owners = current.get('user_fields')
    if isinstance(owners, list) and RETIRED_MOTION_FIELD in owners:
        current['user_fields'] = [key for key in owners if key != RETIRED_MOTION_FIELD]
        if not current['user_fields']:
            del current['user_fields']
    home = current.get('world_return')
    if isinstance(home, dict) and RETIRED_MOTION_FIELD in home:
        current['world_return'] = {k: v for k, v in home.items() if k != RETIRED_MOTION_FIELD}
    return current


def native(mode):
    # Stored defaults retain reset geometry. Project legacy motion out at render time.
    if re.search(r'\b(?:fixed|locked|stationary|static)\b', mode, re.I):
        mode = re.split(r'[,;.]?\s+(?:tracking|following|panning|zooming)\b', mode, 1, flags=re.I)[0]
    return mode


def geometry(mode):
    # Old tracking rigs can occur in both native defaults and explicit endpoints.
    mode = re.split(r'[,;.]?\s+(?:tracking|following|panning|zooming|tracks|follows)\b',
                    mode, 1, flags=re.I)[0]
    return re.sub(r'\b(?:follow|chase|tracking|handheld)\s+(?=view|shot|camera|close-up)',
                  '', mode, flags=re.I).strip().rstrip('.')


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


def effective_view(fields):
    cam = read(fields)
    if game_player.occupied(fields) and not (cam.get('locked') or cam.get('target')):
        return game_player.view(fields)
    return view(cam)


def rear_player_view(fields):
    """Resolve the native on-foot rig only. Never reinterpret a directed shot."""
    if fields.get('world_kind') != 'game' or fields.get('occupancy') != 'on_foot':
        return ''
    cam = read(fields)
    if any(cam.get(k) for k in ('target', 'locked', 'path', 'cuts', 'focus')) or fields.get('cast_focus'):
        return ''
    mode = view(cam)
    # Reference-mode entry can retain the call default alongside the world rig.
    if not mode or mode == CHAT:
        mode = cam.get('reset_view') or 'Third-person view behind the player at full-body scale.'
    if re.search(r'\b(?:behind|rear[- ](?:view|chase|third)|back view|over[- ]the[- ]shoulder)\b', mode, re.I):
        return geometry(mode)
    return ''


def frame(fields, target, path=''):
    """Apply an operator or planner edit to the active subject on the same lens."""
    cam = read(fields)
    if game_player.occupied(fields):
        if not target:
            # An unlocked Ref2VA rig can already have consumed its reset_view.
            return dict(default=cam.get('reset_view', cam['default']))
        target = game_player.geometry(target, fields)
        path = game_player.geometry(path, fields)
    return direct(cam, target, path)


def direct(cam, target, path=''):
    result = _direct(cam, target, path)
    if target and 'focus' in cam:
        result['focus'] = cam['focus']
    # A new route replaces a pending view but cannot consume a queued optical change.
    if target and 'focus' in cam.get('panel', {}):
        result['panel'] = dict(cam['panel'], preset=None, queued=False)
    return result


def _direct(cam, target, path):
    from . import engine
    if engine.REF2VA:
        if not target:
            return dict(default=cam.get('reset_view', CHAT))
        # Only the head needs the starting view and a separate destination.
        result = dict(default=cam['default'], target=target, path=path) if path else dict(default=target, locked=True)
        reset = cam.get('reset_view', cam['default'] if not cam.get('locked') else CHAT)
        if reset != CHAT:
            result['reset_view'] = reset
        return result
    result = dict(default=cam['default'])
    if target:
        # The lock describes the endpoint, even while approaching it.
        result['locked'] = True
        if target != cam['default']:
            result['target'] = target
        if path:
            result['path'] = path
    return result


def settled(fields):
    """Copy on write so publication and splits cannot change a pending head."""
    fields = migrate_snapshot(fields)
    current = read(fields)
    cam = {k: v for k, v in current.items() if k not in TRANSIENT}
    if cam.get('focus') == camera_focus.AUTO:
        cam.pop('focus')
    if 'rack_from' in cam.get('focus', {}):
        cam['focus'] = {k: v for k, v in cam['focus'].items() if k != 'rack_from'}
    if current.get('path') or current.get('cuts'):
        cam['locked'] = True
    from . import engine
    result = dict({k: v for k, v in fields.items() if k not in LEGACY}, camera=cam)
    if engine.REF2VA and (cam.get('locked') or current.get('cuts')):
        # Migrate old locked targets in memory, including resumed calls.
        if fields.get('world') and 'target' in cam:
            cam.setdefault('reset_view', cam['default'])
        cam.update(default=cam.pop('target', cam['default']), locked=True)
        result['user_fields'] = sorted(set(fields.get('user_fields', ())) | {'camera'})
    return result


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
    cam = read(fields)
    # Do not condition an occupied view on the old on-foot figure (or vice versa).
    if (game_player.occupied(before) != game_player.occupied(fields)
            or game_player.hidden(before) != game_player.hidden(fields)):
        return True
    if shot.get('camera_cut') or cam.get('cuts') or shot.get('cuts'):
        return True
    if cam.get('path'):
        return bool(re.search(r'\b(?:hard cut|jump cut|cut to|smash cut)\b', cam['path'], re.I))
    if shot.get('camera_reset'):
        return False  # Reframe from the same published image, even when dropping a lock.
    if 'framing' in shot.get('explicit_fields', ()) and not cam.get('locked'):
        return True
    if not directed(shot) and 'camera' not in fields:
        return False
    return effective_view(before) != effective_view(fields)


def valid(cam):
    from . import engine
    allowed = {'default', 'target', 'locked'}
    if isinstance(cam, dict) and 'focus' in cam:
        if not camera_focus.valid(cam['focus']) or 'rack_from' in cam['focus']:
            return False
        allowed.add('focus')
    if isinstance(cam, dict) and 'panel' in cam:
        from . import camera_panel
        if not camera_panel.valid(cam['panel']):
            return False
        allowed.add('panel')
    if engine.REF2VA:
        allowed.add('reset_view')
    return (isinstance(cam, dict) and cam.keys() <= allowed
            and ('locked' not in cam or cam['locked'] is True)
            and ('target' not in cam or cam.get('locked'))
            and all(isinstance(v, str) and v.strip() and v.isprintable()
                    and not set(v) & set('<>|') for v in (cam.get('default'), view(cam), cam.get('reset_view', CHAT))))
