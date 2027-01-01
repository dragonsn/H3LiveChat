"""Character references. Neither paths nor reference bytes enter the plan."""
from collections import Counter
from dataclasses import dataclass
from functools import cached_property, lru_cache
import base64
from datetime import datetime
import hashlib
import io
import json
import logging
import math
import os
from pathlib import Path
import re
import stat
import unicodedata
import wave

from . import config, dialogue, language

ROOT = Path(__file__).resolve().parents[1] / 'characters/custom'
logger = logging.getLogger(__name__)
MAX_PACKS = 16
MAX_KNOWLEDGE = 256 * 1024
MAX_CAST_CHARS = 6000
RATE = 16000
# Conservative import screen, calibrated on the local two-voice fixtures.
MIN_SPEAKER_COSINE = .62


def normalized(text):
    return ' '.join(unicodedata.normalize('NFKC', text).casefold().split())


def names(actor):
    return (actor['id'], actor['name'], actor['prompt_name'], *actor.get('aliases', ()))


def labels(actor):
    display = actor.get('name') or actor.get('prompt_name') or actor['id']
    return {normalized(n) for n in (actor['id'], display, display.split('\u00b7')[0],
                                    actor.get('prompt_name'), *(actor.get('aliases') or ())) if n and n.strip()}


def cast_entry(actor):
    # Include enough for the director to choose an unanticipated role on this pass.
    from . import role_cards
    actor = role_cards.renderable(actor)
    return dict(name=actor['name'], prompt_name=actor['prompt_name'], aliases=actor.get('aliases') or [],
                default_language=actor.get('default_language'), reference_mode=actor['reference_mode'],
                persona=actor['persona'][:80], speech_style=(actor.get('speech_style') or '')[:80],
                bio_summary=(actor.get('bio_summary') or '')[:80])


# Match a whole imperative, never a substring in a question, quote or negation.
_SWITCH = re.compile(
    r'(?:(?:please )?(?:switch to|become|talk to|chat with) (.+?)|'
    r'(?:\u8bf7\s*)?(?:(?:\u628a|\u5c06)?\s*\u4e3b\u89d2\s*)?'
    r'(?:\u5207\u6362\u5230|\u5207\u6362\u6210|\u6362\u6210|\u6362\u4e3a)\s*(.+?)|'
    r'(?:\u8bf7\s*)?\u8ddf\s*(.+?)\s*\u804a(?:\u5929)?)'
    r'(?:[!.\u3002]*|[,;]\s*.+)')


def switch_name(message):
    match = _SWITCH.fullmatch(normalized(message))
    if match:
        return next(s.strip() for s in match.groups() if s)


def match_switch(message, catalog):
    target = switch_name(message)
    if target:
        matches = [cid for cid, actor in catalog.items() if target in labels(actor)]
        if len(matches) > 1:
            from .cast import CommandError
            raise CommandError('ambiguous_actor', name=target)
        if matches:
            return matches[0]


def terms(text):
    words = Counter()
    for token in re.findall(r'[\u3400-\u9fff]+|[^\W_\u3400-\u9fff]+', normalized(text)):
        if '\u3400' <= token[0] <= '\u9fff':
            words.update(token[i:i+2] for i in range(len(token)-1))
        elif len(token) > 2 and token not in {
                'the', 'this', 'that', 'what', 'when', 'where', 'who', 'why', 'how',
                'did', 'are', 'was', 'you', 'your', 'with', 'about', 'tell', 'and', 'for'}:
            words[token] += 1
    return words


@lru_cache(maxsize=64)
def chunks(path, mtime_ns, size):
    text = path.read_text(encoding='utf-8-sig')
    result = []
    heading = ''
    for paragraph in re.split(r'\n\s*\n|(?=^#{1,6} )', text, flags=re.M):
        paragraph = paragraph.strip()
        if paragraph.startswith('#'):
            heading, _, paragraph = paragraph.partition('\n')
            heading = heading[:120] + '\n'
        step = 800 - len(heading)
        for i in range(0, len(paragraph), step):
            part = heading + paragraph[i:i+step]
            counts = terms(part)
            if counts:
                result.append((part, counts, counts.total()))
    return tuple(result)


