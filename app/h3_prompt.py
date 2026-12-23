"""Deterministic H3 text syntax. Conditioning and timing remain Tela request fields."""
import re

WINDOW = ' || '
BASE = 'integrated_multimodal_description: '
DETAIL = '\n\ndetailed_description:\n'
LAYOUT = 'Use <Picture 1> only as a layout reference for the redrawn scene. '


def version(debug=None):
    return (debug or {}).get('prompt_version', 'v1')


def enabled(debug=None):
    return version(debug) == 'v2'


def reference_header(payload, body):
    """Describe only the actual visual source, never a latent or refresh anchor."""
    if not payload.get('refs'):
        return BASE, body
    body, tag, transcript = body.partition('<d>')
    if payload.get('_handoff') == 'video' and payload.get('_context'):
        source = '<Video 1>'
        definition = 'is the preceding video.'
        task = 'video continuation'
        summary = 'Continue the performance from the end of <Video 1>.'
        retention = '(continuation): partially_preserved - Carry the last visible state into the new action.'
        if source not in body:
            body = 'Continue from <Video 1>. ' + body
    elif body.startswith(LAYOUT):
        source = '<Picture 1>'
        definition = 'is a layout guide.'
        task = 'reference generation'
        summary = 'Redraw the scene using the layout of <Picture 1>.'
        retention = '(layout): weak_reference - Use spatial arrangement only.'
    elif payload.get('first_frame'):
        source = '<Picture 1>'
        definition = 'is the opening frame.'
        task = 'keyframe completion'
        summary = 'Animate the scene starting from <Picture 1>.'
        retention = '([Shot 1] first frame): fully_preserved - Start from the supplied frame.'
        body = 'The shot begins from <Picture 1>. ' + body
    else:
        source = '<Subject 1>'
        definition = 'is the lead in <Picture 1>.'
        task = 'reference generation'
        summary = 'Show <Subject 1> performing the directed action.'
        retention = '(appears in [Shot 1]): partially_preserved - Retain identity under the current direction.'
        body = re.sub(r'The (?:person|character) in <Picture 1>\.', '<Subject 1>.', body, count=1)
        body = re.sub(r'The (?:person|character) \(S1\)', '<Subject 1> (S1)', body, count=1)
    return (f'subject_definitions:\n{source} {definition}\n\nsummary:\n[{task}] {summary}'
            f'\n\nretention_analysis:\n{source} {retention}{DETAIL}'), body + tag + transcript


def valid_time(ms, previous, frames, fps):
    return type(ms) is int and previous < ms and ms * fps < frames * 1000


def timeline(body, cuts, frames, fps=24):
    """Use local playback time. Never sort, clamp or manufacture a cut."""
    lines = ['[Shot 1] ' + body]
    previous = 0
    for cut in cuts:
        ms = cut['at_ms']
        if not valid_time(ms, previous, frames, fps):
            continue
        seconds, fraction = divmod(ms, 1000)
        stamp = f'{seconds // 60:02}:{seconds % 60:02}.{fraction:03}'
        lines.append(f"[Shot {len(lines)+1}] At {stamp}, the shot cuts to {cut['view'].rstrip(' .')}.")
        previous = ms
    return '\n'.join(lines)


def audio_notes(value, fallback, body):
    transcript = re.search(r'<d>\[\w+\] (.*?)</d>', body, re.S)
    if not value or (transcript and transcript[1].casefold() in value.casefold()):
        return fallback
    sentences = re.split(r'(?<=[.!?])\s+', value.strip())
    return ' '.join(sentences[:4])


def locate_camera(header, body):
    # Reference selection happens after the plain visual cue is assembled.
    match = re.search(r'Throughout the take: [^\n<]+', body.partition('<d>')[0])
    if not match:
        return header, body
    cue = match[0].strip()
    body = (body[:match.start()] + body[match.end():].lstrip()).strip()
    if header == BASE:
        return header, cue + '\n' + body
    return header.replace('\n\nretention_analysis:', '\n' + cue + '\n\nretention_analysis:'), body


def compose(payload, shots, debug=None):
    """Format each local beat after reference selection and before logging or caching."""
    if not enabled(debug):
        return
    windows = payload['prompt'].split(WINDOW)
    result = []
    for i, (body, shot) in enumerate(zip(windows, shots, strict=True)):
        if len(windows) > 1:
            frames = payload['window_frames'] - (payload['window_overlap'] if i else 0)
        else:
            frames = payload.get('_publish_frames', payload['frames'])
        frames = min(frames, shot.get('entry_frames', frames))
        header, body = reference_header(payload, body)
        header, body = locate_camera(header, body)
        cuts = shot.get('fields', {}).get('camera', {}).get('cuts', shot.get('cuts', ()))
        description = timeline(body, cuts, frames, payload.get('_publish_fps', 24))
        silent = payload['audio'] == 'none'
        sound = 'N/A' if silent else audio_notes(shot.get('sound'), 'Low ambient sound follows the setting.', body)
        music = 'N/A' if silent else audio_notes(shot.get('music'), 'N/A', body)
        result.append(f'{header}{description}\n\noverall_soundscape: {sound}\n\nnon_diegetic_music: {music}')
    payload['prompt'] = WINDOW.join(result)


def structured(prompt):
    return prompt.startswith((BASE, 'subject_definitions:\n'))


def continuation(prompt, kind):
    """Rebind an already formatted idle or standalone request to its actual parent."""
    result = []
    for window in prompt.split(WINDOW):
        timeline_text = window.partition(DETAIL)[2] or window.removeprefix(BASE)
        body = timeline_text.removeprefix('[Shot 1] ').removeprefix('The shot begins from <Picture 1>. ')
        body = body.removeprefix(LAYOUT).replace('<Subject 1>', 'The same lead')
        if kind == 'video':
            body = body.replace('<Picture 1>', '<Video 1>')
            header, body = reference_header(dict(refs=True, _handoff=kind, _context=True), body)
        else:
            header = BASE
            for noun in ('person', 'character'):
                body = body.replace(f'The {noun} in <Picture 1>.', f'The same {noun}.')
        if DETAIL in window:
            summary = window.partition(DETAIL)[0]
            cue = re.search(r'Throughout the take: [^\n]+', summary)
            if cue:
                body = cue[0] + '\n' + body
        header, body = locate_camera(header, body)
        result.append(header + '[Shot 1] ' + body)
    return WINDOW.join(result)
