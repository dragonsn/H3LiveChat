"""Bounded native H3 audio/video windows.

Tela 0.5.19's warmup schedule carries latent tails, then blends clean x0
overlaps before Euler ancestral adds fresh step noise. All windows are decoded
once, after the joint phase. The worker separately supplies the displayed
idle/held-state tail as the first-frame anchor for a new response.
"""
import hashlib, os
import re
from .utterance import bounded_text, sentences
from . import game_player, orientation, visual_language
from . import character_pack, director, dialogue, language, h3_prompt

WINDOW = 124
OVERLAP = 22
STRIDE = WINDOW - OVERLAP

# Delivery belongs to one shot. Keep the exact transcript inside <d>.
SONGS = {
    'sing': 'a tuneful pop song with a clear rising and falling melody and sustained vowels',
    'aria': 'a dramatic operatic aria in bel canto style, with soaring legato notes and resonant vibrato',
    'folk': 'a traditional Chinese folk song in a bright mountain singing style, with lilting ornamented notes and long glides',
}


def vocal_cue(shot, silent, speaker='person', *, structured=False, label=''):
    if silent:
        return ''
    hidden = game_player.hidden(shot.get('fields', {}))
    if hidden:
        label = 'An off-screen voice'
    speaker = label or f'The {speaker}'
    if structured:
        speaker += ' (S1)'
    style = shot.get('vocal', 'speech')
    code = shot.get('language', 'zh')
    if style == 'speech':
        spoken = 'Chinese' if code == 'zh' else language.SPOKEN[code]
        if shot.get('supporting_speaker'):
            extra = director.english(shot['supporting_speaker'])
            if hidden or shot.get('fields', {}).get('cast_focus'):
                return f'{extra} (S1) speaks in {spoken}:'
            return (f'The lead listens with closed lips. Only the supporting character, {extra}, '
                    f'speaks in {spoken} with a distinct voice:')
        cue = 'Articulate each word once, with a brief natural pause at punctuation. ' if shot.get('literal_line') else ''
        return cue + f'{speaker} speaks in {spoken}:'
    solo = 'Solo singing' if structured and shot.get('music') else 'Solo a cappella singing'
    singer = label or 'The singer'
    if shot.get('fields', {}).get('world'):
        return (f'{speaker} sings {SONGS[style]} within the scene. {solo}. '
                f"{singer} sings these lyrics in {language.SPOKEN[code] if code != 'zh' else 'Mandarin Chinese'}:")
    return (f'{speaker} sings {SONGS[style]}. {solo}, precise lip sync. '
            f"{singer} sings these lyrics in {language.SPOKEN[code] if code != 'zh' else 'Mandarin Chinese'}:")

def head_frames():
    from . import handoff
    if handoff.DWD:
        return WINDOW
    frames = int(os.getenv('H3_HEAD_FRAMES','100'))
    if frames not in (100,124):
        raise ValueError('H3_HEAD_FRAMES must be 100 or 124')
    return frames

def window_frames(shot, *, silent, multi):
    """Keep a full window for movement, silent pictures and multi-window plans."""
    if multi or silent or director.motion(shot) or shot['changed'] or director.lens.directed(shot):
        return WINDOW
    return head_frames()


def plan(text):
    original = text
    text, cut = bounded_text(text.strip(), 100)
    parts, buf = [], ''
    for sentence in sentences(text):
        # Never cut a sentence or a word to fit a window. Ask the LLM for
        # short complete sentences; discard an overlong sentence and its tail.
        if len(sentence) > 30:
            cut = True
            break
        if buf and len(buf) + len(sentence) > 30:
            parts.append(buf)
            buf = ''
        buf += sentence
        if len(buf) >= 20:
            parts.append(buf)
            buf = ''
    if buf: parts.append(buf)
    if len(parts) > 3: cut = True
    parts = parts[:3]
    kept = ''.join(parts)
    return {'texts': parts, 'text': kept, 'truncated': cut or kept != original.strip(),
            'frames': WINDOW + STRIDE * (len(parts)-1) if parts else 0}


def fit_reference(img, size):
    import cv2
    w, h = size
    ih, iw = img.shape[:2]
    if (iw, ih) == size:
        return img
    cw, ch = min(iw, max(1, round(ih*w/h))), min(ih, max(1, round(iw*h/w)))
    x, y = (iw-cw)//2, (ih-ch)//2
    return cv2.resize(img[y:y+ch, x:x+cw], size, interpolation=cv2.INTER_LINEAR)


