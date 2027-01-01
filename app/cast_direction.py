"""Project a cast into a single camera composition and a single H3 shot."""
import re

from . import cast, engine, game_player, identity


FRAME = dict(enum=['keep', 'all', 'lead', *cast.SLOTS])
OUTFITS = dict(type='array', maxItems=len(cast.SLOTS), items=dict(type='object', additionalProperties=False,
               properties=dict(slot=dict(enum=list(cast.SLOTS)), value=dict(type='string', maxLength=220)),
               required=['slot', 'value']))

GUIDE = """
active_cast is the entire assigned cast. Each slot identifies exactly one individual. Addresses
'you' and the primary slot in lead_slot refer to the SAME performer. Use role.target=keep for all
blocking, reactions and camera directions to assigned actors. Never duplicate
a performer or swap their traits. No unnamed partner in addition to these actors. The local
reference and voice binding is automatic. An available catalogue entry is never an extra actor.
Write the exact short slot codes in action, pose and spoken_by, e.g. M2 steps beside F1;
F1 turns her eyes toward M2. Write lead for lead speech. Use scene and surroundings for the
physical set only. Save the visible actors' final positions in pose and their movements in action.
Mark new placement, wardrobe, lighting and framing in explicit_fields. Preserve screen left
and screen right as seen by the viewer. Name the assigned actor on each side explicitly.
For each shot set actor_frame to all for group shots or a single slot for a solo or a targeted
close-up. Use keep to preserve an unchanged composition. A look or touch does not isolate
its target. Keep off-camera actors out of visual prose. offstage_slots are available but absent from the image.
Keep them off camera until the operator stages their entrance, interaction or shot. A command to approach or push in on a
specific person frames only that person at the endpoint. A push-in and its named close-up are
one shot. Write the move in camera and the endpoint in framing. Copy the view cue in camera_source.
A cut starts in the requested view on frame one. Write the complete angle and scale together
in framing. A profile or gaze is a pose, never an implied turn. In a profile close-up with a
nod, the actor is already in profile. Only the nod moves. Preserve explicit turns as actions.
For a physical gesture put the movement in action and only its final position in pose.
Keep each actor's pose to one short clause. Use outfit and accessories only for the lead.
One costume per field, garments only, without an actor name or slot in the description.
Supply actor_outfits as a list of {slot,value} for directed clothing changes to supporting
actors only, otherwise []. Even in a solo of supporting actor M2, "M2 wears a blue coat"
goes in actor_outfits with slot M2. Leave the lead's outfit unchanged. Plain ASCII descriptions.
"""


def group_changes(changes):
    """A group has a shared blocking field but still only one outfit per person."""
    item = changes['items']
    props = item['properties']
    rest = [field for field in props['field']['enum'] if field != 'pose']
    return dict(changes, items=dict(anyOf=[
        dict(item, properties=dict(props, field=dict(enum=rest))),
        dict(item, properties=dict(field=dict(enum=['pose']), value=dict(
            props['value'], maxLength=440, description='Final positions of the actors in frame.'))),
    ]))


def roster(record):
    actor = cast.lead(record)
    return {key: dict(label=cast.SLOTS.get(key, 'lead'), name=a['prompt_name'],
                      identity=a['prompt_identity'], visual=appearance(a, record['fields'] if a is actor else None),
                      persona=a.get('persona', '')[:180],
                      outfit=outfit(key, a, record['fields'], actor), you=a is actor)
            for key, a in cast.members(actor, record['fields']).items()}


def outfit(slot, actor, fields, lead):
    if actor is lead:
        return fields.get('outfit', '')
    return fields['actors'][slot].get('outfit', actor.get('initial_fields', {}).get('outfit', ''))


def configure(context, schema, record, actor):
    if hidden := [k for k, v in record['fields'].get('actors', {}).items() if v.get('offstage')]:
        context['offstage_slots'] = hidden
    context.update(lead_slot=cast.lead_slot(actor), active_cast=context_for_plan(record, actor),
                   role_labels=cast.SLOTS, you='\u4f60')
    if 'actors' not in record['fields']:
        return ''
    # The active identities and looks have their own node. Do not echo old
    # partners, the library or storage details as people in the scene.
    context['current'].pop('actors', None)
    selected = {a['id'] for a in cast.members(actor, record['fields']).values()}
    selected.add(context.get('requested_role'))
    context['cast'] = {k: v for k, v in context['cast'].items() if k in selected}
    if 'director_control' in context and context.get('take_windows') == 1:
        context['director_control'] += ' Exactly one shots item. Combine the action with its requested view.'
    spec = schema['properties']['shots']['items']
    spec['properties']['changes'] = group_changes(spec['properties']['changes'])
    spec['properties'].update(actor_frame=FRAME, actor_outfits=OUTFITS)
    spec['required'] = [k for k in spec['required'] if k != 'partner'] + ['actor_frame', 'actor_outfits']
    spec['properties'].pop('partner', None)
    return GUIDE


def context_for_plan(record, actor):
    return roster(record) if 'actors' in record['fields'] else {
        k: dict(label=cast.SLOTS.get(k, 'lead'), name=a['prompt_name'], you=True)
        for k, a in cast.members(actor, record['fields']).items()}


def slots_in(text):
    return {cast.slot_id(match[0]) for match in re.finditer(
        r'[\u7537\u5973][\u4e00\u4e8c12]|(?<![a-z0-9_])[mf][12](?![a-z0-9_]|\.\d)', text, re.I)}