def retrieve(actor, message, recent):
    """BM25 for the latest message. History breaks ties without reviving stale topics."""
    docs = actor['knowledge']
    if not docs:
        return ''
    df, average = actor['index']
    weights = {t: math.log1p((len(docs) - df[t] + .5) / (df[t] + .5))
               for t in terms(message) if t in df}
    history = terms(' '.join(row.get('content', '')[-300:] for row in recent[-4:])).keys()
    ranked = []
    for part, counts, length in docs:
        norm = 1.2 * (.25 + .75 * length / average)
        score = sum(idf * counts[t] * 2.2 / (counts[t] + norm) for t, idf in weights.items() if t in counts)
        if score:
            ranked.append((score, len(history & counts.keys()), part))
    ranked.sort(key=lambda row: (-row[0], -row[1]))
    return '\n\n'.join(row[2] for row in ranked[:3])[:1200]


@lru_cache(maxsize=1)
def speaker_model():
    import onnxruntime as ort
    path = Path(os.getenv('H3_SPEAKER_EMBEDDING') or ROOT.parents[1]/'runtime/models/campplus.onnx')
    if not path.is_file():
        raise ValueError('Set H3_SPEAKER_EMBEDDING to a local CAM++ campplus.onnx for speaker validation')
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    return ort.InferenceSession(str(path), opts, providers=['CPUExecutionProvider'])


def speaker_features(samples):
    """CAM++ input: 80 mean-centered log mel bins, 25 ms frames, 10 ms hop."""
    import numpy as np
    frames = np.lib.stride_tricks.sliding_window_view(samples, 400)[::160]
    frames = frames - frames.mean(axis=1, keepdims=True)
    frames -= .97 * np.pad(frames, ((0, 0), (1, 0)), mode='edge')[:, :-1]
    power = abs(np.fft.rfft(frames * np.hanning(400)**.85, n=512))**2
    bins = np.log1p(np.fft.rfftfreq(512, 1/RATE) / 700)
    edges = np.linspace(np.log1p(20/700), bins[-1], 82)
    filters = np.maximum(0, 1 - abs(bins[:, None] - edges[1:-1]) / (edges[1] - edges[0]))
    features = np.log(np.maximum(power @ filters, np.finfo(np.float32).eps))
    return (features - features.mean(axis=0)).astype('float32')


def speaker_similarity(samples):
    """Compare overlapping two-second speech windows, including both ends."""
    import numpy as np
    from .audio_input import SpeechDetector
    speech = np.asarray(SpeechDetector().feed(samples)) >= .5
    voiced = samples[:speech.size*512].reshape(-1, 512)[speech].ravel()
    if len(voiced) < 3 * RATE:
        raise ValueError('voice_ref needs at least three seconds of detected speech')
    model = speaker_model()
    windows = np.lib.stride_tricks.sliding_window_view(voiced, RATE*2)
    offsets = np.linspace(0, len(windows)-1, int(np.ceil(len(voiced)/RATE))-1, dtype=int)
    batch = np.stack([speaker_features(windows[i]) for i in offsets])
    vectors = model.run(None, {model.get_inputs()[0].name: batch})[0]
    vectors /= np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)
    return float((vectors @ vectors.T).min())


def check_voice(data):
    import numpy as np
    with wave.open(io.BytesIO(data), 'rb') as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, RATE):
            raise ValueError('voice_ref must be mono 16-bit 16 kHz PCM WAV. Run character_pack.py')
        n = wav.getnframes()
        if not 5 * RATE <= n <= 30 * RATE:
            raise ValueError('voice_ref must be 5 to 30 seconds')
        pcm = wav.readframes(n)
    if len(pcm) != n * 2:
        raise ValueError('Truncated voice_ref WAV')
    samples = np.frombuffer(pcm, '<i2').astype('float32') / 32768
    if np.max(np.abs(samples)) < .001:
        raise ValueError('Empty or silent voice_ref')
    similarity = speaker_similarity(samples)
    if not np.isfinite(similarity) or similarity < MIN_SPEAKER_COSINE:
        raise ValueError(f'Expected one speaker in voice_ref, inconsistent voice windows ({similarity:.2f})')


def local(folder, value):
    if not isinstance(value, str) or not value.strip() or ':' in value or Path(value).anchor:
        raise ValueError(f'Expected pack-relative path, got {value!r}')
    path = (folder / value).resolve()
    if not path.is_relative_to(folder.resolve()) or '..' in Path(value).parts:
        raise ValueError(f'Path escapes pack: {value}')
    return path


def read_profile(folder):
    path = local(folder, 'profile.json')
    if path.stat().st_size > 32768:
        raise ValueError('Oversized profile.json')
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict):
        raise ValueError('Expected profile object')
    return data


