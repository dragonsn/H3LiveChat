"""Ground the speaking self before dialogue generation and check assignment replies."""
import logging
import re

from . import character_pack, director_names, language


def card(actor, fields=None):
    fields = fields or {}
    name = fields.get('name') or actor.get('name') or actor.get('prompt_name') or 'The lead'
    persona = actor.get('persona') or director_names.persona(name)
    if actor.get('text_name') or actor['id'].startswith('guest-'):
        concept = director_names.persona(name)
        if concept not in persona:
            persona = concept + ' ' + persona
    return dict(name=name, identity=fields.get('identity') or actor.get('prompt_identity') or name,
                persona=persona, appearance=fields.get('appearance') or fields.get('visual')
                or actor.get('visual') or actor.get('prompt_identity') or name)


def same_person(actor, name):
    labels = {character_pack.normalized(label) for label in director_names.aliases(name)}
    return actor and any(character_pack.normalized(actor.get(key, '')) in labels
                         for key in ('name', 'prompt_name', 'text_name') if actor.get(key))


def check(data, actor, attempt, revision, trace):
    """Never expose rejected words to streaming, fallback, synthesized dialogue or history."""
    if not isinstance(data, dict) or not isinstance(data.get('shots'), list):
        return
    names = set(character_pack.names(actor))
    names.update(director_names.aliases(actor['name']))
    aliases = '|'.join(re.escape(n) for n in names if n)
    vocative = re.compile(
        rf'(?:^|[,!.?\u3002\uff01\uff1f\uff0c]|\b(?:hey|welcome|hello|hi)\b)\s*["\u201c]*(?:{aliases})\s*'
        r'(?:[,!:\uff0c\uff01\uff1a\u3001]|\u4f60|\u60a8|\byou\b|\u6765\u5230|\u4ed6|\u5979)', re.I)
    first = re.compile(r"\b(?:I|me|my)\b|[\u6211\u79c1\u50d5\u4ffa]|\u3067\u3059|\ub098\ub294|\uc800\ub294|\uc785\ub2c8\ub2e4", re.I)
    denial = re.compile(rf"(?:I(?:'m| am) not |I am no |\u6211\u4e0d\u662f)(?:{aliases})", re.I)
    lines = []
    bad = False
    for shot in data['shots']:
        if not isinstance(shot, dict):
            continue
        reply = shot.get('reply')
        if isinstance(reply, list) and all(isinstance(x, str) for x in reply):
            reply = language.join(reply)
        if isinstance(reply, str) and reply.strip():
            lines.append(reply.strip())
        if shot.get('speech'):
            bad = True
    decision = data.get('language')
    if not isinstance(decision, dict):
        return
    target = decision.get('target')
    locale = language.LOCALES.get(target) if isinstance(target, str) else None
    if lines:
        bad |= any(vocative.search(line) or denial.search(line) for line in lines)
        if locale in ('zh', 'en', 'ja', 'ko'):
            bad |= not first.search(lines[0])
    if not bad:
        return
    reason = 'Wrong speaker: the lead is YOU. Respond in first person as self_card, never greet or address yourself.'
    logging.getLogger(__name__).warning('speaker_rejected revision=%s attempt=%d reason=%s', revision, attempt+1, reason)
    if trace:
        trace.mark('speaker_rejected', reason=reason, automatic_retry=False)
    # Repair speech deterministically in the sole result; keep the approved role and geometry.
    name = actor['name']
    line = introduction(name, locale)
    for index, shot in enumerate(data['shots']):
        if isinstance(shot, dict):
            shot.pop('speech', None)
            shot['reply'] = '' if index else line


def introduction(name, locale):
    return {'zh': f'\u6211\u662f{name}\u3002', 'en': f'I am {name}.',
            'ja': f'\u79c1\u306f{name}\u3067\u3059\u3002', 'ko': f'\uc800\ub294 {name}\uc785\ub2c8\ub2e4.'}.get(locale, '')


class PerspectiveError(ValueError):
    pass
