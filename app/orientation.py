"""Output geometry is determined solely by the requested canvas, never the viewer."""
from math import gcd
import os
import re

_LEGACY_VERTICAL = ('Upright vertical column, level horizon, subject upright in the requested crop. '
                    'Use vertical headroom. Fill only this aspect without rotation or letterboxing. Never turn the frame sideways.')
_VERTICAL = ('Upright vertical column, level horizon, subject upright and centered vertically in the requested crop. '
             'When the head is visible, place it in the upper third with vertical headroom. '
             'Fill the frame edge to edge without rotation or letterboxing.')
_HORIZONTAL = ('Upright horizontal frame, level horizon, subject upright in the requested crop. '
               'Sky at the top, ground below. Compose laterally across the width without rotation or letterboxing.')
_HOLD = ' Keep the frame upright edge to edge.'
_CUE = re.compile(r'(?<!\S)(?:Vertical(?: portrait)?|Horizontal landscape) video, \d+:\d+\.(?=\s|$)')
_HEADER = re.compile(r'^integrated_multimodal_description: (?:\[Shot 1\] )?|^summary:\n\[[^\]\n]+\] ', re.M)
_CAMERA = re.compile(r'^Throughout the take: [^\n]+', re.M)
_FORMATS = (
    ('upright', r'\b(?:no|without) (?:letterbox(?:ing)?|black bars|sideways rotation|rotated frame)\b',
     'edge-to-edge upright frame', 'edge-to-edge upright frame'),
    ('rotation', r'\b(?:sideways|rotated|tilted 90 degrees?) (?:frame|video|image|camera)|'
                 r'\b(?:roll|rotate)(?:s|d)? (?:the )?(?:frame|video|image) (?:by )?90 degrees?|'
                 r'\b(?:camera roll|dutch angle|upside[- ]down frame)\b',
     'level frame', 'level frame'),
    ('bars', r'\bletterbox(?:ed|ing)?\b|\bblack bars\b', 'edge-to-edge frame', 'edge-to-edge frame'),
    ('wide', r'\b(?:ultra[- ]?)?wide[- ](?:angle(?: lens| shot)?|(?:establishing )?(?:shot|view|framing|composition))\b|'
             r'\bestablishing[- ](?:shot|view)\b', 'vertical full-body framing', None),
    ('wide', r'\blandscape(?= (?:painting|photograph|art|scenery)\b)', 'scenic', None),
    ('wide', r'\b(?:ultra[- ]?)?widescreen\b|\bpanoram(?:a|ic)\b|\bhorizontal (?:framing|composition|frame)\b|'
             r'\blandscape (?:orientation|composition|format|video|framing|frame)\b|'
             r'\b(?:horizontal|landscape)(?= \d+:\d+| (?:close-up|shot|view))',
     'vertical composition', None),
    ('wide', r'\blandscape\b', 'scenery', None),
    ('sweep', r'\bwide lateral sweep\b|\bsweeping lateral pan\b', 'slight lateral pan', None),
    ('vertical', r'\bvertical (?:column|framing|composition|frame|video|headroom)\b|\bportrait (?:orientation|format|video|framing|frame)\b|'
                 r'\b(?:vertical|portrait)(?= \d+:\d+| (?:close-up|shot|view|full-body|medium|tight))',
     None, 'horizontal composition'),
)
_FORMATS = [(key, re.compile(pattern, re.I), vertical, horizontal) for key, pattern, vertical, horizontal in _FORMATS]
_RATIO = re.compile(r'\b(?:16:9|9:16|3:5|5:3|4:7|7:4|13:23|23:13|5:9|9:5|4:3|3:4|8:5|5:8|21:9)\b')
_MOTION = re.compile(r'(?<!no )(?<!without )\b(?:pan|pann|tilt|push|pull(?! focus)|doll(?:y|ie)|sweep)(?:s|ing|es)?\b', re.I)


def aspect(width, height):
    divisor = gcd(width, height)
    return f'{width // divisor}:{height // divisor}'


