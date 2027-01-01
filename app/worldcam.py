"""World-owned framing and provenance. No inference from user messages."""
from . import camera as lens, game_player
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
    if game_player.occupied(fields):
        return 'Camera: ' + lens.effective_view(fields).rstrip('.') + '.'
    mode = lens.geometry(lens.view(lens.read(fields)))
    return f'Camera: {mode}. Fixed viewpoint and focal length throughout.'


def edit_layout(payload, cid, before, shot, tail):
    """Only a verified in-world side shot may guide the geometry of an appearance cut."""
    after = shot.get('fields', {})
    edits = shot.get('edits') or {}
    if (game_player.occupied(after) or not tail or not before.get('world') or not after.get('world') or shot.get('reset')
            or not edits or not set(edits) <= {'style', 'outfit'}
            or not re.search(r'\b(side|lateral|profile)\b', lens.view(lens.read(after)), re.I)
            or payload.get('_context') or payload.get('first_frame') or payload.get('refs')):
        return
    if any(before.get(k) != after.get(k) for k in ('world','world_rules','camera','scene','identity')):
        return
    if not trusted(tail, scope(cid, before), payload['size']) or not Path(tail).is_file():
        return
    payload['refs'] = [str(tail)]
    from .h3_prompt import LAYOUT
    cue = LAYOUT
    payload['prompt'] = ' || '.join(cue + part for part in payload['prompt'].split(' || '))

