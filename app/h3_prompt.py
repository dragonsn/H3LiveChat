"""Deterministic H3 text syntax. Conditioning and timing remain Tela request fields."""
import re
from .character_pack import portrait_id
from . import game_player, orientation

WINDOW = ' || '
BASE = 'integrated_multimodal_description: '
DETAIL = '\n\ndetailed_description:\n'
LAYOUT = 'Use <Picture 1> only as a layout reference for the redrawn scene. '
TEXT_LEAD = re.compile(r'(<(?:man|woman|character) 1>) is ')
PICTURE_CUE = 'Continue from <Picture 1>. '


def version(debug=None):
    return (debug or {}).get('prompt_version', 'v1')


def enabled(debug=None):
    return version(debug) == 'v2'


PACK_DEFINITION = '<Subject 1> is the person in <Picture 1>.'
PACK_RETENTION = '<Picture 1>: reference - Use only facial features, hairstyle and body shape (physique). '


def module_prompt(prompt, pack):
    """Bind only generated headers after lookup. Retry starts from the original portrait prompt."""
    if not pack.stack and not pack.extra_images:
        return prompt
    if pack.stack:
        definition = '<Subject 1> is the person in the identity views of <Video 1>.'
        retention = PACK_RETENTION.replace('<Picture 1>', '<Video 1>')
    else:
        labels = [f'<Picture {i}>' for i in range(1, len(pack.extra_images) + 2)]
        definition = '<Subject 1> is the same person in ' + ', '.join(labels) + '.'
        retention = '\n'.join(PACK_RETENTION.rstrip().replace('<Picture 1>', label) for label in labels) + ' '
    windows = []
    for part in prompt.split(WINDOW):
        header, sep, body = part.partition(DETAIL)
        if not sep or PACK_DEFINITION not in header or PACK_RETENTION not in header:
            return None
        header = header.replace(PACK_DEFINITION, definition, 1).replace(PACK_RETENTION, retention, 1)
        windows.append(header + sep + body)
    return WINDOW.join(windows)