@dataclass(frozen=True)
class References:
    portrait: bytes
    voice: bytes
    extra_images: tuple[bytes, ...] = ()
    stack: bytes | None = None
    refmod_available: bool = True

    @cached_property
    def refmod_hashes(self):
        inputs = dict(portrait=hashlib.sha256(self.portrait).hexdigest(),
                      voice=hashlib.sha256(self.voice).hexdigest())
        if self.extra_images:
            inputs['extra_images'] = [hashlib.sha256(data).hexdigest() for data in self.extra_images]
        if self.stack:
            inputs['stack'] = hashlib.sha256(self.stack).hexdigest()
        return inputs

    @cached_property
    def portrait_uri(self):
        return 'data:image/png;base64,' + base64.b64encode(self.portrait).decode()

    @cached_property
    def voice_uri(self):
        if not self.voice:
            raise ValueError('No voice reference for this character')
        return 'data:audio/wav;base64,' + base64.b64encode(self.voice).decode()


def portrait_ref(actor):
    version = actor['portrait_hash'] + '/' if actor.get('temporary') else ''
    return f"pack:{actor['id']}/{version}portrait.png"


def has_voice(actor):
    # A prompt-only cast may declare identity_voice with a reference flag.
    # For a loaded pack the actual sample always takes precedence.
    ref = actor.get('ref')
    if ref is True:
        return actor.get('reference_mode') == 'identity_voice'
    if actor.get('photo'):
        return bool(ref.voice_hash)
    return bool(ref and ref.voice)


def portrait_id(payload):
    refs = payload.get('refs') or []
    if len(refs) == 1 or (refs and payload.get('_cast_refs')):
        match = re.fullmatch(r'pack:([a-z0-9_-]+)/(?:[a-f0-9]{64}/)?portrait.png', str(refs[0]))
        if match:
            return match[1]


@dataclass(frozen=True)
class CastReferences:
    """Separate subjects use raw portraits, never a multi-view stack of one subject."""
    portraits: tuple[References, ...]
    voice: References | None


def cast_bindings(character, shot, *, speaking=False):
    """Resolve a single speaker from the same set as the visible portraits."""
    from . import cast, cast_direction, engine
    fields = shot.get('fields', {})
    if not engine.REF2VA or not character or 'actors' not in fields:
        return None, None
    visible = cast_direction.visible(character, fields)
    bound = {slot: a for slot, a in visible.items() if a.get('ref') and not (
        a.get('temporary') and shot.get('reference_mode') == 'none')}
    if speaking:
        partner = shot.get('supporting_speaker')
        for key, actor in bound.items():
            if partner:
                matches = actor is not character and (cast.slot_id(partner) == key or
                                                       normalized(partner) in cast.labels(actor))
            else:
                matches = actor is character
            if matches and has_voice(actor):
                return bound, actor
    return bound, None


def bind_cast(payload, character, shot, *, speaking=False):
    """Only locally resolved actors may become pictures or the sole speaker."""
    bound, speaker = cast_bindings(character, shot, speaking=speaking)
    if bound is None:
        return
    payload.pop('ref_audio', None)
    payload['refs'] = [portrait_ref(a) for a in bound.values()]
    if bound:
        payload['_cast_refs'] = [dict(slot=k, id=a['id']) for k, a in bound.items()]
    if speaker:
        payload['ref_audio'] = f"pack:{speaker['id']}/voice.wav"


def _cast_references(payload):
    from . import cast, director, engine
    bindings = payload['_cast_refs']
    refs = payload.get('refs', [])
    if (not engine.REF2VA or not isinstance(bindings, list) or not 1 <= len(bindings) <= 4
            or len(refs) != len(bindings) or 'audio_file' in payload):
        raise ValueError('Invalid cast references')
    slots, ids, packs = set(), set(), []
    voice = None
    for row, uri in zip(bindings, refs):
        if not isinstance(row, dict) or set(row) != {'slot', 'id'}:
            raise ValueError('Invalid cast binding')
        cid, slot = row['id'], row['slot']
        actor = director.active_catalog().get(cid, {})
        if (slot not in (*cast.SLOTS, 'lead') or cid in ids or slot in slots or not actor.get('ref')
                or uri != portrait_ref(actor) or (slot != 'lead' and cast.subject(actor) != cast.SUBJECT[slot[0]])):
            raise ValueError('Missing, duplicated or changed cast portrait')
        slots.add(slot)
        ids.add(cid)
        pack = actor['ref'].load() if actor.get('photo') else actor['ref']
        packs.append(pack)
        if payload.get('ref_audio') == f'pack:{cid}/voice.wav' and has_voice(actor):
            voice = pack
    if 'ref_audio' in payload and (voice is None or payload.get('audio') != 'generate'):
        raise ValueError('Expected one active speaker with a matching portrait and voice')
    return CastReferences(tuple(packs), voice)