def orientation_phrase(width, height):
    if width == height or min(width, height) <= 0 or os.getenv('H3_ORIENTATION_PROMPT', '1') == '0':
        return ''
    framing = 'Vertical portrait' if height > width else 'Horizontal landscape'
    return f'{framing} video, {aspect(width, height)}.'


def _clean(text, portrait, ratio, changes):
    # Avoid reversing a negative instruction when rewriting a conflicting aspect.
    excluded = (r'(?:16:9 |5:3 )?(?:landscape|horizontal|widescreen)' if portrait
                else r'(?:9:16 |3:5 )?(?:portrait|vertical)')
    text, count = re.subn(r'\b(?:no|without) ' + excluded + r'(?: composition| framing| format| frame)\b',
                          'use the requested aspect', text, flags=re.I)
    if count:
        changes.add('aspect')
    for code, pattern, vertical, horizontal in _FORMATS:
        replacement = vertical if portrait else horizontal
        if replacement and pattern.search(text):
            changes.add(code)
            text = pattern.sub(replacement, text)
    if any(m[0] != ratio for m in _RATIO.finditer(text)):
        changes.add('aspect')
        text = _RATIO.sub(ratio, text)
    return text


_MOVES = {
    'vertical': ' Keep the move within the vertical frame.',
    'horizontal': ' Use the horizontal space for the move.',
    'tilt': ' Tilt along the upright column.',
    'dolly': ' Keep the lead in the vertical column as the scale changes.',
    'narrow_pan': ' Keep lateral travel slight within the column.',
    'wide_pan': ' Pan across the width at a level horizon.',
}


def strip_scaffold(visual):
    for template in (_VERTICAL, _LEGACY_VERTICAL, _HORIZONTAL):
        visual = visual.replace(template + ' ', '').removesuffix(template)
    for line in (_HOLD, *_MOVES.values()):
        visual = visual.replace(line, '')
    return re.sub(r' +\n|\n +', '\n', _CUE.sub('', visual)).strip(' ')


def scene_modes(payload, shots):
    """Use shot state, never the words of a transcript, to select v2 text scenes."""
    if (not shots or not payload.get('size') or payload.get('refs') or payload.get('first_frame')
            or payload.get('_prop_refs') or shots[0].get('fields', {}).get('pose_view')):
        return [''] * len(shots)
    width, height = map(int, payload['size'].split('x'))
    if height <= width or not orientation_phrase(width, height):
        return [''] * len(shots)
    modes = []
    for shot in shots:
        fields = shot.get('fields', {})
        if fields.get('world') and fields.get('world_kind') == 'game':
            modes.append('game')
        elif (fields.get('world') or fields.get('style') or fields.get('actors')
              or shot.get('director_scene') or shot.get('camera_reset')):
            modes.append('scene')
        else:
            modes.append('')
    return modes


_GAME = 'A short mobile game clip. '
_SIDE_MASTER = re.compile(r'^(Throughout the take: Camera: )Wide (establishing )?shot[.,] fixed side view\b', re.I)
_ESTABLISHING = re.compile(r'^(Throughout the take: Camera: (?:locked-off )?)Wide establishing shot\b', re.I)
_SCENE_FORMAT = re.compile(
    r'\b(?:widescreen (?:16:9 )?landscape format|(?:16:9 )?widescreen (?:format|composition)|'
    r'(?:16:9 )?landscape (?:orientation|format|composition))\b', re.I)


def _scene(text, ratio, changes):
    # Keep the actual lens, motion, scenery and the dimensions of objects in the shot.
    def side_view(match):
        scale = 'Establishing shot' if match[2] else 'Distant view'
        return match[1] + scale + ', a fixed view across the action'

    text, side = _SIDE_MASTER.subn(side_view, text)
    text, establishing = _ESTABLISHING.subn(r'\1Establishing shot', text)
    text, setting = re.subn(r'\bpanoramic film set\b', 'spacious film set', text, flags=re.I)
    if side or establishing or setting:
        changes.add('wide')
    text, count = _SCENE_FORMAT.subn('Edge-to-edge picture', text)
    if count:
        changes.add('aspect')

    def size(match):
        if match[2] != ratio:
            changes.add('aspect')
        return match[1] + ratio

    return re.sub(r'\b((?:vertical|portrait) )(\d+:\d+)\b', size, text, flags=re.I)