def reference_header(payload, body, *, cuts=False, insert=False, profile=False):
    """Describe only the actual visual source, never a latent or refresh anchor."""
    body, tag, transcript = body.partition('<d>')
    if insert or profile:
        body = body.replace('Vertical portrait video, ', 'Vertical video, ')
    if not payload.get('refs'):
        return BASE, body + tag + transcript
    if payload.get('_cast_refs'):
        definitions, retention = [], []
        task = 'reference generation'
        for i, binding in enumerate(payload['_cast_refs'], 1):
            slot = binding['slot']
            definitions.append(f'<Subject {i}> is {slot}, the person in <Picture {i}>.')
            if insert:
                retention.append(f'<Picture {i}>: reference - Identity of {slot} for the visible detail only.')
            elif profile:
                retention.append(f'<Picture {i}>: reference - Retain the identity of {slot} from a different angle. '
                                 'Show this person in exact profile from the first frame.')
            else:
                retention.append(f'<Picture {i}>: reference - Preserve facial features and build for {slot} only. '
                                 'Use the directed wardrobe, pose and camera.')
            if payload.get('ref_audio') == f"pack:{binding['id']}/voice.wav":
                definitions.append(f'<Audio 1> is the voice-timbre reference for <Subject {i}> (S1).')
                retention.append('<Audio 1>: reference - Preserve only the timbre. Speak the transcript once.')
                task += ' + audio reference'
        summary = 'Keep each assigned person distinct through the directed cuts.' if cuts else (
            'One continuous shot. Each assigned actor appears once.')
        if insert:
            summary = 'One continuous insert shot. The detail fills the frame from edge to edge.'
        header = ('subject_definitions:\n' + '\n'.join(definitions) + f'\n\nsummary:\n[{task}] {summary}'
                  + '\n\nretention_analysis:\n' + '\n'.join(retention) + DETAIL)
        return header, body + tag + transcript
    if portrait_id(payload):
        voice = bool(payload.get('ref_audio'))
        body = re.sub(r'The (?:person|character) in <Picture 1>\.', '<Subject 1>.', body, count=1)
        body = re.sub(r'The (?:person|character) \(S1\)', '<Subject 1> (S1)', body, count=1)
        # Describe the output aspect ratio without suggesting a portrait composition.
        body = body.replace('Vertical portrait video, ', 'Vertical video, ')
        definition = PACK_DEFINITION
        task = 'reference generation'
        summary = 'Follow <Subject 1> through the timed cuts.' if cuts else 'A continuous single shot of <Subject 1>.'
        retention = (PACK_RETENTION +
                     'Ignore all garments, clothing and accessories in the reference images. '
                     'Use only the current shot description for clothing, accessories and framing.\n'
                     '<Subject 1> (appears in [Shot 1]): fully_preserved - Preserve only these identity traits throughout.')
        if voice:
            definition += '\n<Audio 1> is the voice-timbre reference for <Subject 1> (S1).'
            task += ' + audio reference'
            summary += ' Use the voice timbre of <Audio 1>.'
            retention += '\n<Audio 1>: reference - Match only the voice timbre. Use only the directed transcript for S1.'
        return (f'subject_definitions:\n{definition}\n\nsummary:\n[{task}] {summary}'
                f'\n\nretention_analysis:\n{retention}{DETAIL}'), body + tag + transcript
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
        if match := TEXT_LEAD.search(body):
            definition = f'is {match[1]}, the lead in <Picture 1>.'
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
    props = shots[0].get('fields', {}).get('prop_refs') if shots else None
    pose = shots[0].get('fields', {}).get('pose_view') if shots else None
    if any(shot.get('fields', {}).get('pose_view') != pose for shot in shots):
        raise ValueError('Pose changed within a request')
    if any(shot.get('fields', {}).get('prop_refs') != props for shot in shots):
        raise ValueError('Prop references changed within a request')
    if props:
        from . import engine, prop_assets, prop_reference
        if not engine.REF2VA or not prop_assets.valid(props):
            raise ValueError('Prop references require Ref2VA')
        payload['_prop_refs'] = props
    if not pose and not props and not enabled(debug) and not portrait_id(payload):
        if payload.get('refs') and not payload.get('_context'):
            # Plain prompts have no separate reference header.
            payload['prompt'] = WINDOW.join(TEXT_LEAD.sub(PICTURE_CUE + r'\g<0>', part, count=1)
                                            for part in payload['prompt'].split(WINDOW))
        # Legacy dolly and wide-shot templates assume a human subject. Reuse
        # the game scene wording for occupied portrait windows in v1 too.
        if any(game_player.occupied(shot.get('fields', {})) for shot in shots):
            payload['_portrait_scenes'] = ['game' if game_player.occupied(shot.get('fields', {})) else ''
                                           for shot in shots]
        orientation.prepare(payload)
        return
    windows = payload['prompt'].split(WINDOW)
    # Select the scene wording only after first-frame and reference binding.
    modes = orientation.scene_modes(payload, shots)
    if any(modes):
        payload['_portrait_scenes'] = modes
    result = []
    for i, (body, shot) in enumerate(zip(windows, shots, strict=True)):
        if len(windows) > 1:
            frames = payload['window_frames'] - (payload['window_overlap'] if i else 0)
        else:
            frames = payload.get('_publish_frames', payload['frames'])
        frames = min(frames, shot.get('entry_frames', frames))
        fields = shot.get('fields', {})
        cuts = fields.get('camera', {}).get('cuts', shot.get('cuts', ()))
        insert = profile = False
        if 'actors' in fields and not cuts:
            from .cast_direction import insert_target, reference_profile
            insert = bool(insert_target(fields.get('camera', {})))
            profile = len(payload.get('_cast_refs') or ()) == 1 and reference_profile(fields)
        if payload.get('size'):
            visual, tag, transcript = body.partition('<d>')
            if modes[i] and shot.get('camera_reset') and not payload.get('_context'):
                from . import director
                visual = director.text_reset(visual)
            body = orientation.strip_scaffold(visual) + (' ' if tag else '') + tag + transcript
        header, body = reference_header(payload, body, cuts=bool(cuts), insert=insert, profile=profile)
        header, body = locate_camera(header, body)
        description = timeline(body, cuts, frames, payload.get('_publish_fps', 24))
        silent = payload['audio'] == 'none'
        sound = 'N/A' if silent else audio_notes(shot.get('sound'), 'Low ambient sound follows the setting.', body)
        music = 'N/A' if silent else audio_notes(shot.get('music'), 'N/A', body)
        result.append(f'{header}{description}\n\noverall_soundscape: {sound}\n\nnon_diegetic_music: {music}')
        if props:
            bound = payload.get('_cast_refs') or ()
            result[-1] = prop_reference.inject(result[-1].removeprefix(BASE), props,
                len(payload.get('refs') or ()), people=len(bound) if not insert else None)
    payload['prompt'] = WINDOW.join(result)
    if pose:
        from . import pose_view
        pose_view.bind(payload, pose)
    orientation.prepare(payload)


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
            header, body = reference_header(dict(refs=['<Video 1>'], _handoff=kind, _context=True), body)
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
    rebound = WINDOW.join(result)
    if cue := orientation._CUE.search(prompt.partition('<d>')[0]):
        return orientation.orient_prompt(rebound, cue[0].split()[-1].rstrip('.').replace(':', 'x'))
    return rebound