def check_references(payload):
    from . import engine
    if 'refmod' in payload:
        raise ValueError('RefMod is selected only during wire preparation')
    if '_cast_refs' in payload:
        return _cast_references(payload)
    cid = portrait_id(payload)
    if not cid and any(str(ref).startswith('pack:') for ref in payload.get('refs') or ()):
        raise ValueError('Invalid character portrait reference')
    if any(str(r)[:10].lower() == 'data:audio' or str(r)[-4:].lower() == '.wav'
           for r in payload.get('refs') or ()):
        raise ValueError('Use a validated character voice reference')
    if 'ref_audio' in payload and (
            not cid or payload['ref_audio'] != f'pack:{cid}/voice.wav'
            or payload.get('audio') != 'generate' or 'audio_file' in payload):
        raise ValueError('Timbre requires the matching portrait and generated audio')
    if cid:
        from . import director
        actor = director.active_catalog().get(cid, {})
        refs = actor.get('ref')
        if not engine.REF2VA or not refs:
            raise ValueError('A loaded Ref2VA character is required')
        if payload['refs'][0] != portrait_ref(actor):
            raise ValueError('Portrait reference changed')
        if 'ref_audio' in payload and not has_voice(actor):
            raise ValueError('No voice reference for this character')
        if 'audio_file' in payload:
            raise ValueError('Forced audio cannot replace a character reference')
        return refs.load() if actor.get('photo') else refs


def pack_references(folder, data, portrait, voice):
    """Snapshot optional inputs at startup. Never use a partial set."""
    from PIL import Image
    from . import refmod
    try:
        if 'full_reference' in data:
            spec = data['full_reference']
            if 'reference_images' in data or not isinstance(spec, dict):
                raise ValueError('Expected one RefMod source')
            path = local(folder, spec.get('file'))
            if path.suffix.lower() != '.safetensors' or path.stat().st_size > refmod.MAX_BYTES:
                raise ValueError('Invalid stack file')
            stack = path.read_bytes()
            if hashlib.sha256(stack).hexdigest() != spec.get('sha256'):
                raise ValueError('Full Reference checksum mismatch')
            refmod.validate(stack, None, False, stack=True)
            return References(portrait, voice, stack=stack)
        if 'reference_images' not in data:
            return References(portrait, voice)
        paths = data['reference_images']
        if not isinstance(paths, list) or not 1 <= len(paths) < refmod.MAX_IMAGES:
            raise ValueError('Invalid additional picture count')
        images = []
        seen = {portrait}
        for value in paths:
            path = local(folder, value)
            if path.stat().st_size > 12 * 1024 * 1024:
                raise ValueError('Oversized reference image')
            raw = path.read_bytes()
            with Image.open(io.BytesIO(raw)) as image:
                if (image.format not in ('PNG', 'JPEG') or getattr(image, 'n_frames', 1) != 1
                        or image.width * image.height > 4096**2 or raw in seen):
                    raise ValueError('Expected a distinct still image')
                image.load()
            seen.add(raw)
            images.append(raw)
        return References(portrait, voice, tuple(images))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError,
            OverflowError, SyntaxError, Image.DecompressionBombError):
        logger.warning('Invalid optional reference set for %s. Using raw portrait.', folder.name)
        return References(portrait, voice, refmod_available=False)


