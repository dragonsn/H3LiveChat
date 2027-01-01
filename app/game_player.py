"""Game Master deltas for the playable subject. No inference from user text."""

import re

from . import visual_language
from .identity import name_parts


ON_FOOT = dict(occupancy='on_foot', vehicle='', vehicle_camera='on_foot', player_visibility='visible')
FIELDS = tuple(ON_FOOT)
VIEWS = {
    'chase': 'Rear chase camera trailing directly behind the vehicle, keeping it centered with the route ahead visible',
    'cockpit': 'First-person cockpit view looking forward over the instrument panel and controls, route ahead in view',
    'side': 'Side tracking view alongside the vehicle, matching its motion',
    'cinematic': 'Cinematic tracking shot of the vehicle in its surroundings',
    'interior': 'Interior view facing the driving position and controls inside the cabin',
}
SCHEMA = {
    'occupancy': dict(enum=['on_foot', 'in_vehicle'], description=(
        'Game only. Use in_vehicle whenever the lead operates or occupies the controlled vehicle, including '
        'implied motion or collision without boarding. Stay on_foot for walking, running or background traffic.')),
    'vehicle': dict(type='string', maxLength=80, pattern=r'^[ -~]*$',
                    description='Supply a short ASCII English noun phrase for every controlled vehicle. Empty on foot.'),
    'vehicle_camera': dict(enum=['on_foot', *VIEWS], description=(
        'Default to chase from the first occupied beat. Preserve requested views. Never on_foot during operation.')),
    'player_visibility': dict(enum=['visible', 'hidden'], description=(
        'Default to hidden in a vehicle. Visible only on foot or for an explicit seated interior view.')),
}


def occupied(fields):
    return fields.get('world_kind') == 'game' and fields.get('occupancy') == 'in_vehicle'


def hidden(fields):
    return occupied(fields) and fields.get('player_visibility', 'hidden') == 'hidden'


def rear_appearance(visual):
    """Project visible silhouette traits without changing the saved role card."""
    parts = re.split(r'[,;.]\s*(?:and\s+)?|\s+(?:with|and)\s+', visual, flags=re.I)
    return ', '.join(p.strip() for p in parts if p.strip() and not re.search(
        r'\b(?:face|facial|eyes?|eyebrows?|brows?|eyelids?|lashes|cheeks?|cheekbones?|'
        r'nose|mouth|lips?|chin|jaw(?:line)?|beard|moustache|mustache|gaze|smile)\b', p, re.I))


def directed_facing(fields, action):
    """Respect a directed sightline in normalized shot prose, including held actions."""
    for cue in (action, fields.get('active_action', ''), fields.get('pose', '')):
        if re.search(r'\b(?:eye contact|(?:look\w*|gaz\w*|fac(?:e[sd]?|ing)|turn\w*|glanc\w*)\b'
                     r'[^.,;]{0,36}?\b(?:(?:at|into|towards?|to face) (?:the )?(?:camera|lens|viewer)'
                     r'|over (?:his|her|their) shoulder)|fac(?:e[sd]?|ing) (?:the )?(?:camera|lens|viewer))\b', cue, re.I):
            return True
    return False


def clear(fields):
    for key in FIELDS:
        fields.pop(key, None)


def clean(delta):
    """Normalize optional protocol values before validation, including on replay."""
    for key, spec in SCHEMA.items():
        if key not in delta:
            continue
        raw = delta.pop(key)
        if not isinstance(raw, str):
            continue
        if key == 'vehicle':
            value = visual_language.ascii_description(raw).strip(' .')
            if value and len(value) <= 80:
                delta[key] = value
            elif not raw.strip():
                delta[key] = ''
        else:
            value = re.sub(r'[-\s]+', '_', raw.strip().lower())
            if value in spec['enum']:
                delta[key] = value


def resolve(fields, delta):
    """A new vehicle starts in chase. Camera-only changes never board a vehicle."""
    if delta.get('occupancy', fields.get('occupancy')) != 'in_vehicle':
        return ON_FOOT.copy()
    previous = fields.get('vehicle') if occupied(fields) else ''
    vehicle = delta.get('vehicle') or previous or 'vehicle'
    view = delta.get('vehicle_camera')
    if view not in VIEWS:
        view = fields.get('vehicle_camera') if previous == vehicle else 'chase'
    if view not in VIEWS:
        view = 'chase'
    if delta.get('player_visibility') == 'visible':
        view = 'interior'
    elif delta.get('player_visibility') == 'hidden' and view == 'interior':
        view = 'cockpit'
    return dict(occupancy='in_vehicle', vehicle=vehicle, vehicle_camera=view,
                player_visibility='visible' if view == 'interior' else 'hidden')


def normalize(fields):
    if fields.get('world_kind') != 'game':
        clear(fields)
    else:
        delta = {key: fields[key] for key in FIELDS if key in fields}
        clean(delta)
        fields.update(resolve({}, delta))


def valid(fields):
    if not fields.keys() & ON_FOOT.keys():
        return True  # Older snapshots have no game state.
    normalized = fields.copy()
    normalize(normalized)
    return normalized == fields


def retire_motion(fields):
    for key in ('active_action', 'active_action_silent', 'pose'):
        fields.pop(key, None)
    if 'user_fields' in fields:
        fields['user_fields'] = [k for k in fields['user_fields'] if k not in ('active_action', 'pose')]
        if not fields['user_fields']:
            fields.pop('user_fields')