def orient_prompt(prompt, size, changes=None, *, scenes=()):
    """Orient each visual window immediately after its H3 syntax. Never edit a transcript."""
    width, height = map(int, size.split('x'))
    cue = orientation_phrase(width, height)
    portrait = height > width
    ratio = aspect(width, height) if cue else ''
    if changes is None:
        changes = set()

    def window(part, mode):
        visual, tag, speech = part.partition('<d>')
        suffix = tag + speech
        # Strip our prior scaffold before composing, reconditioning or changing size.
        visual = strip_scaffold(visual)
        if not cue:
            return visual + (' ' if visual and tag else '') + suffix
        # Subject definitions, reference bindings, timing and sound are protocol data.
        visual, audio, notes = visual.partition('\n\noverall_soundscape:')
        header = _HEADER.search(visual)
        pos = header.end() if header else 0

        def clean(text):
            if portrait and mode:
                return _scene(text, ratio, changes)
            return _clean(text, portrait, ratio, changes)

        body = clean(visual[pos:])
        # Timed cut views can follow the transcript. Never rewrite spoken text or audio notes.
        if tag and '</d>' in speech:
            words, end, tail = speech.partition('</d>')
            tail = re.sub(r'^\[Shot \d+\] At [^\n]+', lambda m: clean(m[0]), tail, flags=re.M)
            suffix = tag + words + end + tail

        if portrait and mode:
            # A second description of gravity or aspect can itself turn a world sideways.
            if mode == 'game' and not body.startswith(_GAME):
                body = _GAME + body
            return visual[:pos] + body + audio + notes + (' ' if tag and body else '') + suffix

        def camera(match):
            text = match[0].rstrip()
            if portrait:
                text = re.sub(r'\bhead to waist visible\b', 'head to waist fits the vertical frame', text, flags=re.I)
            if motion := _MOTION.search(text):
                verb = motion[0].lower()
                if portrait:
                    text += _MOVES['vertical']
                    if verb.startswith('tilt'):
                        text += _MOVES['tilt']
                    elif verb.startswith(('push','pull','doll')) and 'pull focus' not in text.lower():
                        text += _MOVES['dolly']
                    elif verb.startswith(('pan','sweep')):
                        text += _MOVES['narrow_pan']
                else:
                    text += _MOVES['wide_pan'] if verb.startswith('pan') else _MOVES['horizontal']
            return text + _HOLD
        body = body.lstrip(' ')
        body = _CAMERA.sub(camera, body)
        prefix = cue + ' ' + (_VERTICAL if portrait else _HORIZONTAL)
        return (visual[:pos] + prefix + ' ' + body + audio + notes + (' ' if tag and body else '') + suffix).rstrip(' ')

    return ' || '.join(window(part, scenes[i] if i < len(scenes) else '')
                       for i, part in enumerate(prompt.split(' || ')))


def prepare(payload):
    if payload.get('size'):
        changes = set(payload.get('_orientation_terms', ()))
        payload['prompt'] = orient_prompt(payload['prompt'], payload['size'], changes,
                                          scenes=payload.get('_portrait_scenes', ()))
        if changes:
            payload['_orientation_terms'] = sorted(changes)


def decision(payload):
    from . import h3_prompt
    w, h = map(int, payload['size'].split('x'))
    return dict(orientation='portrait' if h > w else 'landscape' if w > h else 'square',
                prompt_version='v2' if h3_prompt.structured(payload['prompt']) else 'v1',
                bucket=payload['size'], first_frame_present=bool(payload.get('first_frame')),
                refs_count=len(payload.get('refs') or ()),
                size=payload['size'], aspect=aspect(w, h), first_frame=bool(payload.get('first_frame')),
                refs=len(payload.get('refs') or ()), ref_audio=bool(payload.get('ref_audio')),
                sanitized=payload.get('_orientation_terms', []))