def addressed(source, lead):
    """Resolve a single directed portrait, never a gaze or a two-person action."""
    focus = slots_in(source)
    if lead and re.search(r'\u4f60|\byou\b', source, re.I):
        focus.add(lead)
    return next(iter(focus)) if len(focus) == 1 else ''


_PORTRAIT = re.compile(
    r'\u63a8\u8fd1|\u7279\u5199|\u5355\u4eba|\u72ec\u7167|\b(?:push in on|solo|close[- ]?up)\b', re.I)
_GROUP = re.compile(r'\u53cc\u4eba|\u5408\u5f71|\u4e24\u4eba|\u540c\u6846|\b(?:two[- ]shot|both actors|duo)\b', re.I)
_PUSH = re.compile(r'\u63a8\u8fd1|\b(?:push(?:es)?|zoom(?:s)?) in\b', re.I)
_CLOSE = re.compile(r'\u7279\u5199|\bclose[- ]?up\b', re.I)


def join_push_in(shots, lead, source):
    """Fit one motion and its endpoint into a single five-second window."""
    if len(shots) != 2:
        return
    start, end = shots
    first, last = (item.get('camera_source', '').strip() for item in shots)
    key = addressed(first, lead)
    if not (first in source and last in source and source.index(first) < source.index(last)
            and _PUSH.search(first) and _CLOSE.search(last) and key and addressed(last, lead) == key):
        return
    if any(s.get('actor_frame', 'keep') not in ('keep', key) or s.get('cuts') or s.get('reset')
           or s.get('reply') or s.get('spoken_by') or s.get('music') for s in shots):
        return
    if (not start.get('camera') or end.get('camera') or start.get('action_mode') != 'keep'
            or any(start.get(k) for k in ('action', 'changes', 'actor_outfits', 'attributes', 'sound'))
            or (start.get('summary') or {}).get('remove')):
        return
    end.update(camera=start['camera'], actor_frame=key)
    shots[:] = [end]


_DRESSED = re.compile(r'([MF][12])(?:\s+(?:wears|is wearing)\s+|\s*:\s*)(.+)', re.I)


def separate_outfits(item, lead):
    """Recover explicit, fully labelled costume sentences before per-person length checks."""
    if not isinstance(item, dict) or not isinstance(item.get('changes'), list):
        return
    other = item.get('actor_outfits', [])
    if not isinstance(other, list) or len(other) > len(cast.SLOTS):
        return
    for change in item['changes']:
        if (not isinstance(change, dict) or change.get('field') != 'outfit'
                or not isinstance(change.get('value'), str)):
            continue
        clauses = re.split(r'[.;]\s+(?=[MF][12]\b)', change['value'].strip(), flags=re.I)
        matches = [_DRESSED.fullmatch(clause) for clause in clauses]
        if not 1 <= len(matches) <= len(cast.SLOTS) or not all(matches):
            continue
        if any(slots_in(m[2]) for m in matches):
            continue
        values = {m[1].upper(): m[2].strip() for m in matches}
        if lead not in values or len(values) != len(matches) or not all(values.values()):
            continue
        change['value'] = values.pop(lead)
        for key, value in values.items():
            extra = dict(slot=key, value=value)
            if not any(isinstance(e, dict) and e.get('slot') == key
                       and isinstance(e.get('value'), str) and same_outfit(e['value'], value) for e in other):
                other.append(extra)
        if other:
            item['actor_outfits'] = other


def same_outfit(a, b):
    def garments(value):
        return re.sub(r'^an? ', '', value.strip(' .').casefold())
    return garments(a) == garments(b)


_WEARS = re.compile(
    r'(?P<slot>[\u7537\u5973][\u4e00\u4e8c12]|(?<!\w)[MF][12])(?:\u53f7)?\s*'
    r'(?:\u8eab\u7a7f|\u7a7f|\u6362\u4e0a|\u62ab\u4e0a|(?:wears?|is wearing|puts on|changes into)\b)', re.I)


def solo_costume(item, lead, source):
    """Recover an explicitly named supporting costume filed under the lead."""
    slot = item.get('actor_frame')
    if (not source or slot not in cast.SLOTS or slot == lead
            or any(e['slot'] == lead for e in item.get('actor_outfits', []))):
        return
    edits = [e for e in item['changes'] if e['field'] == 'outfit']
    if len(edits) != 1 or not edits[0]['value'].strip() or slots_in(edits[0]['value']):
        return
    owner = _WEARS.search(source)
    if not owner or cast.slot_id(owner['slot']) != slot or addressed(source, lead) != slot:
        return
    item['changes'].remove(edits[0])
    item.setdefault('actor_outfits', []).append(dict(slot=slot, value=edits[0]['value']))
    if 'explicit_fields' in item:
        item['explicit_fields'] = [k for k in item['explicit_fields'] if k != 'outfit']


def route_outfits(item, lead, *, source=''):
    """Accept a per-slot wardrobe list without giving the lead two outfits."""
    solo_costume(item, lead, source)
    if not item.get('actor_outfits'):
        return
    edits = {lead: e['value'] for e in item['changes'] if e['field'] == 'outfit'}
    supporting = []
    for edit in item['actor_outfits']:
        key, value = edit['slot'], edit['value'].strip()
        if not cast.valid_text(value):
            raise ValueError('Expected a valid costume description')
        if key in edits:
            if not same_outfit(edits[key], value):
                raise ValueError(f'Conflicting outfits for {key}')
            continue
        edits[key] = value
        if key == lead:
            item['changes'].append(dict(field='outfit', value=value))
            if 'explicit_fields' in item and 'outfit' not in item['explicit_fields']:
                item['explicit_fields'].append('outfit')
        else:
            supporting.append(edit)
    item['actor_outfits'] = supporting