# The planner writes English motion even when the user speaks another language.
# Anchor at the actor or an imperative so NPC traffic cannot board the player.
_OPERATION = re.compile(
    r'^(?:(?:(?:the )?(?:playable )?(?:player(?: character)?|lead|protagonist|character|person)|he|she|they|I|you|'
    r'<?(?:man|woman|character|subject) 1>?|[MF]1)\s+)?'
    r'(?:(?:is|are|keeps?|continues? to)\s+)?(?:[a-z]+ly\s+)?'
    r'(?P<verb>driv(?:es?|ing)|drove|pilot(?:s|ed|ing)?|fl(?:y|ies|ying|ew)|sail(?:s|ed|ing)?|'
    r'(?:rid(?:es?|ing)|rode)(?: in| on)?|steer(?:s|ed|ing)?|operat(?:es?|ed|ing))\s+'
    r'(?:(?:a|an|the|his|her|their|my|your|our|this|that)\s+)?', re.I | re.ASCII)
_OBJECT_END = re.compile(
    r'\b(?:straight|ahead|forwards?|backwards?|fast|away|left|right|up|down|past|along|across|'
    r'around|through|over|under|towards?|from|at|on|off|in|into|out|onto|to|with|while|as|and|then|'
    r'[a-z]+ly)\b|[^a-z0-9 -]', re.I | re.ASCII)


def vehicle_motion(fields, shot):
    """Keep the route and consequences when replacing a lead with the controlled vehicle."""
    if shot.get('action_mode') not in ('once', 'ongoing'):
        return '', {}
    name, _ = name_parts(fields.get('identity', ''))
    vehicle = ''
    motion = {}
    for key in ('action', 'action_name'):
        text = shot.get(key, '').strip()
        if name and text.casefold().startswith(name.casefold() + ' '):
            text = text[len(name):].lstrip()
        match = _OPERATION.match(text)
        if not match:
            continue
        tail = text[match.end():]
        noun = _OBJECT_END.split(tail, maxsplit=1)[0].strip()
        if not noun or not noun[0].isalpha():
            continue
        if not vehicle and noun.lower() not in ('it', 'one') and len(noun) <= SCHEMA['vehicle']['maxLength']:
            vehicle = noun
        verb = match['verb'].lower()
        movement = 'flies' if verb.startswith('fl') else 'sails' if verb.startswith('sail') else 'moves'
        motion[key] = movement + tail[len(noun):]
    return vehicle, motion


def apply(fields, shot):
    """Apply the subject delta and return the shot staged for that subject."""
    if fields.get('world_kind') != 'game':
        return shot
    delta = {key: shot[key] for key in FIELDS if key in shot}
    clean(delta)
    previous = {} if shot.get('reset') else fields
    vehicle, motion = vehicle_motion(previous, shot)
    if motion:
        # Discard copied on-foot defaults. A requested interior still selects
        # a visible occupant, as does a visibility-only change.
        if delta.get('occupancy') == 'on_foot' or delta.get('vehicle_camera') == 'on_foot':
            if delta.get('player_visibility') == 'visible':
                delta.pop('player_visibility')
            if delta.get('vehicle_camera') == 'on_foot':
                delta.pop('vehicle_camera')
        delta['occupancy'] = 'in_vehicle'
        if vehicle and not delta.get('vehicle') and not occupied(previous):
            delta['vehicle'] = vehicle
    state = resolve(previous, delta)
    changed = state['vehicle'] != fields.get('vehicle', '')
    if changed:
        retire_motion(fields)
        fields.pop('pose_view', None)
    if changed or state['vehicle_camera'] != fields.get('vehicle_camera', 'on_foot') or (
            occupied(fields) and 'vehicle_camera' in delta and fields['camera'].get('locked')):
        # Keep the native on-foot rig for disembarking. This shot's explicit
        # endpoint and optics are applied after the subject change.
        cam = fields['camera']
        fields['camera'] = dict(default=cam.get('reset_view', cam['default']))
        if not changed and 'focus' in cam:
            fields['camera']['focus'] = cam['focus']
    fields.update(state)
    if motion:
        return dict(shot, **{key: f"The {state['vehicle']} {value}" for key, value in motion.items()})
    return shot


def view(fields):
    return VIEWS.get(fields.get('vehicle_camera'), VIEWS['chase'])


def subject(fields):
    return {'cockpit': 'the cockpit controls', 'interior': 'the seated driver'}.get(
        fields.get('vehicle_camera'), 'the vehicle')


def geometry(text, fields):
    """Bind inherited human camera templates to the current playable subject."""
    target = subject(fields)
    text = re.sub(r'\b(?:the )?(?:visible |foreground )?(?:lead|player|subjects?)\b', target, text, flags=re.I)
    text = re.sub(r'\bfull[- ]body (shot|view)\b', r'\1 of ' + target, text, flags=re.I)
    text = re.sub(r'\b(?:full[- ]body|(?:from )?head to (?:toe|feet))\b', 'in full', text, flags=re.I)
    if hidden(fields):
        text = re.sub(r'\b(?:chest|waist)[ -]up\b', 'close', text, flags=re.I)
        text = re.sub(r'\b(?:the )?face fills the frame(?: from forehead to chin)?\b',
                      target + ' fills the frame', text, flags=re.I)
    return text