def _profile(folder, fields):
    """Read the textual identity without opening a portrait, voice or knowledge file."""
    data = read_profile(folder)
    cid = folder.name
    if (data.get('id') != cid or not re.fullmatch('[a-z0-9-]{1,48}', cid)
            or cid in ('guest', 'keep') or cid.startswith('guest-')):
        raise ValueError('Invalid, mismatched or reserved character id')

    def string(value, key, limit, english=False):
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValueError(f'{key} requires 1 to {limit} characters')
        if english and (not value.isascii() or not value.isprintable() or set(value) & set('<>|')):
            raise ValueError(f'{key} requires printable ASCII English without < > |')
        return value.strip()

    from . import director_names, role_cards
    # Descriptors are optional. File paths, reference bindings and protocol syntax stay strict.
    def description(key, fallback):
        value = data.get(key)
        return fallback if value is None or isinstance(value, str) and not value.strip() else value

    aliases = data.get('aliases')
    if aliases is None:
        aliases = []
    if not isinstance(aliases, list) or len(aliases) > 10:
        raise ValueError('aliases must be a list of up to ten names')
    aliases = [string(a, 'alias', 60) for a in aliases]
    style = data.get('speech_style')
    if isinstance(style, list):
        style = '\n'.join(string(line, 'speech_style', 400) for line in style if role_cards.text(line))
    initial = data.get('initial_fields')
    if initial is None:
        initial = {}
    if not isinstance(initial, dict) or not initial.keys() <= set(fields):
        raise ValueError('Unknown initial_fields entry')
    initial = {k: string(v, k, 220, True) for k, v in initial.items() if v is not None and not (isinstance(v, str) and not v.strip())}
    if data.get('default_language') and (not isinstance(data['default_language'], str)
                                         or data['default_language'] not in language.PROFILES):
        raise ValueError('Unsupported default_language')
    subject = data.get('h3_subject') or 'character'
    if subject not in ('man', 'woman', 'character'):
        raise ValueError('Invalid h3_subject')
    if data.get('reference_mode', 'identity_voice') != 'identity_voice':
        raise ValueError('Custom packs require identity_voice')
    tier = data.get('expression_tier', 'natural')
    if tier not in dialogue.EXPRESSION_TIERS:
        raise ValueError('Invalid expression_tier')
    name = string(description('name', description('prompt_name', cid)), 'name', 60)
    prompt_name = string(description('prompt_name', name if name.isascii() else cid), 'prompt_name', 60, True)
    actor = dict(id=cid, name=name, aliases=aliases, prompt_name=prompt_name,
                 expression_tier=tier,
                 persona=string(description('persona', director_names.persona(name)), 'persona', 600),
                 speech_style=string(style, 'speech_style', 400) if role_cards.text(style) else '',
                 bio_summary=string(description('bio_summary', name), 'bio_summary', 600),
                 default_language=data.get('default_language') or None, h3_subject=subject,
                 reference_mode='identity_voice', initial_fields=initial, audio_mode='generate')
    actor['prompt_identity'] = string(description('prompt_identity', prompt_name), 'prompt_identity', 240, True)
    actor['visual'] = string(description('visual', role_cards.NEUTRAL), 'visual', 300, True)
    return data, actor


def load_pack(folder, fields, *, voice=None):
    from PIL import Image
    data, actor = _profile(folder, fields)
    image = local(folder, data.get('image'))
    if image.stat().st_size > 12 * 1024 * 1024:
        raise ValueError('Portrait exceeds 12 MiB')
    portrait_bytes = image.read_bytes()
    with Image.open(io.BytesIO(portrait_bytes)) as portrait:
        if portrait.format != 'PNG' or portrait.n_frames != 1 or portrait.width * portrait.height > 4096**2:
            raise ValueError('Expected a single PNG portrait up to 16 megapixels')
        portrait.load()
    audio = local(folder, data.get('voice_ref'))
    if audio.suffix.lower() != '.wav' or audio == image:
        raise ValueError('Expected a separate WAV voice_ref')
    if voice is None:
        if audio.stat().st_size > 1024 * 1024:
            raise ValueError('Oversized voice_ref. Run character_pack.py')
        voice = audio.read_bytes()
    check_voice(voice)
    actor['ref'] = pack_references(folder, data, portrait_bytes, voice)
    actor['portrait_hash'] = hashlib.sha256(portrait_bytes).hexdigest()
    knowledge = []
    total = 0
    for path in sorted(local(folder, 'knowledge').glob('*')):
        if path.suffix.lower() not in ('.txt', '.md'):
            continue
        doc = local(folder, str(path.relative_to(folder.resolve())))
        stat = doc.stat()
        total += stat.st_size
        if total > MAX_KNOWLEDGE:
            raise ValueError('Knowledge exceeds 256 KiB')
        knowledge.extend(chunks(doc, stat.st_mtime_ns, stat.st_size))
    actor['knowledge'] = tuple(knowledge)
    if knowledge:
        actor['index'] = (Counter(t for _, counts, _ in knowledge for t in counts),
                          sum(n for _, _, n in knowledge) / len(knowledge))
    return actor