_HOLD = re.compile(
    r'(?:\u4fdd\u6301|\u7ef4\u6301)(?:\u539f|\u539f\u6765\u7684|\u5f53\u524d|(?:\u6b63\u9762)?\u56fa\u5b9a)'
    r'(?:\u673a\u4f4d|\u6784\u56fe|\u53d6\u666f|(?:\u53cc\u4eba)?(?:\u5168\u666f|\u4e2d\u666f|\u8fd1\u666f|\u7279\u5199))'
    r'|\b(?:keep|hold|maintain) (?:the )?(?:same|current|original|fixed) '
    r'(?:camera|framing|composition|view|close[- ]?up|(?:wide|medium|close) (?:two[- ])?shot)\b', re.I)
_ANGLE = re.compile(
    r'\b(?:side[- ]view|profile|overhead|rear|behind|above|below|(?:low|high|dutch)[- ]angle|telephoto)\b', re.I)
_HARD_CUT = re.compile(
    r'(?:(?:\u76f4\u63a5|\u7acb\u523b|\u7acb\u5373)?\u786c\u5207|(?:hard|jump|smash)[- ]cut\b)', re.I)
_REPEAT_VIEW = re.compile(
    r'\u76f8\u540c(?:\u7684)?(?:\u6b63\u9762|\u4fa7\u9762)?(?:\u53cc\u4eba|\u5934\u80a9)?'
    r'(?:\u5168\u666f|\u4e2d\u666f|\u8fd1\u666f|\u7279\u5199|\u673a\u4f4d|\u6784\u56fe)'
    r'|\bsame (?:close[- ]?up|(?:wide|medium) (?:two[- ])?shot|framing|view)\b', re.I)


def explicit_cut(item, source):
    """An operator may ask for another take at exactly the same framing."""
    cue = item.get('camera_source', '').strip()
    # Only accept a verbatim camera cue at the beginning of a directive. A
    # fragment inside "do not hard cut" is not an instruction to cut.
    return bool(_HARD_CUT.match(cue) and re.search(
        r'(?:^|[\n.!?,;\u3002\uff01\uff1f\uff0c\uff1b])\s*' + re.escape(cue), source))


_CUT_ANGLES = (
    (r'\bfront[- ]view\b|\u6b63\u9762', 'Front view'),
    (r'\bside[- ]view\b|\u4fa7\u9762', 'Side view'),
    (r'\bview from above\b|\u4fef\u62cd', 'View from above'),
    (r'\bview from below\b|\u4ef0\u62cd', 'View from below'),
)
_CUT_SCALES = (
    (r'\bwide(?:[- ]long)? (?:two[- ])?shot\b|\u5168\u666f|\u8fdc\u666f|\u957f\u8ddd\u79bb', 'wide'),
    (r'\bmedium (?:two[- ])?shot\b|\u4e2d\u666f|\u4e2d\u8ddd\u79bb', 'medium'),
    (r'\bclose[- ]?up\b|\u7279\u5199|\u8fd1\u666f', 'close'),
)
_WAIST_UP = re.compile(r'\bwaist[- ]up\b|\u8170\u90e8\u4ee5\u4e0a|\u534a\u8eab', re.I)
_HEAD_TO_TOE = re.compile(r'\bfull[- ]body\b|\u5168\u8eab', re.I)
_CUT_WORDS = re.compile(
    r'(?:[\s,.\u3002\uff0c]|\b(?:to|of|on|a|the|both actors|solo|you|[MF][12])\b|'
    r'\u5230|\u4f60|[\u7537\u5973][\u4e00\u4e8c12]\u53f7?|\u5355\u4eba|\u53cc\u4eba)+', re.I)


def fill_cut_view(item, source, defaults):
    """Recover a missing endpoint from a single, verbatim angle and scale."""
    from . import director
    cue = item.get('camera_source', '').strip()
    if (item.get('reset') or item.get('cuts') or item.get('camera') not in ('', director.STATIC_CAMERA)
            or not explicit_cut(item, source) or _REPEAT_VIEW.search(cue)):
        return False
    edit = next((e for e in item['changes'] if e['field'] == 'framing'), None)
    if edit and edit['value'] not in defaults.values():
        return False
    angles = [(k, v) for k, v in _CUT_ANGLES if re.search(k, cue, re.I)]
    scales = [(k, v) for k, v in _CUT_SCALES if re.search(k, cue, re.I)]
    if len(angles) != 1 or len(scales) != 1:
        return False
    angle_pattern, angle = angles[0]
    scale_pattern, scale = scales[0]
    # A truncated cue like "front view close-up" followed by "of a hand"
    # must never become the default face portrait. Limit recovery to a plain
    # view directive. The provider keeps control of inserts and moving shots.
    if not re.search(re.escape(cue) + r'(?=\s*(?:$|[,.;!\n\u3002\uff0c\uff1b\uff01]))', source):
        return False
    rest = _HARD_CUT.sub(' ', cue, count=1)
    for key in (angle_pattern, scale_pattern):
        rest = re.sub(key, ' ', rest, flags=re.I)
    if scale == 'medium':
        rest = _WAIST_UP.sub(' ', rest)
    elif scale == 'wide':
        rest = _HEAD_TO_TOE.sub(' ', rest)
    if not _CUT_WORDS.fullmatch(rest):
        return False
    crop = defaults[scale]
    if scale == 'medium' and _WAIST_UP.search(cue):
        crop = 'Waist-up medium shot.'
    if edit is None:
        edit = dict(field='framing')
        item['changes'].append(edit)
    edit['value'] = angle + ', ' + crop[:1].lower() + crop[1:]
    item['camera'] = director.STATIC_CAMERA
    return True


