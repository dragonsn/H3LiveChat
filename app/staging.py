"""Director-mode cues are turn-local. Persistent staging uses the existing shot fields."""
import json
import re

from . import performance


class PlanError(ValueError):
    """A failed director plan must not be published as a successful camera-only turn."""


TAKE = """
For a director take override any general requested_seconds rules. Return requested_seconds as
5, 10, 15, 20, 25 or 30 for this entire turn. Respect a fixed duration or the user's explicit time.
In automatic mode choose the shortest duration that fits all beats and literal lines. Use 5 for
one simple action, 10-15 for several beats, up to 30 for complex movement or long dialogue.
Budget one window for each five seconds of speech. Never add idle time after the last window.
Each shots[] item is a five-second time window. Consecutive windows share one uninterrupted view.
For a simple action use one item and its ending pose. The runtime holds the result. When the user
specifies successive beats, distribute them across the available windows, one item per beat even in
a single continuous take. Write only that beat's action and immediate endpoint in each item. Do not invent another gesture, a return to the starting pose or a
new angle to fill time. Preserve the same actor count, sides, clothing, prop shape, grip and ownership
until changed. A transfer happens once. Show contact, release, then the new holder with the object.
On the first beat put every requested garment in changes.outfit and the requested view in
changes.framing, including when casting a guest. Mark both in explicit_fields when directed.
Keep the established set and view unless directed. Change scene only on relocation. For an explicit
cut use the requested new composition. Put only the opening location in world.scene (under 200 ASCII
characters). Put placement in surroundings and events in action. Treat vocal delivery as direction,
never as spoken words. Copy requested_line exactly once, including short words and punctuation.
"""


def split_scene(world, limit):
    """Split a verbose opening at a natural boundary without truncating either half."""
    scene = world.get('scene')
    if not isinstance(scene, str) or len(scene) <= limit:
        return ''
    for separator in (r'(?<=[.!?])\s+', r'(?<=[,;])\s+', r'\s+'):
        for gap in reversed(list(re.finditer(separator, scene))):
            if 0 < gap.start() <= limit and 0 < len(scene) - gap.end() <= limit:
                world['scene'] = scene[:gap.start()]
                return scene[gap.end():]
    raise ValueError(f'world.scene length {len(scene)} cannot fit scene and surroundings ({limit} each)')