def configured_paths():
    entries = []
    for entry in os.getenv('H3_CHARACTER_PATHS', '').split(os.pathsep):
        entry = entry.strip()
        if len(entry) >= 2 and entry[0] == entry[-1] and entry[0] in ('"', "'"):
            entry = entry[1:-1].strip()
        if entry:
            entries.append(Path(entry))
    return entries or [ROOT]


def visible_directory(path):
    if path.name.startswith('.'):
        return False
    info = path.stat()
    return (stat.S_ISDIR(info.st_mode)
            and not getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_HIDDEN)


def discover(entries, warn):
    seen = set()
    for entry in entries:
        root = entry
        try:
            root = (config.ROOT / entry.expanduser()).resolve(strict=True)
            if not visible_directory(root):
                warn(f'Skipping hidden or non-directory character path {root}')
                continue
            standalone = (root / 'profile.json').is_file()
            folders = [root] if standalone else sorted(root.iterdir())
        except (OSError, RuntimeError, ValueError) as exc:
            warn(f'Cannot scan character path {root}: {exc}')
            continue
        for folder in folders:
            try:
                if not standalone and (not visible_directory(folder) or not (folder / 'profile.json').is_file()):
                    continue
                resolved = folder.resolve(strict=True)
            except (OSError, RuntimeError, ValueError) as exc:
                warn(f'Cannot inspect character directory {folder}: {exc}')
                continue
            if not resolved.is_relative_to(root):
                raise ValueError(f'Invalid character pack {folder}: directory escapes root')
            if resolved not in seen:
                seen.add(resolved)
                yield resolved


def text_profiles(fields):
    """Allow FL casting on a text-only installation. Keep alias collisions for lookup."""
    actors = []
    try:
        for folder in discover(configured_paths(), logger.warning):
            try:
                _, actor = _profile(folder, fields)
            except (OSError, ValueError):
                continue
            actor['reference_mode'] = 'text'
            actors.append(actor)
    except (OSError, ValueError):
        return ()
    return tuple(actors)


def scan(root, catalog, fields, *, warn=logger.warning):
    """An explicit root isolates one scan. Web passes None for startup configuration."""
    entries = configured_paths() if root is None else [root]
    result = {}
    origins = {}
    cast = {}
    # A cross-library display name collision is resolved by explicit ID at
    # selection time. A duplicate ID cannot represent two persisted actors.
    used = set()
    for folder in discover(entries, warn):
        try:
            if len(result) >= MAX_PACKS:
                raise ValueError('Invalid directory or more than 16 custom packs')
            actor = load_pack(folder, fields)
            cid = actor['id']
            if cid in catalog:
                raise ValueError(f'Duplicate character id {cid} in public and custom catalogues')
            if cid in origins:
                raise ValueError(f'Duplicate character id {cid}: {origins[cid]} and {folder}')
            cast[cid] = cast_entry(actor)
            if len(json.dumps(cast, ensure_ascii=False)) > MAX_CAST_CHARS:
                raise ValueError('Custom cast exceeds the 6000-character director budget')
            labels = set(map(normalized, names(actor)))
            if labels & used:
                raise ValueError(f'Duplicate name, id or alias: {sorted(labels & used)}')
            used.update(labels)
            origins[cid] = folder
            result[cid] = actor
        except PermissionError as exc:
            warn(f'Cannot read character pack {folder}: {exc}')
        except (OSError, ValueError, EOFError, wave.Error, RuntimeError) as exc:
            raise ValueError(f'Invalid character pack {folder.name} ({folder}): {exc}') from exc
    if not result and root is None and entries != [ROOT]:
        raise ValueError('No readable character packs in ' + os.pathsep.join(map(str, entries)))
    return result


def startup_scan(catalog, fields):
    """Web stderr lives under /media. Keep path details outside that tree."""
    issues = []
    try:
        actors = scan(None, catalog, fields, warn=issues.append)
    except Exception as exc:
        issues.append(f'Reference character validation failed: {exc}')
        actors = {}
    if issues:
        path = config.ROOT / 'diagnostics/character-scan.log'
        try:
            path.parent.mkdir(exist_ok=True)
            path.write_text(datetime.now().isoformat() + '\n' + '\n'.join(issues) + '\n', encoding='utf-8')
        except OSError:
            logger.error('Cannot save private character scan diagnostics')
        else:
            logger.warning('Private character scan reported issues. See diagnostics/character-scan.log')
    return actors