_FRONT = re.compile(r'\b(?:front(?:al)?(?:[- ]view)?|straight[- ]on)\b|\u6b63[\u9762\u8138]', re.I)


def repeated_portrait(cue, cam, focus, lead):
    """A push and its named endpoint can be cited in consecutive windows."""
    if not (focus and _PUSH.search(cam.get('path', '')) and _CLOSE.search(cue)
            and addressed(cue, lead) == focus and not _GROUP.search(cue)):
        return False
    old = cam.get('target', '')
    if not _CLOSE.search(old) or (_FRONT.search(cue) and not _FRONT.search(old)):
        return False
    other = _FRONT.sub(' ', _CLOSE.sub(' ', cue))
    return bool(_CUT_WORDS.fullmatch(re.sub(r'\u53ea\u62cd|\bonly\b', ' ', other, flags=re.I)))


def hold_view(item, before, source, *, generic=(), lead=''):
    """Rephrasing a locked crop or repeating a push endpoint can preserve the last frame."""
    from . import director
    cam = director.lens.read(before)
    cue = item.get('camera_source', '').strip()
    frame = item.get('actor_frame')
    if frame == 'lead':
        frame = lead
    retake = _REPEAT_VIEW.search(cue) and explicit_cut(item, source)
    endpoint = repeated_portrait(cue, cam, before.get('cast_focus'), lead)
    if (not (cam.get('locked') or endpoint) or item.get('cuts') or item.get('reset')
            or item.get('camera') not in ('', director.STATIC_CAMERA)
            or frame not in (None, 'keep', before.get('cast_focus') or 'all')
            or not (endpoint or retake or _HOLD.fullmatch(cue)) or cue not in source):
        return
    target = addressed(source, lead)
    if target and _PORTRAIT.search(source) and target != before.get('cast_focus'):
        return
    old = director.lens.view(cam)
    if '\u6b63\u9762' in cue and not re.search(r'\b(?:front(?:al)?|straight[- ]on)\b', old, re.I):
        return
    if '\u4fa7\u9762' in cue and not _SIDE_VIEW.search(old):
        return
    for edit in item['changes']:
        if edit['field'] != 'framing':
            continue
        new = edit['value']
        # A scale-only fallback inserted by bind_crop carries no new angle.
        # A specific endpoint supplied for a retake always wins.
        if new not in generic and (endpoint or retake or _ANGLE.findall(old.lower()) != _ANGLE.findall(new.lower())):
            continue
        if any(director.matches_crop(old, size) and director.matches_crop(new, size)
               for size in ('wide', 'waist', 'medium', 'close')):
            edit['value'] = old


def apply(shot, item, before, lead, source, *, directed=True):
    fields = shot['fields']
    if 'actors' not in before:
        return
    specs = fields['actors'] = dict(before['actors'])
    # Dialogue can mention a person who is absent. A staged performance
    # or a speaker binding cannot silently put an empty slot on camera.
    for value in (item.get('action'), item.get('camera'), item.get('spoken_by'),
                  shot.get('edits', {}).get('pose'), shot.get('edits', {}).get('surroundings')):
        if value and (missing := slots_in(value) - specs.keys() - {lead}):
            raise ValueError(f"Unassigned actor slot {sorted(missing)[0]} in staging")
    for edit in item.get('actor_outfits', ()):
        key = edit['slot']
        if key not in specs or not cast.valid_text(edit['value']):
            raise ValueError('Expected a valid supporting slot and costume description')
        specs[key] = dict(specs[key], outfit=edit['value'].strip())
    selected = item.get('actor_frame', 'keep')
    direct = addressed(source, lead)
    if _GROUP.search(source):
        selected = 'all'
    elif _PORTRAIT.search(source):
        selected = direct or selected
    elif not direct and slots_in(source) & specs.keys():
        # Explicit interaction, including a return from the preceding solo.
        selected = 'all'
    if selected == 'lead':
        selected = lead
    if selected == 'keep':
        selected = before.get('cast_focus', 'all')
    if selected == 'all':
        fields.pop('cast_focus', None)
    elif selected in specs or selected == lead:
        fields['cast_focus'] = selected
    else:
        raise ValueError('The requested actor slot is empty')
    for key, spec in specs.items():
        if not spec.get('offstage'):
            continue
        name = spec.get('text_name') or spec.get('label') or spec.get('id')
        entered = (key in slots_in(source) or (name and name.casefold() in source.casefold())
                   or _GROUP.search(source) or key in slots_in(item.get('spoken_by', ''))
                   or (key in slots_in(item.get('action', '')) and re.search(
                       r'\b(?:enters?|appears?|joins?|other actor)\b|\u5165\u955c|\u51fa\u573a|\u51fa\u73b0|\u4e0a\u573a',
                       source, re.I)))
        if selected == key or (selected == 'all' and entered):
            specs[key] = {k: v for k, v in spec.items() if k != 'offstage'}
    if (before.get('cast_focus') != fields.get('cast_focus') or before.get('actors') != specs):
        # The director can change actor visibility within a continuous take.
        if not directed:
            shot['camera_cut'] = True
        shot['changed'] = True
        if 'pose' not in shot['edits']:
            fields.pop('pose', None)
        if 'surroundings' not in shot['edits'] and any(
                re.search(r'\b' + k + r'\b', fields.get('surroundings', '')) for k in cast.SLOTS):
            fields.pop('surroundings', None)
    if specs:
        shot['director_scene'] = True


