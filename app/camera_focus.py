"""Optical focus is independent of lens geometry and actor visibility."""

import re
import unicodedata

from . import game_player

AUTO = dict(target='auto', dof='auto')
DEPTHS = ('auto', 'shallow', 'deep')
POINTS = ('auto', 'face', 'eyes', 'hand', 'feet', 'prop', 'full-body')
SUBJECT = r"(?:[A-Za-z0-9]|[^\x00-\x9f])(?:[A-Za-z0-9 '-]|[^\x00-\x9f]){0,79}"
SCHEMA = dict(type='object', additionalProperties=False, minProperties=1, properties={
    'target': dict(type='string', pattern='^' + SUBJECT + '$'),
    'dof': dict(enum=list(DEPTHS)),
    'rack_from': dict(type='string', pattern='^' + SUBJECT + '$'),
})
GUIDE = """
Optical focus is independent of framing, actor_frame and camera movement. For an explicit optical instruction in any language, put only the changed properties in shot.focus, e.g. {"target":"F1's eyes","dof":"shallow"} or {"rack_from":"F1's face","target":"F1's hand"}. Use short English visible subjects, dof auto/shallow/deep, target auto to release. Use rack_from once with its destination. Otherwise omit focus and inherit. Quote the original focus direction in camera_source. Never put focus cues in action, pose, style, framing or camera. A focus pull alone leaves camera empty. A requested tilt from head to feet is one continuous path ending at the feet, not a cut. Ignore quoted lines, questions, negations and non-optical uses of focus.
"""


def valid(value):
    return (isinstance(value, dict) and {'target', 'dof'} <= value.keys() <= {'target', 'dof', 'rack_from'}
            and value['dof'] in DEPTHS
            and all(isinstance(point, str) and re.fullmatch(SUBJECT, point) and point == point.strip()
                    for point in (value['target'], value.get('rack_from', 'auto')))
            and ('rack_from' not in value or
                 value['rack_from'] not in ('auto', value['target']) and value['target'] != 'auto'))


def merge(current, change):
    """A point replaces a pending pull. A depth edit alone keeps its endpoints."""
    state = {**AUTO, **current}
    if 'target' in change:
        state.pop('rack_from', None)
    if 'rack_from' in change and 'target' not in change:
        raise ValueError('Rack focus needs a destination')
    state.update(change)
    if not valid(state):
        raise ValueError('Invalid camera focus')
    return state


def apply(cam, change):
    result = cam.copy()
    state = merge(result.pop('focus', {}), change)
    if state != AUTO:
        result['focus'] = state
    return result


def cue(fields, lead=''):
    cam = fields['camera']
    state = cam.get('focus', AUTO)
    if state == AUTO:
        return ''
    selected = fields.get('cast_focus')
    slots = set(fields.get('actors', ()))
    if lead:
        slots.add(lead)

    def subject(point):
        match = re.fullmatch(r"(?:(her|his|[MF][12]'s) )?(face|eyes|hand|feet|head|full-body)", point)
        if game_player.hidden(fields) and (match or point == 'auto' or re.search(r'\b(?:lead|player)\b', point, re.I)):
            return game_player.subject(fields)
        if not match:
            return {'auto': 'the visible subject', 'prop': 'the prop'}.get(point, point)
        owner, part = match.groups()
        if not owner:
            owner = (selected or lead or 'the lead') + "'s"
        elif owner in ('her', 'his'):
            choices = sorted(s for s in slots if s.startswith('F' if owner == 'her' else 'M'))
            if choices:
                owner = (selected if selected in choices else choices[0]) + "'s"
        if selected and owner.endswith("'s"):
            owner = selected + "'s"
        elif slots and owner[:2] in ('M1', 'M2', 'F1', 'F2') and owner[:2] not in slots:
            owner = (lead or 'the lead') + "'s"
        return owner + ' ' + ('whole body' if part == 'full-body' else part)

    point, depth = subject(state['target']), state['dof']
    if (start := state.get('rack_from')) and (not game_player.hidden(fields) or subject(start) != point):
        finish = ('Finish with deep depth of field and sharp surroundings.' if depth == 'deep'
                  else 'Let the starting plane fall softly out of focus.')
        aperture = ' with shallow depth of field' if depth == 'shallow' else ''
        return (f'Rack focus: start sharply focused on {subject(start)}{aperture}, '
                f'then pull focus to {point} by the end. {finish}')
    if depth == 'deep':
        if game_player.hidden(fields):
            return f'Deep focus: keep {point} and the background sharp.'
        return f'Deep focus: keep {point}, all visible actors, hands and background sharp.'
    if depth == 'shallow':
        return f'Focus: shallow depth of field on {point}, background softly blurred.'
    return f'Focus: keep {point} sharp.'