def portrait_path(reference, size=None):
    from . import engine, media
    from pathlib import Path
    src = Path(reference)
    original = size is None
    size = size or engine.resolution
    dst = src.with_name(f'cover_{size[0]}x{size[1]}_{src.stem}.png')
    if dst.exists() and dst.stat().st_mtime >= src.stat().st_mtime:
        return dst
    img = media.read_image(src)
    if img is None or img.shape[1::-1] == size:
        return reference
    # Preserve full reference detail for the original portrait path.
    if original and size == (320, 512) and round(img.shape[0]*size[0]/size[1]) >= img.shape[1]:
        return reference
    media.write_png(dst, fit_reference(img, size))
    return dst

def request(texts, reference, visual='', persona='', seed=43, size=None, subject='person', directions=None, character=None, *, debug=None, continuing=False, defer_structure=False, allow_portrait=True):
    from . import engine, handoff
    if handoff.DWD and len(texts) != 1:
        raise ValueError('DWD 单遍每次只接受一个片段，请逐段提交')
    if not 1 <= len(texts) <= 3 or sum(map(len, texts)) > 100:
        raise ValueError('台词必须在 100 字、三个窗口以内')
    shots = directions or [{} for _ in texts]
    from . import role_cards
    if len(shots) != len(texts):
        raise ValueError('Each window needs one shot')
    character = role_cards.renderable(character, shots[0].get('fields'))
    shots = [dict(shot, fields=director.metadata_fields(shot['fields'])) if 'fields' in shot else shot
             for shot in shots]
    visual, persona = visual or '', persona or ''
    subject = subject or (character or {}).get('h3_subject') or 'character'
    silent = director.is_silent(shots[0], texts[0])
    if any(director.is_silent(s, t) != silent for s, t in zip(shots, texts)):
        raise ValueError('Separate silent and spoken windows')
    if silent and any(texts):
        raise ValueError('Silent shots cannot contain dialogue')
    effects = not silent and len(texts) == 1 and not texts[0] and shots[0].get('cutscene') is True
    if effects and not (shots[0].get('fields', {}).get('world') and shots[0].get('sound')):
        raise ValueError('Effects require a directed world shot')
    if not silent and not effects and any(not t.strip() or len(t) > dialogue.char_limit(s.get('language', 'zh'))
                          or '<' in t or '>' in t or '||' in t for t, s in zip(texts, shots)):
        raise ValueError('单段台词应为长度合适的纯文本')
    if '<d>' in visual+persona or '</d>' in visual+persona or '||' in visual+persona:
        raise ValueError('视觉提示词不能包含台词标签或分窗符')
    visual = visual_language.ascii_description(visual)
    persona = visual_language.ascii_description(persona)
    if subject not in ('person','woman','man','character'):raise ValueError('无效角色主体')
    speaker = 'character' if subject == 'character' else 'person'
    codes = [shot.get('language', 'zh') for shot in shots]
    if any(code not in language.TAGS for code in codes):
        raise ValueError('Unknown speech language')
    voice = None
    if not engine.REF2VA and any(s.get('reference_mode') == 'identity_voice' for s in shots):
        raise ValueError('Voice references require H3_REF_MODE=ref2va')
    if any(game_player.hidden(s.get('fields', {})) for s in shots):
        allow_portrait = False
    pack = (character or {}).get('ref') if allow_portrait else None
    if pack:
        # Preserve installed pack identity and allow the temporary slot to be explicitly omitted.
        # A cut invalidates only the scene parent.
        cid = character['id']
        reference = character_pack.portrait_ref(character)
        if character.get('temporary') and shots[0].get('reference_mode') == 'none':
            reference = None
        if character_pack.has_voice(character) and not silent and not effects and not shots[0].get('supporting_speaker'):
            voice = f'pack:{cid}/voice.wav'
    if any(s.get('fields', {}).get('world') for s in shots):
        if not pack:
            reference = None
        visual = persona = ''
    size = size or engine.size()
    structured = bool(pack) or h3_prompt.enabled(debug) or (engine.REF2VA and bool(shots[0].get('fields', {}).get('actors')))
    prompts=[]
    for i,t in enumerate(texts):
        shot=shots[i]
        fields=shot.get('fields',{})
        if reference:
            subject_text=f'The {speaker} in <Picture 1>.'
        else:
            subject_text='One lead.' if shot.get('supporting_speaker') else f'One {subject}.'
        sound = ''
        if shot.get('cutscene') and not silent and not structured:
            sound = 'Sound: ' + director.english(shot['sound']).rstrip(' .') + '.'
            if effects:
                sound += ' Only ambience and synchronized effects, no speech.'
        projected = shot
        cam = fields.get('camera', {})
        if structured and cam.get('cuts'):
            budget = min(shot.get('entry_frames', WINDOW), STRIDE if i else WINDOW)
            if not any(h3_prompt.valid_time(c['at_ms'], 0, budget, 24) for c in cam['cuts']):
                projected = dict(shot, fields=director.lens.settled(fields))
        scene = director.screen_direction(projected, character, continuing=continuing or i > 0,
                                          subject=subject_text, structured=structured, supplements=(visual, persona))
        # Realism and fluid motion are defaults, including for a catalogue
        # portrait. They can contradict explicit styles or impossible action.
        owned = fields.get('user_fields', ())
        if (director.holds_still(shot)
                or fields.get('attributes') or 'action' in shot.get('explicit_fields', ())
                or any(k in owned for k in ('style', 'pose', 'active_action'))):
            finish = 'Unobstructed picture.'
        elif fields.get('world') or fields.get('style'):
            finish = 'Fluid motion, unobstructed picture.'
        else:
            finish = 'Clean live-action footage, natural realistic movement, unobstructed picture.'
        reaction = ''
        if not (silent or effects or game_player.hidden(fields) or (character or {}).get('temporary') or (character or {}).get('photo')):
            reaction = dialogue.expression_cue(shot.get('expression'), (character or {}).get('expression_tier'))
        description = ' '.join(filter(None, (scene, reaction, finish)))
        voice_cue = vocal_cue(shot, silent or effects, speaker, structured=structured,
                              label=director.actor_label(shot, character))
        description = ' '.join(filter(None, (description, sound, voice_cue)))
        prompts.append(description if silent or effects else description+f' <d>[{language.TAGS[codes[i]]}] {t}</d>')
    payload = {'prompt': ' || '.join(prompts), 'refs': [str(reference)] if reference else [],
               'audio': 'none' if silent else 'generate', 'size': size, 'frames': WINDOW+STRIDE*(len(texts)-1),
               'seed': seed, **engine.generation_options(debug)}
    if voice:
        payload['ref_audio'] = voice
    if allow_portrait:
        character_pack.bind_cast(payload, character, shots[0], speaking=not silent and not effects)
    if len(texts)>1:
        payload.update(window_frames=WINDOW, window_overlap=OVERLAP, window_blend='warmup:2:22')
    if not defer_structure:
        h3_prompt.compose(payload, shots, debug)
    elif not structured and not game_player.occupied(shots[0].get('fields', {})):
        orientation.prepare(payload)
    validate(payload, texts, codes, effects=effects)
    return engine.resolve_spark(payload)