def visible(actor, fields):
    actors = cast.members(actor, fields)
    focus = fields.get('cast_focus')
    return {focus: actors[focus]} if focus else {
        k: a for k, a in actors.items() if not fields.get('actors', {}).get(k, {}).get('offstage')}


def name(slot, actor):
    # User-named photos may have localized labels. Only the slot and the
    # reference binding need to identify them in the English visual track.
    value = actor['prompt_identity'] if actor.get('text_name') else actor['prompt_name']
    return value if value and cast.valid_text(value) and (actor.get('text_name') or value.isascii()) else slot


_LOWER = re.compile(
    r'\b(?:boots?|shoes?|footwear|sneakers?|sandals?|heels?|socks?|trousers|pants|jeans|'
    r'leggings|tights|stockings|shorts|skirt|foot|feet|knees?|ankles?)\b', re.I)
_PARTS = re.compile(r'([,;]\s*|\s+(?:and|with|over|plus)\s+)', re.I)
_FLOOR = re.compile(
    r'\s+(?:(?:curv(?:ing|es)|extend(?:s|ing)|sweep(?:s|ing)) (?:down )?(?:to|onto) (?:the )?'
    r'|(?:and|with) (?:a |the )?matching (?:[\w-]+ ){0,3})floor(?=[,.;]|$)', re.I)
_OBLIQUE = re.compile(
    r'\b(?:slight(?:ly)?|subtle|gentle|three[- ]quarter|tilted|dutch|rolled|inverted)\b', re.I)
_BELOW = re.compile(
    r"\b(?:view from below|worm.s[- ]eye|low[- ]angle|(?:floor|ground)[- ]level upward|"
    r"upward (?:view|shot) from (?:the )?(?:floor|ground))\b", re.I)
_CEILING = re.compile(r'\b(?:ceilings?|roof (?:beams?|truss(?:es)?|lights?)|overhead (?:lights?|truss(?:es)?))\b', re.I)


def upward_view(crop, visual, edits, count):
    """A steep upward shot sees the ceiling, not a previous eye-level backdrop."""
    if not _BELOW.search(crop) or _OBLIQUE.search(crop):
        return ''
    ceiling = next((s.strip(' .') for s in re.split('[,;.]', crop) if _CEILING.search(s)), '')
    if not ceiling and not _CEILING.search(visual.get('scene', '')):
        return ''
    if ceiling and 'scene' not in edits and re.search(r'\bbackdrop\b', visual.get('scene', ''), re.I):
        visual['scene'] = ceiling[0].upper() + ceiling[1:] + '.'
        if 'lighting' in visual and 'lighting' not in edits:
            light = re.sub(r'^[^.,;]+backdrop with ', '', visual['lighting'], flags=re.I)
            visual['lighting'] = light[:1].upper() + light[1:]
    perspective = ('The foreshortened figure towers' if count == 1 else 'Foreshortened figures tower')
    return "A worm's-eye view. The lens looks steeply up from directly below. " + perspective + ' over the camera.'


def upper_outfit(text):
    """Leave offscreen items in the wardrobe, out of the current crop."""
    if not _LOWER.search(text):
        return text
    pieces = _PARTS.split(text)
    kept = ''
    for i in range(0, len(pieces), 2):
        if pieces[i] and not _LOWER.search(pieces[i]):
            kept += (pieces[i-1] if kept else '') + pieces[i]
    return kept.strip(' ,;.')


_TOP_DOWN = re.compile(
    r'\b(?:top[- ]down|straight down|vertically down|directly overhead|vertical overhead)\b', re.I)
_HIGH_VIEW = re.compile(r'\b(?:from above|overhead|high[- ]angle)\b', re.I)
_SIDE_VIEW = re.compile(r'\b(?:side[- ](?:view|profile)|in profile|profile (?:view|close[- ]?up))\b', re.I)


def first_view(crop, portrait, full):
    """State the geometry of a locked shot at its opening, before the acting."""
    if _OBLIQUE.search(crop):
        return ''
    if _TOP_DOWN.search(crop):
        return 'The camera looks vertically down from directly overhead. The ground fills the background.'
    if _HIGH_VIEW.search(crop):
        return 'The elevated camera looks down from the opening frame.'
    if re.search(r'\b(?:view from below|worm.s[- ]eye)\b', crop, re.I):
        return 'From the first frame the lens looks steeply upward from below the subject.'
    if _SIDE_VIEW.search(crop):
        if portrait:
            return 'The opening frame already shows a strict side profile, one eye visible.'
        return ''
    if full:
        return 'Wide composition from frame one. Leave visible ground beneath every pair of feet.'
    if portrait and re.search(r'\b(?:front(?:al)?|straight[- ]on)\b', crop, re.I):
        return 'An upright, centered portrait. The face dominates the image with background only at the edges.'
    return ''