def fit_beats(shots, count):
    """Pack surplus same-set action beats. Never erase independent edits or speaker slots."""
    if len(shots) <= count:
        return
    packed = []
    for i in range(count):
        group = shots[i*len(shots)//count:(i+1)*len(shots)//count]
        head = group[0]
        if len(group) > 1:
            if any(s['action_mode'] != 'once' or any(s.get(k) for k in (
                    'reset', 'camera', 'camera_source', 'focus', 'cuts', 'changes', 'reply', 'speech',
                    'spoken_by', 'partner', 'music', 'conflicts_active', 'actor_outfits')) or
                    s.get('actor_frame', 'keep') not in ('keep', head.get('actor_frame', 'keep')) or
                    (s.get('summary') or {}).get('remove') for s in group):
                raise ValueError(f'Cannot fit {len(shots)} independent shots into {count} windows')
            head['action'] = ' '.join(s['action'] for s in group)
            sounds = dict.fromkeys(s['sound'] for s in group if s.get('sound'))
            if sounds:
                head['sound'] = ' '.join(sounds)
            head['attributes'] = [a for s in group for a in s.get('attributes', ())]
            head['user_action'] = any(s.get('user_action') for s in group)
            if any((s.get('summary') or {}).get('full_body') for s in group):
                head['summary'] = dict(full_body=True, omit_camera=False, remove=[])
        packed.append(head)
    shots[:] = packed


STAGE = """
DIRECTOR mode for an ordinary staged performance. Interpret the latest user text as stage directions, including third-person descriptions and fragments. Execute only the new material. The portrait actor is the lead. Other actors are separate, never a change of role. Physical sets and going in or out are changes of scene with world.op=keep. Keep requested_seconds=0 unless the user specifies time.
Return compact one-line JSON. Start with the first section. Use one shot per section in staging, in order, unless the user specifically groups actions, requests a shot count or directs separate lines. No extra beats. End exactly on the final requested expression or action.
For each physical beat choose action_mode=once and user_action=true. Only intentional loops are ongoing. Translate all visuals to brief English. Action names the people, motions and contact in order including simultaneous reactions. Keep relative sides, gaze, facial expressions and who does what to whom. Do not put dialogue or camera in action. Keep prescribed words in their original language as a separate speaker per shot. Default to vocal=speech and reply="".
"""

PRESET = STAGE + """
Update durable changes at the same beat, marking them in explicit_fields. Always write scene for a new location, surroundings for the partner's distinctive appearance and position, pose for where the lead ends, ambient_light for changing light. On relocation replace old positions. Each beat starts from the preceding endpoint unless the user requests a cut. Repeat the short identifying description (gender, clothing, color) of each visible partner in surroundings on EVERY shot including reactions, travel and handoffs. Never rely on pronouns or 'both' alone. Keep all requested props tied to the right person. Describe the START of a handoff separately from its final pose. When a partner leaves, remove their description from the current set and pose. Distinguish the subject of an artwork from the surface being marked. For a portrait show the artist working on paper or canvas. At each requested change of view copy only that original clause in camera_source. Write the movement in camera and the endpoint in framing. Other beats inherit the displayed view.
"""

# Keep the user's exact spelling and punctuation. A period in dialogue is
# neither a camera grant nor a boundary between physical beats.
_QUOTES = re.compile(
    r'"[^"]+"|\u201c[^\u201d]+\u201d|\u2018[^\u2019]+\u2019|\u300c[^\u300d]+\u300d|'
    r"(?<!\w)'(?:[^']|'(?=\w))+'(?!\w)")
_STOPS = re.compile(r'(?<!\d)\.|\.(?!\d)|[!?\u3002\uff01\uff1f]+')
_TAKE = re.compile(r'\b(?:one|single|unbroken) (?:continuous )?(?:take|shot)\b|'
                   r'\b(?:no cuts?|do not cut|don.t cut)\b|\u4e00\u955c\u5230\u5e95|'
                   r'\u4e00\u4e2a(?:\u8fde\u7eed|\u8fde\u8d2f)?\u955c\u5934|'
                   r'(?:\u4e0d\u8981|\u522b)\u5207\u955c\u5934', re.I)


def unquoted(message, *, separate=False):
    """Keep source offsets for section cuts. Give each camera clause its own span."""
    if separate:
        return _QUOTES.sub(',', message)
    return _QUOTES.sub(lambda match: ' ' * len(match[0]), message)


def duration(value):
    """Round a planner duration up to whole windows. Zero denotes an archived automatic plan."""
    if type(value) is not int or value == 0:
        return 15
    return max(5, min(30, (value + 4) // 5 * 5))


def explicit_duration(message):
    values = re.findall(r'(?<![\d.])([0-9]{1,4})\s*(?:秒(?:钟)?|s(?:ec(?:ond)?s?)?\b)',
                        unquoted(message), re.I)
    if len(values) == 1:
        return duration(max(1, int(values[0])))


def continuous_take(message):
    return bool(_TAKE.search(unquoted(message)))


def sections(message):
    """A sequence hint, never a limit on the number of shots."""
    plain = unquoted(message)
    if _TAKE.search(plain):
        return [message.strip()]
    result = []
    start = 0
    for stop in _STOPS.finditer(plain):
        if section := message[start:stop.end()].strip():
            result.append(section)
        start = stop.end()
    if section := message[start:].strip():
        result.append(section)
    return result


# Quotes and escapes must terminate a constrained visual field. The
# transcript and user-supplied source clauses keep their original script.
_VISUAL = r'^(?:[ -!#-;=?-Z_a-z{}~^]|[^\x00-\x9f])*$'
SPEAKER = dict(type='string', maxLength=60, pattern=_VISUAL)
PARTNER = dict(type='string', maxLength=220, pattern=_VISUAL)


def _example(spoken, partner, views):
    """Keep the example in the same field order as the current shot schema."""
    def shot(action, name, speaker='', words='', **edits):
        fields = {'camera_source': ''} if views else {}
        fields.update(action_mode='once', action=action)
        if spoken:
            fields.update(spoken_by=speaker, reply=words)
        if partner:
            fields.update(partner='woman in a red scarf')
        fields.update(action_name=name, conflicts_active=False, camera='',
                      changes=[dict(field=k, value=v) for k, v in edits.items()], reset=False, vocal='speech')
        fields.setdefault('reply', '')
        fields.update(user_action=True, explicit_fields=list(edits), attributes=[],
                      summary=dict(full_body=False, omit_camera=False, remove=[]))
        return fields

    if spoken:
        pair = [
            shot('The visitor in a red scarf approaches the lead and asks a question.', 'Question',
                 'visitor', 'For me?', surroundings='A visitor in a red scarf beside the lead.'),
            shot('The lead nods and replies, handing a book to the visitor.', 'Respond',
                 'lead', 'Yes.', pose='Standing with hands at sides.'),
        ]
    else:
        pair = [
            shot('The lead takes a notebook from a woman in a red scarf.', 'Take notebook',
                 scene='Station platform.', surroundings='Woman in a red scarf beside the lead.',
                 pose='Standing with notebook in hand.'),
            shot('They board the tram. The woman sits. The lead opens the notebook.', 'Board tram',
                 scene='Tram interior.', surroundings='Woman in a red scarf seated on the left.',
                 pose='Standing with open notebook.'),
        ]
    sample = dict(world=dict(op='keep'), role=dict(target='keep', use_default_language=False),
                  language=dict(switch_language=False, target='en', ui_language='en', pinned=False,
                                switch_only=False), requested_seconds=0, shots=pair)
    return json.dumps(sample, separators=(',', ':'))


def separate_speakers(script):
    """Keep actions after a line with that line until another speaker's section starts."""
    result = []
    for part in script:
        ends = [q.end() for q, _ in _spoken(part)]
        start = 0
        for end in ends[:-1]:
            result.append(part[start:end].strip())
            start = end
        result.append(part[start:].strip())
    return result


def preset(context, schema, system, views):
    """Constrain only an ordinary director request, using its own schema copy."""
    performance.visual_first(schema, pattern=_VISUAL)
    for field in schema['properties']['world']['anyOf'][1]['properties'].values():
        if field.get('type') == 'string':
            field['pattern'] = _VISUAL
    # Putting an unconditional entry duration next to an ordinary script can
    # induce an invented epilogue. The entry rules still have their full budget.
    if budget := context.pop('entry_budget', None):
        system = system.replace('entry_budget.shots', str(budget['shots'])).replace(
            'entry_budget.seconds', str(budget['seconds']))
    message = context['user']
    cues = [] if context['requested_line'] else lines(message)
    assigned = 'actors' in context.get('current', {})
    partner = not (cues or context['requested_line'] or assigned)
    script = sections(message)
    if len(cues) > 1:
        script = separate_speakers(script)
    context['staging'] = script
    blocking = 'record actor positions in pose' if assigned else 'keep the cast in surroundings'
    context['director_control'] = (f'Perform all {len(script)} sections, in order. Save each new setting '
                                   f'in scene and {blocking}. Compact JSON.')
    if len(script) == 1 and continuous_take(message) and len(cues) <= 1:
        context['director_control'] += (
            ' One uninterrupted take. Use successive shots[] items for ordered beats in the same view.'
            ' Do not advance to the final pose in the first beat.')

    stage_text = unquoted(message)
    if assigned and solo_view(message):
        context['director_control'] += (
            ' Start each solo shot with only the requested actor in view. Save that slot in '
            'actor_frame. Keep the rest of the cast assigned off camera.')
    elif solo_view(message):
        context['director_control'] += (
            ' Start the new solo action with the lead, even if the camera is still. Use action_mode=once '
            'for movement. Update pose and surroundings to show only the visible set and the remaining '
            'person. An actor who left is gone. Set partner to empty.')
    spec = schema['properties']['shots']['items']
    fields = spec['properties']
    order = ['action_mode', 'action']
    if views:
        context['view_cues'] = views
        fields['camera_source'] = dict(enum=['', *dict.fromkeys(views)])
        fields['camera'] = dict(type='string', maxLength=500)
        order.insert(0, 'camera_source')
        system = system.replace('Give the route once on the first shot.',
                                'Use each explicit route once, where requested.')
    system += STAGE if assigned else PRESET
    if cues:
        context['directed_lines'] = cues
        fields['spoken_by'] = dict(SPEAKER)
        shots = schema['properties']['shots']
        if 2 < len(cues) <= shots['maxItems']:
            shots['minItems'] = max(shots['minItems'], len(cues))
            context['director_control'] += f' Include all {len(cues)} lines in separate shots.'
        # Leave independent performances on the normal multilingual lyric schema.
        if not context.get('requested_vocal'):
            fields['reply'] = dict(enum=['', *dict.fromkeys(c['words'] for c in cues)])
        order.extend(('spoken_by', 'reply'))
        system += """
For directed_lines, always identify the subject of the verb that introduces each quote. Start action with that person's name and visible delivery. Then write the speaker's short English noun in spoken_by. One shot and a nonempty reply per quoted utterance. Each line requires a separate shot, even within a single section. Write the exact words in reply. In spoken_by put "lead" if the current actor speaks. For another speaker give just the short English noun from action, such as "guard". Use two empty strings for silent actions. No speech object. No quoted words in visuals.
Example with two speakers
"""
        context['director_control'] += (
            ' Write every exact line in its original language once, in order. Only use lead for lines spoken '
            'by the current actor. Name each other speaker in both action and spoken_by. '
            f'For {context.get("current_name", "the lead")} use "lead".')
    elif not assigned:
        system += 'Example for two sections at a train station and in a tram\n'
    if not assigned:
        system += _example(bool(cues), partner, views)
    elif cues:
        system = system.removesuffix('Example with two speakers\n')
    if views:
        system += ('\nEach view_cue is for ONE specific shot. Start each shot with the correct '
                   'camera_source, empty when there is no new view cue.')
    if partner:
        fields['partner'] = dict(PARTNER)
        if not context.get('requested_vocal') and not context.get('current', {}).get('world'):
            fields['reply'] = dict(enum=[''])
        order.append('partner')
        system += ('\nAfter action, write partner with the role, gender and distinctive appearance of the OTHER actor visible in this shot. '
                   'Repeat that exact English phrase in every shot showing them. No movements or placement in partner. '
                   'Keep the same description when changing scenes. Empty only for a solo shot. Never list the lead as partner.')
        context['director_control'] += (
            ' Repeat the full partner description per shot. Name each visible actor in action and spell out '
            'every facial reaction there. Hold the precise new location until the next move.')
        if re.search(r'[\u4ed6\u5979]', stage_text):
            context['director_control'] += (
                ' Dictated Mandarin pronouns may sound identical. Refer to people by name or role throughout, '
                f'e.g. "{context.get("current_name", "The lead")} takes the key from the visitor."')
    spec['properties'] = {key: fields[key] for key in (*order, *fields)}
    spec['required'] = list(dict.fromkeys((*order, *spec['required'])))
    return system


# This modifier belongs to a director's quoted cue, never to the transcript.
_IN_LANGUAGE = r'(?:\s+in\s+(?:English|Mandarin|Chinese|Cantonese|Japanese|Korean|French|Spanish|German|Italian))?'
_SPEECH = re.compile(
    r'(?:\b(?:says?|asks?|repl(?:y|ies)|answers?|tells?|shouts?|calls?(?: out)?|whispers?|speaks?|'
    r'cries|yells?|murmurs?|exclaims?)(?:\s+(?:softly|loudly|quietly|to (?:her|him|them)))?' + _IN_LANGUAGE + r'|'
    r'\u8bf4(?:\u9053)?|\u56de\u7b54(?:\u9053)?|\u56de\u5e94|\u95ee(?:\u9053)?|\u558a(?:\u9053)?|'
    r'\u4f4e\u8bed|\u5927\u53eb|\u53f0\u8bcd)\s*[,:!]?\s*[\uff0c\uff1a]?\s*$', re.I)
_INLINE = re.compile(
    r'\b(says?|saying|asks?|asking|repl(?:y|ies)|answers?|whispers?|murmurs?|exclaims?|'
    r'shouts?|shouting|yells?|call(?:s|ing)? out)(\s+(?:softly|loudly|quietly))?' + _IN_LANGUAGE + r'\s*[:,]?\s*'
    r"""(?:"[^"]+"|'(?:[^']|'(?=\w))+')""", re.I)


def _spoken(message):
    start = 0
    for quote in _QUOTES.finditer(message):
        prefix = _STOPS.split(message[start:quote.start()])[-1]
        start = quote.end()
        if not quote[0][1:-1].strip() or not _SPEECH.search(prefix):
            continue
        if re.search(r'\b(?:not|never|don.t|translate|explain)\b|\u4e0d\u8981|\u522b|\u7ffb\u8bd1', prefix, re.I):
            continue
        yield quote, prefix.strip()


def lines(message):
    """Bind exact speech clauses separately from unquoted stage directions."""
    return [dict(slot=i, cue=prefix, words=quote[0][1:-1].strip())
            for i, (quote, prefix) in enumerate(_spoken(message), 1)]


def visible_speaker(speaker, action):
    """Return wording from the visible action, allowing an omitted article in a noun phrase."""
    if not speaker or not speaker.isprintable() or set(speaker) & set('<>|'):
        return None
    if speaker.lower() in ('lead', 'the lead'):
        return ''
    phrase = r'\s+(?:(?:a|an|the)\s+)?'.join(re.escape(t) for t in speaker.split())
    if not speaker.isascii() and speaker in action:
        return speaker
    seen = re.search(r'(?<!\w)' + phrase + r'(?!\w)', action, re.I)
    return seen[0] if seen and len(seen[0]) <= 60 else None


def literal_subject(cue, marker, action):
    """Allow a shortened marker when user and action agree on the same speaking subject."""
    verb = _SPEECH.search(cue)
    if (not verb or not cue.isascii() or not marker.isascii()
            or not marker.isprintable() or set(marker) & set('<>|')):
        return None
    subject = re.sub(r'^(?:a|an|the)\s+', '', cue[:verb.start()].strip(), flags=re.I)
    if not subject or not re.fullmatch(r"[a-zA-Z][\w '\-]{1,59}", subject):
        return None
    # An unrelated actor elsewhere in the shot cannot supply the words.
    if not re.match(re.escape(cue.rstrip(' :,!')) + r'\b', action, re.I):
        return None
    noun = re.split(r'\s+(?:in|on|at|with|by|from)\s+', subject.casefold())[0].split()[-1]
    if noun not in marker.casefold().split():
        return None
    return visible_speaker(subject, action)


_FIELD_ECHO = re.compile(r""",\s*['"](\w+)['"]\s*:\s*['"]([^'"]*)['"]""")


def spoken_action(item):
    """Repair a serialized copy of the next two fields after the spoken sentence."""
    action = item['action']
    speaker = item['spoken_by']
    for match in _FIELD_ECHO.finditer(action):
        if (match[1], match[2]) != ('spoken_by', speaker):
            continue
        reply = _FIELD_ECHO.match(action, match.end())
        if not reply or (reply[1], reply[2]) != ('reply', item['reply']):
            continue
        if before := action[:match.start()].strip():
            return before
    return action


def cast_lines(items, cues):
    """One visible speaker per shot. Neither a repeated line nor a new paraphrase can skip a cue."""
    result = {}
    for index, item in enumerate(items):
        if len(result) == len(cues):
            break
        if not isinstance(item, dict):
            continue
        words = cues[len(result)]['words']
        reply, speaker, action = (item.get(k) for k in ('reply', 'spoken_by', 'action'))
        if not all(isinstance(s, str) and s.strip() for s in (reply, speaker, action)):
            continue
        if reply.strip().strip('"') != words or set(words) & set('<>|'):
            continue
        action = spoken_action(item)
        visible = visible_speaker(speaker.strip(), action)
        if visible is None:
            visible = literal_subject(cues[len(result)]['cue'], speaker.strip(), action)
        if visible is None:
            continue
        result[index] = words, visible
        item['action'] = action
        # The transcript is the only source of words for a directed line.
        for key in ('action', 'action_name'):
            if isinstance(item.get(key), str):
                item[key] = _INLINE.sub(r'\1\2', item[key])
    return result


_SOLO = re.compile(r'\u72ec\u81ea|\u53ea\u5269(?:\u4e0b)?(?:\u5979|\u4ed6|\u6211|\u4e00\u4eba)|'
                   r'\b(?:stands?|sits?|walks?|looks?|remains?|is|stays?|waits?) alone\b|'
                   r'\bsolo shot\b|\bby (?:her|him)self\b', re.I)
_DEPARTURE = re.compile(
    r'\b(?:actor|actress|man|woman|partner|visitor|guest|companion|person|courier)\b[^.]*'
    r'\b(?:(?:walk(?:s|ed|ing)?|mov(?:es?|ed|ing)|step(?:s|ped|ping)?) (?:away|off|out)|'
    r'depart(?:s|ed|ing)?|leav(?:es?|ing)(?=\s*(?:[.,!?]|$)|\s+(?:the )?(?:shot|frame|scene|stage|room)\b)|'
    r'vanish(?:es|ed)?|exit(?:s|ed|ing)?)\b', re.I)


def solo_view(message):
    for clause in _STOPS.split(unquoted(message)):
        if _SOLO.search(clause) and not re.search(
                r'\b(?:not|never|don.t)\b|\u4e0d|\u522b', clause, re.I):
            return True
    return False


def _replace_set(item, value):
    for edit in item['changes']:
        if edit['field'] == 'surroundings':
            edit['value'] = value
            break
    else:
        item['changes'].append(dict(field='surroundings', value=value))
    item['explicit_fields'] = list(dict.fromkeys((*item.get('explicit_fields', ()), 'surroundings')))


def _solo_set(item, old):
    """Retire a copied exit on a later solo view, keeping separate descriptions of the set."""
    current = next((e['value'] for e in item['changes'] if e['field'] == 'surroundings'), old)
    if not old or current != old or not _DEPARTURE.search(old):
        return
    kept = []
    for line in re.split(r'(?<=[.!?])\s+', old):
        if _DEPARTURE.search(line):
            continue
        if re.search(r'\b(?:eyes fixed on (?:him|her|them)|watch(?:ing|es) (?:him|her|them) (?:leave|depart))\b',
                     line, re.I):
            continue
        kept.append(line)
    _replace_set(item, ' '.join(kept))


def placement(item, before, *, solo=False):
    """Keep the partner's appearance across a move without carrying old blocking to a new set."""
    partner = item.get('partner', '').strip()
    if not partner:
        if solo and 'partner' in item:
            _solo_set(item, before.get('surroundings', ''))
        return ''
    # Some providers copy the whole surroundings clause, including the old
    # action and position, into the short appearance label.
    look = re.split(r'[,;.]|\s+(?:standing|sitting|kneeling|holding|walking|beside|behind)\b',
                    partner, 1, flags=re.I)[0].strip()
    if not look or look.lower() in ('none', 'lead', 'the lead', 'solo'):
        return ''
    old = before.get('surroundings', '')
    changes = {e['field']: e['value'] for e in item['changes']}
    if (changes.get('scene') and changes['scene'] != before.get('scene')
            and 'scene' in item.get('explicit_fields', ()) and changes.get('surroundings', old) == old
            and look.casefold() in old.casefold() and old != look):
        _replace_set(item, look)
    return look