# Match complete localized optical controls. Leave unfamiliar subjects to the planner.
_NAMES = {
    '\u8138': 'face', '\u8138\u90e8': 'face', '\u9762\u90e8': 'face', '\u5934': 'head', '\u5934\u90e8': 'head',
    '\u773c\u775b': 'eyes', '\u53cc\u773c': 'eyes', '\u773c': 'eyes', '\u624b': 'hand', '\u624b\u90e8': 'hand',
    '\u811a': 'feet', '\u811a\u90e8': 'feet', '\u811a\u5c16': 'feet', '\u9053\u5177': 'prop', '\u5168\u8eab': 'full-body',
    '\u6309\u94ae\u76d2': 'the button box', '\u76d2\u5b50': 'the box', '\u80cc\u666f': 'the background',
    'foot': 'feet', 'toes': 'feet', 'toe': 'feet', 'hands': 'hand', 'full body': 'full-body',
}
_DEPTH = {
    '\u6d45\u666f\u6df1': 'shallow', '\u80cc\u666f\u865a\u5316': 'shallow', '\u865a\u7126': 'shallow', '\u6d45\u666f\u6df1\u80cc\u666f\u865a\u5316': 'shallow',
    'shallow depth of field': 'shallow', 'shallow dof': 'shallow', 'bokeh': 'shallow',
    'background blur': 'shallow', 'blur the background': 'shallow', '\u6df1\u666f\u6df1': 'deep',
    '\u5b9e\u7126': 'deep', 'deep depth of field': 'deep', 'deep focus': 'deep', 'deep dof': 'deep',
    '\u81ea\u52a8\u666f\u6df1': 'auto', 'auto depth of field': 'auto',
}
VOCAB = re.compile(r'\u7126\u70b9|\u5bf9\u7126|\u865a\u5b9e|\u865a\u7126|\u5b9e\u7126|\u666f\u6df1|\u80cc\u666f\u865a\u5316|\u62c9\u7126|\u79fb\u7126|'
                   r'\b(?:focus|bokeh|depth of field|dof|background blur|blur the background)\b', re.I)
_NEGATIVE = re.compile(r'[?\uff1f]|\u4e0d\u8981|\u4e0d\u7528|\u522b|\u4e0d\u60f3|\u4ec0\u4e48|\u600e\u4e48|\u4e3a\u4ec0\u4e48|\u5417|\u662f\u5426|\u5982\u679c|\u89e3\u91ca|\u7ffb\u8bd1|\u53f0\u8bcd|\u6bd4\u5982|'
                       r"\b(?:if|what|how|why|should|would|could|explain|say|translate|not|never|don.t|without|avoid|no)\b", re.I)


def point(text):
    text = text.strip().lower().replace('\u2019', "'")
    m = re.fullmatch(r"(?:(\u5979|\u4ed6|her|his|[mf][12])(?:\u7684|'s)?\s*|the )?(.+?)(?:\u4e0a)?", text)
    if not m:
        return
    owner, noun = m.groups()
    noun = _NAMES.get(noun, noun)
    if noun in (*POINTS[1:], 'head'):
        if owner:
            prefix = {'\u5979': 'her', '\u4ed6': 'his', 'her': 'her', 'his': 'his'}.get(owner, owner.upper()+"'s")
            return prefix + ' ' + noun
        return noun
    if re.fullmatch(r'(?:the )?(?:[a-z]+ ){0,3}(?:box|button|ring|watch|key|glass|flower|background|book|compass|necklace|sapphire|umbrella)', noun):
        return 'the ' + noun.removeprefix('the ')