_AGE = re.compile(r'\b\d{1,3}[- ]year[- ]old\b', re.I)
_AGE_START = re.compile(r'^\s*(?:is\s+)?(?:an?\s+)?(?:fictional\s+)?(' + _AGE.pattern + r')', re.I)
_ATTITUDE = re.compile(
    r'[,;]\s*(?:and )?(?:(?:a|an|very|slight|broad|soft|warm|wide|gentle|cheerful|'
    r'upright|relaxed|serious|calm|neutral|friendly|bright|happy|subtle)\s+){0,5}'
    r'(?:smile|posture|expression|stance)(?=\s*[,;.]|$)', re.I)


def appearance(actor, fields=None):
    """Keep a pack's age and features independent of the current reaction."""
    if fields and fields.get('appearance'):
        return fields['appearance']
    look = identity.stable_traits(actor.get('visual', '') or actor['prompt_identity'])
    if actor['id'].startswith('guest-') and not actor.get('catalog_id'):
        return actor.get('visual', look)
    if not actor.get('reference_mode') and not actor['id'].startswith('guest-'):
        # Legacy built-in descriptions refer to movement from an image.
        return actor['prompt_identity']
    look = _ATTITUDE.sub('', look)
    description = actor['prompt_identity'].removeprefix(actor['prompt_name']).lstrip(' ,:')
    age = _AGE_START.match(description)
    if age and not _AGE.search(look):
        look = f'{age[1]} {cast.subject(actor)}, {look}'
    return look


_HAND_CROP = re.compile(r"^(?:(?:[MF][12]'s|his|her|their) )?(?:(?:left|right|open) )*"
                        r"palm filling the frame\b", re.I)
_STITCHES = re.compile(r'\bembroidery\b.*\b(?:fabric|fibers?|threads?)\b', re.I)


def solo_detail(detail, count):
    """Only simplify the owner of an unambiguous single-subject insert."""
    if count == 1:
        if _HAND_CROP.match(detail):
            return 'palm'
        if _STITCHES.search(detail) and not re.search(
                r'\b(?:hands?|palms?|fingers?|wrists?|eyes?|iris|irises)\b', detail, re.I):
            return 'fabric'
    return ''


_REAR_VIEW = re.compile(r'\b(?:rear[- ]view(?![- ]mirrors?\b)|view from behind)\b', re.I)
_FACE_CLAUSE = re.compile(
    r'\b(?:eyes?|eyebrows?|brows?|cheeks?|cheekbones?|nose|lips?|face|mouth|chin|jawline)\.?$', re.I)
_MIXED_TRAITS = re.compile(
    r'\b(?:hair\w*|locks?|curls?|skin|build|beard\w*|braids?|tall|short|man|woman|aged?|'
    r'wear\w*|dress\w*|clothes|outfit|mask|glasses|hat|coat|jacket|shirt)\b', re.I)


def rear_traits(look):
    """A distant pair seen from behind needs silhouette cues before facial detail."""
    parts = [p.strip() for p in re.split(r'[,;]', look)]
    kept = [p for p in parts if p and (not _FACE_CLAUSE.search(p) or _MIXED_TRAITS.search(p))]
    return ', '.join(kept) if kept and len(kept) < len(parts) else look


def mapping(slot, actor, lead, fields, *, upper=False, detail='', solo='', rear=False, rear_player=False):
    who = name(slot, actor)
    clothes = outfit(slot, actor, fields, lead)
    look = appearance(actor, fields if actor is lead else None)
    # On FL a full portrait description competes with the requested object.
    # Keep the owner and the visible costume. A guest without a costume still
    # needs the supplied identity, and an eye insert needs its facial traits.
    if detail and not engine.REF2VA and not re.search(r'\b(?:eyes?|iris|irises)\b', detail, re.I):
        owner = slot + (' (you)' if actor is lead else '')
        if solo == 'fabric':
            return f'{owner} = {who}.'
        if solo == 'palm':
            # Refer to the age of the hand without staging the whole person.
            age = re.match(r'^(?:an? )?(elderly|senior|\d{1,3}[- ]year[- ]old)\b', look, re.I)
            hand = f'{age[1].lower()} hand' if age else 'hand'
            return f'{owner} = {who}, {hand}.'
        visible = upper_outfit(clothes) or look
        return owner + ' = ' + ', '.join(t.rstrip(' .') for t in (who, visible) if t) + '.'
    role = 'you, the lead' if actor is lead else 'supporting'
    label = cast.SUBJECT[slot[0]].title() + ' ' + slot[1] if slot != 'lead' else 'Lead'
    title = f'{slot} ({label}, {role})'
    look = re.sub(r'[,;]\s*(?:he|she)$', '', look, flags=re.I)
    if rear_player and actor is lead:
        look = game_player.rear_appearance(look)
    elif rear and (actor.get('catalog_id') or not actor['id'].startswith('guest-')):
        look = rear_traits(look)
    bound_detail = detail and engine.REF2VA and actor.get('ref')
    traits = [who, '' if bound_detail else look, upper_outfit(clothes) if upper else clothes]
    if actor is lead and not bound_detail:
        traits.extend(fields.get(k) for k in ('eyewear', 'hat', 'accessories'))
    return title + ' = ' + ', '.join(dict.fromkeys(t.rstrip(' .') for t in traits if t)) + '.'


