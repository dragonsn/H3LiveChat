"""A short model contract for one self-contained, unvoiced game gesture."""

import json
import re
from dataclasses import dataclass

from jsonschema import Draft202012Validator

from . import role_contract, visual_language


SCHEMA = {
    'type': 'object', 'additionalProperties': False, 'required': ['action'],
    'properties': {'action': {'type': 'string', 'pattern': r'^[^<>|\x00-\x1f\x7f-\x9f]+$', 'minLength': 1, 'maxLength': 210}},
}
VALIDATE = Draft202012Validator(SCHEMA)
PROMPT = role_contract.for_mode('game') + '\n' + visual_language.GUIDE + '\n' + """Animate one silent game control. Write one short physical action in third-person English as compact JSON {"action":"The lead ..."}.
Use the exact limb, direction, count and speed. Include the visible endpoint. No backstory, words, camera moves or subsequent actions."""
_NUMBERS = ('one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten')
_COUNTS = {**dict(zip('\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341', _NUMBERS)),
           **{str(i): word for i, word in enumerate(_NUMBERS, 1)}, '\u4e24':'two'}


@dataclass(frozen=True)
class Gesture:
    cue: str
    checks: tuple
    pose: str = ''

    def messages(self, text):
        return [dict(role='system', content=PROMPT), dict(role='user', content=text + '\n' + self.cue)]

    def expand(self, raw, previous):
        data = json.loads(raw)
        if isinstance(data, dict) and isinstance(data.get('action'), str):
            data['action'] = visual_language.clean(data['action'])
        VALIDATE.validate(data)
        action = data['action']
        # Lexical detail checks only describe the English fast path.
        if action.isascii() and (len(action) < 6 or not all(re.search(check, action, re.I) for check in self.checks)):
            raise ValueError('Gesture details need the full director')
        edits = [dict(field='pose', value=self.pose)] if self.pose else []
        action = action.rstrip('. ') + '. Lips stay gently closed.'
        shot = dict(vocal='speech', reply='', action_mode='once', action_name='', action=action,
                    changes=edits, camera='', reset=False, user_action=True, conflicts_active=False,
                    explicit_fields=['pose'] if edits else [], attributes=[],
                    summary=dict(full_body=False, omit_camera=False, remove=[]))
        return json.dumps(dict(world=dict(op='keep'), role=dict(target='keep', use_default_language=False),
                               language=dict(previous, switch_language=False, switch_only=False),
                               requested_seconds=0, shots=[shot]))


def counted_steps(text):
    """A bounded displacement ends in this shot even if the previous request was a walk."""
    match = re.fullmatch(r'(?:walk|take) (\w+) steps? (back(?:wards?)?|forwards?)', text)
    if match:
        count, toward = match.groups()
        forward = toward.startswith('forward')
    elif match := re.fullmatch(
            r'(?:[\u5f80\u5411])?(\u524d[\u8d70\u8fdb]|\u540e[\u8d70\u9000])(\w{1,2})\u6b65', text):
        toward, count = match.groups()
        forward = toward.startswith('\u524d')
    else:
        return
    count = _COUNTS.get(count, count)
    if count not in _NUMBERS:
        return
    direction = 'forward' if forward else 'backward'
    phrase = f'takes {count} step{"" if count == "one" else "s"} {direction}'
    return Gesture(f'Use the phrase "{phrase}" then come to rest.', (rf'\b{phrase}\b',))


def select(message, fields):
    """Match complete commands. Existing blocking, props and scripted states need the joint planner."""
    if any(fields.get(k) for k in ('pose', 'active_action', 'world_rules', 'attributes')):
        return
    text = ' '.join(message.casefold().split()).rstrip('.!\u3002\uff01')
    text = re.sub(r'^(?:please |(?:\u8bf7)?\u4f60|\u8bf7)', '', text)
    for side, name, endpoint in (
            ('left', r'\u5de6\u624b', 'Left hand raised beside the left cheek, palm open.'),
            ('right', r'\u53f3\u624b', 'Right hand raised beside the right cheek, palm open.'),
            ('both', r'(?:\u53cc\u624b|\u4e24\u53ea\u624b)', 'Both hands held up near the shoulders.')):
        hands = side + (' hands' if side == 'both' else ' hand')
        if re.fullmatch(rf'(?:raise|lift) (?:your )?{hands}|(?:\u4e3e|\u62ac)\u8d77{name}|{name}\u4e3e\u8d77\u6765', text):
            return Gesture(f'Raise {hands} and hold. ' + endpoint, (hands, r'rais|lift|up'), endpoint)
    if re.fullmatch(r'wave(?: (?:to|at) me)?|(?:[\u5411\u671d\u5bf9]\u6211)?\u6325\u6325?\u624b', text):
        return Gesture('Wave a hand toward the viewer.', (r'wav', r'hand|palm|wrist|arm'))
    if re.fullmatch(r'(?:gently )?clap (?:twice|two times)|(?:\u8f7b\u8f7b)?\u62cd\u4e24\u4e0b\u624b', text):
        soft = text.startswith(('gently', '\u8f7b'))
        return Gesture('Clap twice' + (' gently.' if soft else '.') + ' Use the words claps twice. Both palms meet and separate.',
                       (r'clap|palm', r'two|twice|2') + ((r'gentl|soft|light|quiet',) if soft else ()))
    if re.fullmatch(r'nod(?: your head)?|\u70b9\u70b9\u5934', text):
        return Gesture('Nod the head once. Dip the chin and bring it back level.', (r'nod', r'head|chin|neck'))
    if re.fullmatch(r'shake your head|\u6447\u6447\u5934', text):
        return Gesture('Shake the head side to side and face forward again.', (r'shak|turn|swing', r'head|chin|neck'))
    if re.fullmatch(r'(?:jump|hop)(?: in place)?|(?:\u539f\u5730)?\u8df3(?:\u4e00\u4e0b)?', text):
        return Gesture('Jump in place and land.', (r'jump|hop|spring|leap', r'land|ground|feet|foot'))
    return counted_steps(text)
