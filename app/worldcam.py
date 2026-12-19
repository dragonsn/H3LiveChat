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


def framing(fields):
    mode = fields['camera_mode'].strip().rstrip('.')
    view = mode.lower()
    if re.search(r'\b(behind|rear|chase|back view|from the back)\b', view):
        rule = ('Rear tracking shot. The back of the lead stays visible from head to boots at gameplay distance. '
                'The camera follows behind through turns. The lead faces the path ahead')
        if fields.get('active_action') and re.search(r'\b(spin|spinning|turn|turning|turns)\b', fields['active_action'], re.I):
            rule += '. During a turn the camera arcs with the lead, keeping the back of the head facing the lens and the entire figure in frame'
    elif re.search(r'\b(side|sideways|lateral|profile)\b', view):
        rule = ('Upright composition, level horizon, heads above feet, ground along the bottom edge. '
                'Vertical portrait frame, sky at the top. All heads point straight up and feet point down. '
                'Full figures in profile, constant screen scale on a horizontal floor. '
                'The camera stays perpendicular to the action plane')
    else:
        rule = ('Continuous location shot. Maintain the specified viewing axis, subject scale and staging. '
                'The lead looks toward the action in the scene')
    return f'Camera: {mode}. {rule}.'


def movement(fields, camera):
    # Only translate the structured director movement into this rig's coordinates.
    if not camera:
        return ''
    mode = fields['camera_mode'].lower()
    if re.search(r'\b(locked|fixed|stationary|static)\b', mode):
        return 'Hold the specified fixed view throughout.'
    move = camera.lower()
    if re.search(r'\b(behind|rear|chase)\b', mode):
        return 'Follow the path from directly behind the lead, matching speed and turns at constant distance.'
    if re.search(r'\b(side|profile|lateral)\b', mode):
        axis = next((x for x in ('left','right') if re.search(r'\b'+x+r'\b', move)), 'horizontally')
        return f'Track {axis} with the lead at the same scale on the side axis.'
    if re.search(r'\b(pan|pans|track|tracks|dolly|dollies|slide|slides)\b', move):
        direction = next((x for x in ('left','right') if re.search(r'\b'+x+r'\b', move)), '')
        return f'Track {direction or "along the path"} within the established shot, holding the same angle and scale.'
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
    changes = ' '.join(f"{k}: {edits[k]}." for k in ('style','outfit') if edits.get(k))
    cue = ('Match the camera angle, ground line and upright positions of the figures in <Picture 1>. '
           f'Redraw the scene with the following changes. {changes} ')
    payload['prompt'] = ' || '.join(cue + part for part in payload['prompt'].split(' || '))