_OFF_CAMERA = re.compile(
    r'(?:[,;]\s*(?:with )?|\s+with )(?P<actor>[MF][12]) (?:is |stays |remains )?'
    r'(?:(?:fully|entirely|completely) )?(?:off[- ](?:screen|camera)|out of (?:the )?(?:frame|shot))'
    r'(?=[.,;]|$)', re.I)
_DETAIL = re.compile(r'\b(?:close[- ]?up|ECU|CU)(?: insert(?: shot)?)? (?:of|on) (?:the )?(.+)', re.I)
_DETAIL_CLAUSE = re.compile(
    r'\b(?:(?:extreme |macro |insert )?close[- ]?up(?: from (?:directly )?(?:above|below))?|'
    r'(?:macro insert(?: shot)?|insert close[- ]?up at waist level)(?=,\s*only )),\s*'
    r'(?:(?:top[- ]down|overhead|front(?:al)?|side)(?: view)?,\s*)?(?:only )?(?:the )?([^,.;]+)', re.I)
_EYE_CROP = re.compile(
    r'\b(?:eye)?brows? to (?:the )?(?:bridge of (?:the )?nose|nose bridge)\b', re.I)
_PORTRAIT_TARGET = re.compile(
    r'\b(?:[MF][12]|face|eyes?|head|brows?|cheeks?|portrait|lead|man|woman|actor|subject)\b', re.I)
_FEATURE = re.compile(r"^(?:[MF][12]'s |(?:his|her|their) )?(?:(?:two|both|right|left|open|gloved) )*"
                      r"(?:hands?|palms?|(?:(?:index|middle|ring|little) )?fingers?|wrists?|"
                      r"eyes?(?![- ]level\b)|iris|irises)\b", re.I)


def insert_target(camera):
    """Identify an explicit insert without turning a portrait holding a prop into one."""
    from . import camera as lens
    if not camera.get('locked') or camera.get('path') or camera.get('cuts'):
        return ''
    crop = lens.view(camera) or ''
    detail = _DETAIL.search(crop) or _DETAIL_CLAUSE.search(crop)
    if not detail or re.search(r'\b(?:faces?|head|portrait|two[- ]shot)\b', crop, re.I):
        return ''
    surface = re.search(r'\bshowing only (?:the )?([^,;.]+)', crop, re.I)
    if surface and _STITCHES.search(surface[1]):
        return surface[1]
    if _EYE_CROP.search(crop):
        return 'the eyes and bridge of the nose'
    target = re.split('[,.;]', detail[1], 1)[0].strip()
    # A name can also be a body part, as in "Iris holding a watch".
    if re.match(r'^iris (?:holding|wearing|smiling|standing|sitting|looking)\b', target, re.I):
        return ''
    if _FEATURE.match(target):
        return target
    # "The dial in M2's palm" is an object, "M2 holding the dial" a person.
    subject = re.sub(r"\b[MF][12]'s\s+", '', target, flags=re.I)
    if _PORTRAIT_TARGET.search(subject) or re.search(r'\b(?:holding|wearing|smiling|eye[- ]level)\b', subject, re.I):
        return ''
    if re.search(r'\b(?:macro|insert)\b', crop, re.I) or re.search(r'\bfill(?:s|ing) the frame\b', target, re.I):
        return target
    return ''


def portrait_frame(fields, crop):
    """Only an isolated face should project a performance into facial details."""
    if not fields.get('cast_focus') and any(not v.get('offstage') for v in fields.get('actors', {}).values()):
        return False
    if _LOWER.search(crop) or insert_target(fields.get('camera', {})):
        return False
    detail = _DETAIL.search(crop)
    return not detail or (not _FEATURE.match(detail[1]) and bool(_PORTRAIT_TARGET.search(detail[1])))


def reference_profile(fields):
    """Only change the reference angle on a locked, single-person side portrait."""
    from . import director
    camera = fields.get('camera', {})
    if not engine.REF2VA or not camera.get('locked') or camera.get('cuts') or camera.get('path'):
        return False
    crop = director.lens.view(camera)
    if not _SIDE_VIEW.search(crop) or any(p.search(crop) for p in (_OBLIQUE, _TOP_DOWN, _HIGH_VIEW, _BELOW)):
        return False
    return director.close_view(fields) and portrait_frame(fields, crop)


_SCREEN_SIDE = re.compile(
    r'\b([MF][12]) (?:(?:stands|sits|is) )?(?:(?:on|at) (?:the )?(?:screen[- ])?|screen[- ])'
    r'(left|right)\b(?![- ](?:of|arm|hand|knee|foot|leg|side of))', re.I)


def pair_sides(pose, active, view, movement):
    """Keep unambiguous static blocking when suppressing a future end pose."""
    if not pose or len(active) != 2:
        return ''
    existing = ' '.join([view, *movement])
    if _SCREEN_SIDE.search(existing) or re.search(
            r'\b(?:swap|exchange|switch|trade|change (?:places|sides)|pass each other|'
            r'cross|walk|step|move|enter|exit|leave|approach|run|slide)\w*\b',
            existing + ' ' + pose, re.I):
        return ''
    places = [(actor.upper(), side.lower()) for actor, side in _SCREEN_SIDE.findall(pose)]
    if (len(places) != 2 or {k for k, _ in places} != set(active)
            or {side for _, side in places} != {'left', 'right'}):
        return ''
    return ', '.join(f'{slot} on screen {side}' for slot, side in places) + '.'