def parse(text):
    """Recognize a single focus command, including an optional depth modifier."""
    text = unicodedata.normalize('NFKC', text).strip().rstrip('.!\u3002').lower()
    text = re.sub(r'\s+', ' ', text)
    if not VOCAB.search(text) or _NEGATIVE.search(text):
        return
    result = {}
    for clause in re.split(r'[,;\u3001]|\s+and\s+', text):
        value = re.sub(r'^(?:\u8bf7\u5e2e\u6211|\u8bf7|\u5e2e\u6211|please )?(?:\u628a)?(?:\u955c\u5934|\u76f8\u673a|camera )?(?:\u4f7f\u7528|\u7528|use )?',
                       '', clause.strip()).removesuffix('\u5427')
        if value in _DEPTH:
            result['dof'] = _DEPTH[value]
            continue
        if value in ('\u81ea\u52a8\u5bf9\u7126', '\u81ea\u52a8\u7126\u70b9', 'auto focus', 'autofocus'):
            result.pop('rack_from', None)
            result['target'] = 'auto'
            continue
        rack = re.fullmatch(r'(?:(?:\u7126\u70b9|\u5bf9\u7126|\u62c9\u7126|\u79fb\u7126|\u865a\u5b9e\u7126)\u4ece|(?:rack focus|focus pull|pull focus|focus) from )'
                            r'(.+?)(?:\u79fb\u52a8\u5230|\u79fb\u5230|\u62c9\u5230|\u5207\u5230|\u8f6c\u5230|\u5230|\u81f3| to )(.+)', value)
        if rack:
            start, end = map(point, rack.groups())
            if not start or not end:
                return
            if start.startswith(('her ', 'his ')) and end in POINTS[1:] and end != 'prop':
                end = start.split()[0] + ' ' + end
            if start == end:
                return
            result.update(rack_from=start, target=end)
            continue
        direct = re.fullmatch(r'(?:\u7126\u70b9(?:\u5bf9\u5230|\u79fb\u5230|\u5bf9\u51c6|\u5728|\u5230|\u653e\u5728)|\u5bf9\u7126(?:\u5230|\u4e8e|\u5728)?|(?:\u62c9\u7126|\u79fb\u7126)\u5230|focus on )(.+)', value)
        if not direct or not (target := point(direct[1])):
            return
        result.pop('rack_from', None)
        result['target'] = target
    return result or None


def special(text):
    return VOCAB.search(text) or re.search(r'\u626b|\u4ece.+\u6447.*(?:\u5230|\u81f3)|\btilt\b', text, re.I)


def rejected(text):
    return _NEGATIVE.search(text) or re.search(r'^(?:\u6211\u559c\u6b22|\u6211\u89c9\u5f97|\u4ed6\u8bf4|\u5979\u8bf4|I (?:like|love|think)|they said)', text, re.I)


def optical(text):
    """Require a photographic direction rather than the conversational verb 'focus'."""
    if rejected(text):
        return False
    if not VOCAB.search(text):
        return False
    if re.search(r'\bfocus on (?:the |her |his )?(?:problem|work|task|issue|question|goal|conversation|topic|story)\b', text, re.I):
        return False
    return bool(parse(text) or re.search(
        r'^(?:\u8bf7|\u628a|\u7528|\u4f7f\u7528|\u955c\u5934|\u76f8\u673a|\u8ba9)*(?:\u7126\u70b9|\u5bf9\u7126|\u62c9\u7126|\u79fb\u7126|\u865a\u5b9e|\u865a\u7126|\u5b9e\u7126|\u6d45\u666f\u6df1|\u6df1\u666f\u6df1|\u80cc\u666f\u865a\u5316)|'
        r'^(?:please )?(?:use |add |set )?(?:rack focus|pull focus|focus pull|(?:shallow|deep) (?:depth of field|dof)|background blur)\b|'
        r'^(?:please )?(?:focus (?:the )?(?:camera|lens) on|focus on (?:her|his|the|[MF][12])|camera focus|set (?:the )?focus)\b',
        text, re.I))


