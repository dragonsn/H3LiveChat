"""Planner language policy and protocol-safe handling of visual descriptions."""

import logging
import re

GUIDE = """
HIGH PRIORITY OUTPUT RULE FOR EVERY MODE AND EVERY SHOT
All generation, visual and performance output fields MUST be written in English (printable ASCII English),
regardless of the user's language, who is speaking, or the language of quoted dialogue or instructions.
This includes all JSON descriptions of actions, action_name, role identity, visual traits, world,
attributes, props, clothing, camera, focus, lighting, sound and all H3 prompt text. Understand Chinese
and other instructions in their original language, then translate these fields into English. Never copy
Chinese action text into action or action_name. Do not use <, > or | in descriptions.
Keep dialogue (reply, lines and spoken text) and localized UI in the requested language, including Chinese.
The behavioral instruction role.persona may use the user's language. It is not an H3 description.
Preserve exact evidence quotes, display names, lookup keys and IDs as input references.
"""

_UNSAFE = re.compile(r'[<>|\x00-\x1f\x7f-\x9f\ud800-\udfff]')
logger = logging.getLogger(__name__)


def clean(value):
    text = _UNSAFE.sub('', value)
    if not text.isprintable():
        text = ''.join(c for c in text if c.isprintable())
    return text.strip()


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


def descriptions(obj, prefix, keys, warn=None):
    """Clean protocol characters even on metadata that must never raise a visual warning."""
    if not isinstance(obj, dict):
        return
    for key in keys:
        value = obj.get(key)
        if isinstance(value, str):
            obj[key] = clean(value)
            if warn and not obj[key].isascii():
                warn(f'{prefix}.{key}', obj[key])


def shot(item, index, warn):
    """Leave speech, source quotes, exact lookup names and structural enums alone."""
    root = f'shots[{index}]'
    descriptions(item, root, ('action', 'action_name', 'camera', 'sound', 'music', 'partner'), warn)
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