def compose(actor, fields, view, movement, notes, *, edits=(), rear_player=False):
    from . import director
    active = visible(actor, fields)
    count = len(active)
    if not count:
        raise ValueError('No lead selected')
    focus = fields.get('cast_focus')
    hidden = [cast.mentions(k, a) for k, a in cast.members(actor, fields).items() if k not in active]
    if focus and active[focus] is not actor:
        hidden.append(re.compile(r'\b(?:the lead|protagonist)\b', re.I))

    def onscreen(text):
        if not hidden:
            return text
        # Set descriptions in legacy shots can still contain actor blocking.
        # Project each complete sentence without mutating the group history.
        return ' '.join(part for part in re.split(r'(?<=[.!?])\s+', text)
                        if not any(pattern.search(part) for pattern in hidden))

    camera = director.lens.read(fields)
    crop = director.lens.view(camera)
    detail = onscreen(insert_target(camera))
    view = view.replace('One continuous image of the same lead.', 'One continuous shot.')
    if focus:
        # A direction like "profile of M2, F1 out of frame" still owns the view.
        view = _OFF_CAMERA.sub(lambda m: m[0] if m['actor'].upper() in active else '', view)
        view = onscreen(view.replace('the lead', name(focus, active[focus])))
        if not detail:
            view = view.rstrip() + ' Frame only ' + name(focus, active[focus]) + '.\n'
    face = portrait_frame(fields, crop)
    if not face:
        view = view.replace(' A single face stays at the same scale against a continuous background.', '')
    fixed = camera.get('locked') and not camera.get('cuts') and not camera.get('path')
    if fixed and not detail and not fields.get('pose') and 'pose' in edits:
        if sides := pair_sides(edits['pose'], active, view, movement):
            view = view.rstrip() + ' ' + sides + '\n'
    upper = fixed and director.narrow(crop) and not _LOWER.search(crop)
    portrait = fixed and face and director.close_view(fields)
    visual = director.visible_fields(fields)
    if upper and not detail and not director.close_view(fields) and (cue := upward_view(crop, visual, edits, count)):
        notes = [*notes, cue]
    elif fixed and not detail and (cue := first_view(crop, portrait, director.matches_crop(crop, 'full'))):
        if portrait and reference_profile(fields) and any(a.get('ref') for a in active.values()):
            cue = 'A pure side profile. The camera looks directly at the side of the head at ear height.'
            notes = [*notes, 'One eye and one ear visible in profile. '
                     'The nose, lips and chin form the outer contour throughout.']
        view = view.rstrip() + ' ' + cue + '\n'
    solo = solo_detail(detail, count)
    rear = (fixed and not engine.REF2VA and count == 2 and not detail
            and _REAR_VIEW.search(crop) and director.matches_crop(crop, 'full'))
    actors = ' '.join(mapping(k, a, actor, fields, upper=upper, detail=detail, solo=solo, rear=rear,
                              rear_player=rear_player)
                      for k, a in active.items())
    count_line = ('One person in frame.' if count == 1 else
                  f'Exactly {count} distinct people in frame. Each person appears once.')
    if detail:
        count_line = f'Insert shot. Frame only {detail}.'
        if not engine.REF2VA:
            if 'lighting' not in edits and re.search(r'\b(?:hair|faces?|head|figures?)\b',
                                                      visual.get('lighting', ''), re.I):
                visual.pop('lighting')
            notes = [*notes, f'Macro photography. The entire image is a tight detail of {detail}.']
            if solo == 'palm':
                notes = [*notes, 'A single hand cropped just below the wrist. Only the hand and what it holds '
                         'are in the picture from the first frame.']
            if solo == 'fabric':
                notes = [*notes, 'Nothing but a single patch of embroidered cloth at a fixed magnification '
                         'from start to finish.']
        # A close detail shares the wardrobe and actor bindings. An inherited
        # room layout or a full pose competes with the requested scale.
        for key in ('scene', 'surroundings', 'pose'):
            if key not in edits:
                visual.pop(key, None)
    if (upper and 'scene' in visual and 'scene' not in edits
            and not re.search(r'\b(?:overhead|floor|ground|from above|top[- ]down)\b', crop, re.I)):
        # An inherited backdrop can continue out of the picture. A new set or
        # explicit floor detail is still part of this shot.
        visual['scene'] = _FLOOR.sub('', visual['scene'])
    if portrait and director.face_filling(crop):
        # Keep the inherited setting as context without squeezing a complete
        # tabletop or set layout behind a face. New set directions stay intact.
        for key in ('scene', 'surroundings'):
            if key in visual and key not in edits:
                visual[key] = re.split(r'\s+(?:with|featuring)\s+', visual[key], 1, flags=re.I)[0]
    set_keys = ('style', 'scene', *director.AMBIENCE, 'lighting', 'color_grade', 'pose')
    setting = [visual[k].strip().rstrip(' .') + '.' for k in set_keys if visual.get(k)]
    if fields.get('world') and fields.get('active_action'):
        movement.insert(0, director.visible_motion(fields, fields['active_action']))
    details = [onscreen(x) for x in (*movement, *setting, *notes) if x]
    description = ' '.join(dict.fromkeys(x for x in (count_line, actors, *details) if x))
    attrs = [a for a in fields.get('attributes', ()) if all(onscreen(v) == v for v in a.values())]
    return view + director.apply_attributes(description, attrs)