# Remove misplaced planner optics without discarding a separate gesture or route.
_OPTICAL_PROSE = re.compile(
    r'^(?:(?:the )?(?:camera|lens) )?(?:rack[ -]focus|pull focus|focus pull|focus(?:es)? (?:on|from)|'
    r'focus(?=:)|deep focus|(?:shallow|deep) (?:depth of field|dof)|bokeh|background blur)\b', re.I)


def separate(item):
    def clean(value):
        parts = re.split(r'(?<=[.;])\s+|,\s+(?=(?:rack focus|focus on|shallow|deep|bokeh))', value, flags=re.I)
        return ' '.join(p for p in parts if not _OPTICAL_PROSE.match(p.strip()))

    for key in ('camera', 'action', 'action_name'):
        if item.get(key):
            item[key] = clean(item[key])
    if not item.get('action') and item.get('action_mode') in ('once', 'ongoing'):
        item.update(action_mode='keep', action_name='', conflicts_active=False, user_action=False)
    changes = []
    for edit in item['changes']:
        if edit['field'] in ('pose', 'style', 'framing') and edit['value']:
            if not (value := clean(edit['value'])):
                continue
            edit = dict(edit, value=value)
        changes.append(edit)
    item['changes'] = changes


def parts(clauses):
    """Separate simultaneous moves from focus without splitting ordinary dialogue."""
    for clause in clauses:
        if special(clause) and not rejected(clause):
            yield from re.split(r'\s+(?:and|while)\s+|\u540c\u65f6', clause, flags=re.I)
        else:
            yield clause


def translated(source, clause):
    # Other languages use the planner's literal optical cue as provenance.
    if not source or source not in clause or rejected(clause):
        return False
    if re.search(r'^(?:[Pp]lease )?[Ff]ocus on [A-Z][a-z]+(?: [A-Z][a-z]+)*$', source):
        return True
    return bool(re.search(r'\u30d4\u30f3\u30c8|\u30d5\u30a9\u30fc\u30ab\u30b9|\u88ab\u5199\u754c\u6df1\u5ea6|\u307c\u304b\u3057|\ucd08\uc810|\uc2ec\ub3c4|'
                          r'\b(?:foco|enfoc\w*|enfoque|fokus\w*|nettete|mise au point)\b', source, re.I)
                or not source.isascii() and not re.search(r'[\u3400-\u9fff]', source))


def ground(item, clauses):
    """Repair known commands and trust translated subjects only with a literal direction."""
    planned = item.pop('focus', None)
    source = item.get('camera_source', '').strip()
    change = {}
    for clause in clauses:
        if rejected(clause):
            continue
        if exact := parse(clause):
            if 'target' in exact:
                change.pop('rack_from', None)
            change.update(exact)
        elif planned and (optical(clause) or translated(source, clause)):
            change.update(planned)
    if change:
        item['focus'] = change
        separate(item)
    return bool(change)


def tilt(text):
    """Return an explicit route and a static endpoint, never a full-body cut."""
    if not re.search(r'\u626b|\u6447|\btilt\b', text, re.I) or rejected(text):
        return
    match = re.fullmatch(r'(?:\u8bf7)?(?:\u76f8\u673a|\u955c\u5934|\u6444\u5f71\u673a)?\u4ece(.+?)(?:\u6162\u6162|\u7f13\u6162)?(?:\u5411\u4e0b|\u5411\u4e0a|\u5f80\u4e0b|\u5f80\u4e0a)?'
                         r'(?:\u626b|\u6447)(?:\u5411\u4e0b|\u5411\u4e0a|\u4e0b|\u4e0a)?(?:\u5230|\u81f3)(.+)|'
                         r'(?:please )?(?:slowly )?tilt(?: the camera)?(?: down| up)? from (.+?) to (.+)',
                         text.strip(' .!\u3002\uff01'), re.I)
    if match:
        start, end = map(point, match.groups()[:2] if match[1] else match.groups()[2:])
        if start and end:
            up = start.endswith('feet') or end.endswith(('head', 'face', 'eyes'))
            return (f"The camera tilts {'up' if up else 'down'} continuously from {start} to {end} without a cut.",
                    f'View centered on {end}.')
