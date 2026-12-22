"""World-owned framing and provenance. No inference from user messages."""
import json
import re
from pathlib import Path


def scope(cid, fields):
    if fields.get('world'):
        from . import refresh
        return refresh.scope(cid, fields)


def trusted(path, expected, size):
    # Pre-policy, missing and mismatched markers must rebootstrap from text.
    if not path or not expected:
        return False
    try:
        marker = json.loads(Path(path).with_suffix('.handoff').read_bytes())
        return (isinstance(marker, dict) and marker.get('world_scope') == expected
                and marker.get('size') == size and marker.get('kind') == 'latent')
    except (OSError, ValueError):
        return False


def wide_mode(mode):
    """Repair legacy rigs mixing a narrow crop with full-figure geometry."""
    axis = re.search(r'\b(side|profile|rear|behind|chase|front|frontal|overhead|lateral)\b', mode, re.I)
    lock = 'Locked ' if _FIXED.search(mode) else ''
    return lock + (axis[0] + ' ' if axis else '') + 'full-body view'


def framing(fields, *, camera="", idle=False, moving=False):
    mode = fields['camera_mode'].strip().rstrip('.')
    # Keep rig geometry in state. A travelling subject can leave a stationary
    # frame, so relax the lock only in the rendered instruction.
    if moving and _FIXED.search(mode):
        mode = _FIXED.sub('', wide_mode(mode)).strip()
    if idle:
        if _FIXED.search(mode):
            return 'Camera: Continue the current view from the fixed world camera.'
        if moving:
            return 'Camera: Keep the entire moving lead visible along the established world axis.'
        return 'Camera: Continue the current view along the established world axis, following only actual movement.'
    view = mode.lower()
    fixed = bool(_FIXED.search(mode))
    if fixed:
        mode = re.split(r'[,;.]?\s+(?:tracking|following|panning|zooming)\b', mode, 1, flags=re.I)[0]
    if re.search(r'\b(behind|rear|chase|back view|from the back)\b', view):
        # Older camera modes include an unconditional tracking instruction.
        mode = re.split(r',\s*(?:tracking|following)\b', mode, maxsplit=1, flags=re.I)[0]
        rule = ('Keep the back of the lead visible from head to boots at gameplay distance. '
                'Follow only actual displacement or turns')
        if fixed:
            rule = 'Keep the back of the lead visible from head to boots at gameplay distance'
        elif fields.get('active_action') and re.search(r'\b(spin|spinning|turn|turning|turns)\b', fields['active_action'], re.I):
            rule += '. During a turn the camera arcs with the lead, keeping the back of the head facing the lens and the entire figure in frame'
    elif re.search(r'\b(side|sideways|lateral|profile)\b', view):
        rule = ('Level horizon, ground along the bottom edge. Sky at the top. '
                'Full figures in profile, constant screen scale on a horizontal floor. '
                'The camera stays perpendicular to the action plane')
    else:
        rule = ('Keep the entire moving lead visible along the established axis' if moving else
                'Maintain the specified viewing axis and subject scale')
    if camera and not fixed:
        if not re.search(r'\b(behind|rear|chase|back view|from the back)\b', view):
            rule += '. ' + camera.rstrip(' .')
        rule += '. Keep the lead in frame throughout this camera move'
    return f'Camera: {mode}. {rule}.'


_FIXED = re.compile(r'\b(locked|fixed|stationary|static)\b', re.I)


def movement(fields, camera):
    # Only translate the structured director movement into this rig's coordinates.
    if not camera:
        return ''
    mode = fields['camera_mode'].lower()
    if _FIXED.search(mode):
        return ''
    move = camera.lower()
    if re.search(r'\b(behind|rear|chase)\b', mode):
        return "Adjust only to the lead's actual motion, preserving rear distance."
    if re.search(r'\b(side|profile|lateral)\b', mode):
        axis = next((x for x in ('left','right') if re.search(r'\b'+x+r'\b', move)), 'horizontally')
        return f'Track {axis} with the lead at the same scale on the side axis.'
    if re.search(r'\b(pan|pans|track|tracks|dolly|dollies|slide|slides)\b', move):
        direction = next((x for x in ('left','right') if re.search(r'\b'+x+r'\b', move)), '')
        return f'Track {direction or "only with the lead"} within the established shot, holding the same angle and scale.'
    return 'Follow the action within the established camera path and framing.'


def edit_layout(payload, cid, before, shot, tail):
    """Only a verified in-world side shot may guide the geometry of an appearance cut."""
    after = shot.get('fields', {})
    edits = shot.get('edits') or {}
    if (not tail or not before.get('world') or not after.get('world') or shot.get('reset')
            or not edits or not set(edits) <= {'style', 'outfit'}
            or not re.search(r'\b(side|lateral|profile)\b', after['camera_mode'], re.I)
            or payload.get('_context') or payload.get('first_frame') or payload.get('refs')):
        return
    if any(before.get(k) != after.get(k) for k in ('world','world_rules','camera_mode','scene','identity')):
        return
    if not trusted(tail, scope(cid, before), payload['size']) or not Path(tail).is_file():
        return
    payload['refs'] = [str(tail)]
    from .h3_prompt import LAYOUT
    cue = LAYOUT
    payload['prompt'] = ' || '.join(cue + part for part in payload['prompt'].split(' || '))

