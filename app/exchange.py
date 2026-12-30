"""A short, explicitly requested director exchange in the existing shot format."""
import re

from . import dialogue, language, performance, staging


# Only an affirmative cue *after* a literal lead line grants another voice.
# Keep the grammar narrow. Text inside quotations never authorizes a reply.
_BREAK = r'[\s,.;!?\uff0c\u3002\uff1b\uff01\uff1f]*'
_PAIR = re.compile(_BREAK + r'(?:\u8ba9)?(?:\u4e24\u4eba|\u4e24\u4e2a\u4eba|\u53cc\u65b9)'
                   r'(?:(?P<answer>\u4e00\u95ee\u4e00\u7b54)|\u8f6e\u6d41\u63a5\u8bdd|\u518d\u5bf9\u8bdd\u4e24\u53e5)'
                   r'[\s.!\u3002\uff01]*')
_NEXT = re.compile(
    _BREAK + r'(?:\u7136\u540e|\u63a5\u7740|\u8ba9)?'
    r'(?P<who>[\u3400-\u9fff]{1,16}?)(?:\u518d|\u7acb\u523b|\u968f\u5373)?'
    r'(?P<verb>\u63a5\u8bdd|\u53cd\u95ee|\u56de\u7b54|\u56de\u5e94|\u8ffd\u95ee|\u56de\u8bdd|\u8bf4|\u95ee|\u7b54)'
    r'(?:\u4e00\u53e5)?\s*[:\uff1a]?\s*')
_NEGATIVE = re.compile(r'\u4e0d|\u522b|\u65e0|\u7981|\u6ca1|\u6c89\u9ed8|\u5b89\u9759|\u9759\u97f3')
_SHORT = re.compile(r'(?<![\d\u5341])(?:[1-9]|[\u4e00\u4e8c\u4e24\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d])'
                    r'\s*(?:\u79d2|seconds?\b)')
_COUNT = re.compile(r'(?<![\d\u5341\u7b2c])([12\u4e00\u4e8c\u4e24])\s*(?:\u4e2a)?\u955c\u5934')


def requested(message, line):
    """Return lead, partner, optional lead. Missing words are invitations to improvise."""
    if not line:
        return None
    opening = staging._QUOTES.search(message)
    if not opening or opening[0][1:-1].strip() != line or not re.search(
            r'\u4f60\u8bf4\s*[:\uff1a]?\s*$', message[:opening.start()]):
        return None
    tail = message[opening.end():]
    if _NEGATIVE.search(staging.unquoted(tail)):
        return None
    prefix = message[:opening.start()]
    if _SHORT.search(prefix):
        return None
    turns = [dict(speaker='lead', words=line)]
    if pair := _PAIR.fullmatch(tail):
        turns.append(dict(speaker='partner', words=''))
        if not pair['answer']:
            turns.append(dict(speaker='lead', words=''))
        tail = ''
    for role in ('partner', 'lead'):
        match = _NEXT.match(tail)
        if not match or (match['who'] == '\u4f60') != (role == 'lead'):
            break
        tail = tail[match.end():]
        quote = staging._QUOTES.match(tail)
        if quote:
            words = quote[0][1:-1].strip()
            if not words:
                return None
            tail = tail[quote.end():]
        elif match['verb'] in ('\u8bf4', '\u95ee') or match[0].rstrip().endswith((':', '\uff1a')):
            return None  # Never improvise over an unquoted literal.
        else:
            words = ''
        turns.append(dict(speaker=role, cue=match[0].strip(), words=words))
    if len(turns) > 1 and re.fullmatch(_BREAK, tail):
        timing = dialogue.timing_hint(prefix)
        if timing and timing['total_windows'] < len(turns):
            return None
        count = _COUNT.search(prefix)
        if not timing and count and (count[1] in ('1', '\u4e00') or len(turns) > 2):
            return None
        return turns
    return None


def instruct(context, schema, turns):
    """Only change the private request copy. Replay already accepts spoken_by."""
    context['exchange'] = turns
    context['director_control'] = (
        'Follow exchange in order. Pair each line with the corresponding physical action. '
        'Keep both actors in their established positions unless directed to move.')
    shots = schema['properties']['shots']
    shots['minItems'] = max(shots['minItems'], len(turns))
    spec = shots['items']
    spec['properties']['spoken_by'] = dict(staging.SPEAKER)
    spec['required'].append('spoken_by')
    return """
For this explicitly requested exchange only, requested_line fixes the opening words.
Use one existing shot per exchange entry, in order, one speaker per shot. No speech object.
In reply copy nonempty words verbatim. For blank words write one original short spoken line
in the opening language (6-14 Chinese characters or 3-7 English words). Make the partner
answer or ask a concrete follow-up about the immediate problem. The lead's next line must
respond and advance the action. No narration, speaker labels or repeated lines.
Use spoken_by="lead" for the lead. For the partner use the same short English noun phrase
in spoken_by and at the start of action. Keep the listener silent. Keep visual fields
in English. Any unrelated visual beat has empty reply and spoken_by.
"""


def visible_partner(marker, action):
    visible = staging.visible_speaker(marker, action)
    if visible is not None:
        return visible
    # The provider can move modifiers into an appositive. Require the remaining
    # multi-word noun phrase to be the opening subject, not a later bystander.
    tokens = marker.split()
    for offset in range(1, len(tokens) - 1):
        subject = ' '.join(tokens[offset:])
        if (subject.isascii() and re.match(r'^(?:the )?' + re.escape(subject) + r'\b', action, re.I)):
            return staging.visible_speaker(subject, action)
    return None


def bind(items, turns, code, *, switching=False):
    """Use only grounded replies in planned windows. Do not add or lengthen a shot."""
    result = {}
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        item.pop('speech', None)  # One transcript source, including on a silent beat.
        if index == 0 or len(result) + 1 >= len(turns):
            continue
        marker, action = item.get('spoken_by'), item.get('action')
        if not isinstance(marker, str) or not marker.strip() or not isinstance(action, str):
            continue
        turn = turns[len(result) + 1]
        partner = visible_partner(marker.strip(), action)
        if partner is None or bool(partner) != (turn['speaker'] == 'partner'):
            continue
        words = turn['words'] or item.get('reply')
        if not isinstance(words, str) or not words.strip() or set(words) & set('<>|'):
            continue
        words = words.strip()
        if not turn['words']:
            voice = code if switching else language.quoted_voice(words, code)
            if (len(words) > dialogue.char_limit(voice) or dialogue.estimate(words, code=voice) > dialogue.LIMIT
                    or words == turns[0]['words'] or any(words == w for w, _ in result.values())):
                continue
        item['action'] = performance.separate_line(action)
        result[index] = words, partner
    return result
