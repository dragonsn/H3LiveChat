"""Planner language policy and protocol-safe handling of visual descriptions."""

import logging
import re
import unicodedata

from .identity import PRIMARY, name_parts

GUIDE = """
HIGH PRIORITY OUTPUT RULE FOR EVERY MODE AND EVERY SHOT
All generation, visual and performance output fields MUST be written in English (printable ASCII English),
regardless of the user's language, who is speaking, or the language of quoted dialogue or instructions.
This includes all JSON descriptions of actions, action_name, role identity, persona, visual traits, world,
attributes, props, clothing, camera, focus, lighting, sound and all H3 prompt text. Understand Chinese
and other instructions in their original language, then translate these fields into English. Never copy
Chinese action text into action or action_name. Do not use <, > or | in descriptions.
Keep dialogue (reply, lines and spoken text) and localized UI in the requested language, including Chinese.
The sole exception in descriptions is the name at the start of role.identity. After the standard
English name always include the known Chinese name in parentheses in Chinese characters. Omit this
annotation when unknown. Never repeat it in visual, persona, scene, style or other descriptions.
Preserve exact evidence quotes, display names, lookup keys and IDs as input references.
"""

_UNSAFE = re.compile(r'[<>|\x00-\x1f\x7f-\x9f\ud800-\udfff]')
_NAME_PUNCTUATION = str.maketrans('\uff08\uff09\uff0c\uff1a', '(),:')
logger = logging.getLogger(__name__)


def clean(value):
    text = _UNSAFE.sub('', value)
    if not text.isprintable():
        text = ''.join(c for c in text if c.isprintable())
    return text.strip()


def _fold_accents(value):
    value = clean(unicodedata.normalize('NFKD', value))
    return ''.join(c for c in value if not unicodedata.combining(c))


def ascii_description(value):
    """Keep usable English fragments without joining words around a removed span."""
    value = clean(value)
    if value.isascii():
        return value
    value = _fold_accents(value)
    value = re.sub(r'[^\x20-\x7e]+', ' ', value)
    value = re.sub(r'\(\s*(?:Chinese name:\s*)?\)', '', value, flags=re.I)
    value = re.sub(r'\s+([,.;:])', r'\1', ' '.join(value.split()))
    value = re.sub(r'[,;]+(?=\s*[,;.])', '', value).strip(' ,;:')
    return value if any(c.isalnum() for c in value) else ''


def role_identity(value, warn=None, *, international_name=''):
    """Project the planner's international billing and normalize the optional annotation."""
    value = clean(value)
    primary = international_name.strip() if isinstance(international_name, str) else ''
    if len(primary) > 120 or not re.fullmatch(PRIMARY, primary):
        primary = ''
    if value.isascii() and not primary:
        return value
    value = value.translate(_NAME_PUNCTUATION)
    prefix, opening, suffix = value.partition('(')
    if opening and not prefix.isascii():
        value = _fold_accents(prefix) + ' (' + suffix
    base, native = name_parts(value)
    head, _, rest = value.partition(',')
    if primary and not native and not head.isascii():
        # A split response may put only the native name in the identity's name slot.
        # Never infer the annotation from a display label or the user's utterance.
        _, native = name_parts(f'{primary} ({head.strip()})')
    prose = rest if native else value
    if warn and not prose.isascii():
        warn('role.identity', value)
    head = primary or (base if native else ascii_description(head))
    if native:
        head = f'{head} ({native})'
    tail = ascii_description(rest)
    return f'{head}, {tail}' if head and tail else head


def reporter(revision, trace):
    """Report only the complete response, never the speculative first-shot copy."""
    seen = set()

    def warn(path, value):
        if path in seen:
            return
        seen.add(path)
        logger.warning('non_english_visual_warning revision=%s field=%s value=%r', revision, path, value[:80])
        if trace is not None:
            trace.mark('non_english_visual_warning', revision=revision, field=path)

    return warn


def descriptions(obj, prefix, keys, warn=None, *, ascii_only=False):
    """Clean protocol characters even on metadata that must never raise a visual warning."""
    if not isinstance(obj, dict):
        return
    for key in keys:
        value = obj.get(key)
        if isinstance(value, str):
            obj[key] = clean(value)
            if warn and not obj[key].isascii():
                warn(f'{prefix}.{key}', obj[key])
            if ascii_only and not obj[key].isascii():
                obj[key] = ascii_description(obj[key])


def shot(item, index, warn):
    """Leave speech, source quotes, exact lookup names and structural enums alone."""
    root = f'shots[{index}]'
    descriptions(item, root, ('action', 'action_name', 'camera', 'vehicle', 'sound', 'music', 'partner'), warn)
    descriptions(item.get('focus'), root + '.focus', ('target', 'rack_from'), warn)
    # Speaker bindings become prompt text only when a supporting line is actually staged.
    descriptions(item, root, ('spoken_by',))
    descriptions(item.get('speech'), root + '.speech', ('speaker', 'trigger'))
    for group, keys in (('changes', ('value',)), ('cuts', ('view',)), ('actor_outfits', ('value',)),
                        ('attributes', ('target', 'property', 'value'))):
        if isinstance(item.get(group), list):
            for j, entry in enumerate(item[group]):
                prefix = f'{root}.{group}[{j}]'
                descriptions(entry, prefix, keys, warn)
                if group == 'attributes':
                    descriptions(entry, prefix, ('previous',))