def validate(payload, texts, codes=None, *, effects=False):
    silent = not any(texts)
    if effects and (not silent or len(texts) != 1):
        raise ValueError('Effects-only windows cannot contain dialogue')
    if payload.get('audio') != ('none' if silent and not effects else 'generate') or 'audio_file' in payload:
        raise ValueError('此链路只允许 H3 原生生成音频')
    character_pack.check_references(payload)
    if 'first_frame' in payload or 'last_frame' in payload:
        raise ValueError('潜空间续写禁止像素首尾锚点')
    actual = re.findall(r'<d>\[([A-Za-z]+)\] (.*?)</d>', payload['prompt'], re.S)
    expected = [] if silent else texts
    if (any(tag not in language.TAGS.values() for tag, _ in actual)
            or codes is not None and not silent and [language.TAGS[c] for c in codes] != [tag for tag, _ in actual]
            or [line for _, line in actual] != expected
            or any(payload['prompt'].count(tag) != len(expected) for tag in ('<d>', '</d>'))):
        raise ValueError('回复文本与 H3 <d> 台词不一致')
    frames = payload['frames']
    # Tela rounds an explicit single 100-frame request up to its native grid.
    short_head = frames == 100 and len(texts)==1 and 'window_frames' not in payload
    if (not short_head and (frames-5)%17) or frames/24 > 15:
        raise ValueError('帧数或 15 秒预算无效')
    return hashlib.sha256(''.join(texts).encode()).hexdigest()
