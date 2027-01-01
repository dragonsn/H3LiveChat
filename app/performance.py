"""Session controls and shot-local speech for scripted performances."""
import re
from typing import Literal

Mode = Literal['dialogue', 'director', 'game']
MODES = ('dialogue', 'director', 'game')


GAME_PRESET = """
GAME performance preset, only when the resolved mode is game. Treat short controls as immediate physical inputs. Return compact single-line JSON. Example for a one-time bow
{"world":{"op":"keep"},"role":{"target":"keep","use_default_language":false},"language":{"switch_language":false,"target":"en","ui_language":"en","pinned":false,"switch_only":false},"requested_seconds":0,"shots":[{"action_mode":"once","action":"The lead bows from the waist and straightens smoothly.","action_name":"Bow","conflicts_active":false,"camera":"","changes":[],"reset":false,"vocal":"speech","reply":"","user_action":true,"explicit_fields":[],"attributes":[],"summary":{"full_body":false,"omit_camera":false,"remove":[]}}]}
Copy the current language and pinned state for ordinary controls. Even outside a launched world a move, obstacle or encounter uses world.op=keep. Reserve entry_budget for explicit world travel only. Set requested_seconds=0 unless the user gives a duration. A command to keep moving starts one ongoing action. Never script a later stop or an unrequested adventure. The first visible beat is the commanded move. No acknowledgement. Translate ALL action, pose, camera and property descriptions to short English, even with non-English input. Capture direction, count, obstacle, contact, landing and final position in order. Keep leg details separate from the visible upper-body response. One shot for quick linked moves unless timing calls for more. Save the endpoint of a completed move in pose. Use stop for halting. Preserve compatible activity during camera moves. Supply the exact view endpoint via framing. Keep the complete script including explicit speech, NPC events and durable edits."""


def action_first(message):
    """Use the usual speech-first planner for questions and leading line directions."""
    return not (message.rstrip().endswith(('?', '\uff1f')) or re.match(
        r'^\s*(?:(?:please\s+)?(?:you\s+)?say\b|(?:\u8bf7)?(?:\u4f60)?[\u8bf4\u8bb2])', message, re.I))


def game_preset(context, schema):
    """Prefer motion first on the wire. All shot decisions still go through the full decoder."""
    context['game_control'] = ('Stage the latest input now. Write the full physical response in English '
                               'in action. Return compact JSON.')
    visual_first(schema)


def visual_first(schema, *, pattern=r'^[^<>|\x00-\x1f\x7f-\x9f]*$'):
    """Keep script actions in the visual format shared by game and director modes."""
    spec = schema['properties']['shots']['items']
    fields = spec['properties']
    order = ('action_mode', 'action', 'action_name', 'conflicts_active', 'camera', 'changes', 'reset')
    spec['required'] = list(dict.fromkeys((*order, *spec['required'])))
    spec['properties'] = {name: fields[name] for name in (*order, *fields)}
    # Reflect the existing visual text format in constrained decoding. Keep
    # spoken text, lyrics, supporting lines and source quotations multilingual.
    visual = [fields[name] for name in ('action', 'action_name', 'camera', 'sound', 'music') if name in fields]
    visual.append(fields['changes']['items']['properties']['value'])
    visual.extend(field for key, field in fields['attributes']['items']['properties'].items() if key != 'scope')
    for field in visual:
        field['pattern'] = pattern


def set_performance_mode(s, mode, *, home=None):
    if mode != 'game':
        from . import game_turn
        game_turn.stop(s, 'mode')
    if getattr(s, 'performance_mode', None) == 'director' and mode != 'director':
        s.command_hold = False
    if mode != 'game' and getattr(s, 'game_input', None):
        s.game_input.close('mode')
    # World publication and snapshot/reset already own their boundary.
    if home is None and hasattr(s, 'directory') and mode != s.performance_mode:
        from . import command_continuation, recordings, state_reset
        # Manual toggles restage only the lens. Preserve the cast, world, wardrobe and memory.
        if (s.active_render or s.pending or s.display_redraw or s.refreshing_idle
                or (s.reply_task and not s.reply_task.done())
                or (s.texts and not (s.shot_record or {}).get('recording_opening'))):
            command_continuation.schedule(s, dict(ok=True, op='performance_mode', action=mode))
        else:
            from fastapi import HTTPException
            from . import director, visuals
            try:
                state_reset.apply(s, 'mode', action=mode)
            except (HTTPException, OSError, ValueError, KeyError, TypeError, AttributeError):
                if recordings.busy(s):
                    s.mode_cut_pending = True
                    s.pipeline_signal.set()
                else:
                    visuals.clear_tail(s, director.load(s), force=True, reason='mode_change')
    s.performance_mode = mode
    if mode == 'game':
        from .server import renditions
        renditions.cancel_pending(s)
    s.mode_version = getattr(s, 'mode_version', 0) + 1
    if home is not None:
        s.home_mode = home
    s.emit('performance_mode', mode=mode, home=getattr(s, 'home_mode', 'dialogue'))
    return {'control':'performance_mode', 'mode':mode}


DESTINATIONS = dict(game='game', game_world='game', game_level='game',
                    film='film', movie_world='film', film_set='film',
                    scene='location', place='location', location='location', other='other')
DESTINATION_GUIDE = """
Classify the destination itself, never its rendering style. For enter or enter_goal always supply world.kind.
Only explicit game, game_world or game_level enters game mode (GTA, Grand Theft Auto, playable titles and levels).
Only film, film_set or movie_world enters director mode (enter Titanic, a movie, a film studio or shooting set).
Entering a desert, restaurant, Japan, park, city or room is location. Prefer world.op=keep with an explicit
scene edit for a place, including locations within an active game or film. Location and other never change mode.
Walking within a set, drawing a sword, camera moves and style edits are not travel. Exit restores home_mode.
"""
_ENTRY = re.compile(
    r'^(?:\u8bf7)?(?:\u4f60)?(?:\u73b0\u5728|\u518d\u6b21)?(?:\u8fdb\u5165|\u8fdb\u5230|\u6765\u5230|\u7a7f\u8d8a\u5230|\u5207\u6362\u5230)\u4e86?\s*'
    r'|^(?:please )?(?:you )?(?:enter(?:ed)?|travel to|go to|switch to)\s+', re.I)
_GAME = re.compile(r'(?<![a-z])gta(?:\s*[0-9ivx]+)?(?![a-z])|grand theft auto|\b(?:video game|game|level)\b|\u6e38\u620f|\u5173\u5361', re.I)
_FILM = re.compile(r'\b(?:movie|film|cinema|titanic|star wars)\b|\u7535\u5f71|\u7247\u573a|\u5267\u7ec4|\u62cd\u6444\u73b0\u573a|\u6444\u5f71\u68da|\u6cf0\u5766\u5c3c\u514b\u53f7', re.I)
_PLACE = re.compile(r'\b(?:desert|restaurant|japan|park|room|city|street|forest|beach)\b|'
                    r'\u6c99\u6f20|\u9910\u5385|\u65e5\u672c|\u516c\u56ed|\u623f\u95f4|\u57ce\u5e02|\u8857\u9053|\u68ee\u6797|\u6d77\u6ee9', re.I)


def destination(message):
    """Ground clear arrivals in the actual operand, leaving unfamiliar titles to the planner."""
    text = message.strip()
    match = _ENTRY.match(text)
    if not match or re.search(r'[?\uff1f]|\u5417[.\u3002]?$|\u662f\u5426|\u4f1a\u600e\u6837', text):
        return ''
    target = re.split(r'[,;\uff0c\u3002\uff1b]|\band then\b', text[match.end():], 1)[0]
    if re.search(r'style|\u98ce\u683c|\u7535\u5f71\u9662|\b(?:movie theater|cinema hall|game room)\b', target, re.I):
        return ''
    if re.search(r'\u7247\u573a|\u5267\u7ec4|\u62cd\u6444\u73b0\u573a|\bfilm (?:set|studio)\b', target, re.I):
        return 'film'
    if _GAME.search(target):
        return 'game'
    if _FILM.search(target):
        return 'film'
    if _PLACE.search(target):
        return 'location'
    return ''


def legacy_kind(name, before, message):
    if kind := destination(message):
        return kind
    if name == before.get('world') and before.get('world_kind'):
        return before['world_kind']
    if isinstance(name, str):
        if _GAME.search(name):
            return 'game'
        if _FILM.search(name):
            return 'film'
        if _PLACE.search(name):
            return 'location'
    return 'other'


def recover_destination(data, message, kind):
    """Repair a missed explicit entry, using the planner's translated set where available."""
    shots = data.get('shots')
    if kind not in ('film', 'game') or not isinstance(shots, list) or not shots or not isinstance(shots[0], dict):
        return
    if re.match(r'^(?:switch to|\u5207\u6362\u5230)', message.strip(), re.I):
        return  # Ambiguous switches require the independent structured switch decision.
    if kind == 'game':
        name = 'GTA' if re.search(r'gta|grand theft auto', message, re.I) else 'Game level'
    elif re.search(r'titanic|\u6cf0\u5766\u5c3c\u514b\u53f7', message, re.I):
        name = 'Titanic'
    else:
        name = 'Film set' if re.search(r'set|studio|\u7247\u573a|\u5267\u7ec4|\u73b0\u573a|\u6444\u5f71\u68da', message, re.I) else 'Movie world'
    edits = shots[0].get('changes')
    if not isinstance(edits, list):
        return
    scene = next((e.get('value') for e in edits if isinstance(e, dict) and e.get('field') == 'scene'), None)
    data['world'] = dict(op='enter', kind=kind, world=name, scene=scene or f'The lead arrives in the foreground of the {name}.',
                         camera_mode='Eye-level view of the foreground lead', lighting='', color_grade='',
                         style='Native visual style of the ' + name, world_rules='Objects respond to the lead in this setting.')


def resolve_entry(data, before, message):
    """Resolve once before mode, timing and voice selection, also for standalone decoding."""
    world = data.get('world', {})
    explicit = destination(message)
    if isinstance(world, dict) and world.get('op', 'keep') == 'keep':
        recover_destination(data, message, explicit)
        world = data.get('world')
    if not isinstance(world, dict) or world.get('op') not in ('enter', 'enter_goal'):
        return
    kind = explicit or world.get('kind') or legacy_kind(world.get('world'), before, message)
    if not isinstance(kind, str) or kind not in DESTINATIONS:
        return  # Schema validation reports malformed discriminators.
    kind = DESTINATIONS[kind]
    if kind == 'other' and _ENTRY.match(message.strip()) and not re.search(
            r'\bworld\b|\u4e16\u754c|\u300a', message, re.I):
        kind = 'location'
    data['world'] = dict(world, kind=kind)
    if kind != 'location' or not isinstance(data.get('shots'), list) or not data['shots']:
        return
    # No world stack, camera rig, style or mission budget for a local move.
    scene = world.get('scene') or world.get('world')
    head = data['shots'][0]
    if (not scene or not isinstance(head, dict) or not isinstance(head.get('changes'), list)
            or not all(isinstance(e, dict) for e in head['changes'])):
        return
    edits = [e for e in head.get('changes', []) if e.get('field') != 'scene']
    head.update(changes=edits + [dict(field='scene', value=scene)],
                explicit_fields=sorted(set(head.get('explicit_fields', ())) | {'scene'}))
    data['world'] = dict(op='keep')
    if 'role' in data:
        data['role'] = dict(target='keep', use_default_language=False)


def transition(world, before, modes):
    """Plan the destination immediately. Publish only with the first committed frame."""
    current, home, version = modes
    if world.get('op') in ('enter', 'enter_goal'):
        kind = DESTINATIONS.get(world.get('kind'))
        if kind not in ('film', 'game'):
            return current, None
        if before.get('world_kind') not in ('game', 'film'):
            home = current
        mode = 'game' if kind == 'game' else 'director'
    elif world.get('op') == 'exit' and before.get('world'):
        mode = home
    else:
        return current, None
    if (mode, home) == modes[:2]:
        return current, None
    return mode, (mode, home, version)


def publish(s, shot):
    if 'mode_change' in shot:
        mode, home, version = shot['mode_change']
        if version == s.mode_version:  # A newer manual switch wins over an in-flight entry.
            set_performance_mode(s, mode, home=home)
    if shot.get('world_exit'):
        s.emit('world_exited', reason='reality')


_VOCAL = re.compile(
    r'唱(?!片|机|盘|歌手|台|会)|哼|吹口哨|大?吼|大?喊|大叫|尖叫|叫一声|咆哮|大笑|狂笑|笑一个|'
    r'哭|抽泣|叹气|喘|欢呼|朗诵|朗读|念白|独白|说一句|吟诵|咳嗽|呻吟|'
    r"\b(?:sing(?:ing)?|hum(?:ming)?|whistl(?:e|ing)|recit(?:e|ing)|cry(?:ing)?|sob(?:bing)?|"
    r"(?:shout|yell|scream|roar|laugh|sigh|pant|cheer|chant|howl|gasp|groan|cough)(?:ing)?)\b", re.I)
_NONPERFORMANCE = re.compile(
    r"(?:不要|别|停止|不许|禁止|无需|对你|朝你|向你)(?:再|大声|继续|让[他她你])?$|"
    r"\b(?:stop|without|no|not|don['’]t)(?:\s+keep)?\s+$", re.I)


def requested_vocal(message, shots=()):
    """A supporting actor's quoted direction cannot authorize lead replies."""
    for item in shots:
        cue = item.get('speech') if isinstance(item, dict) else None
        if isinstance(cue, dict) and cue.get('kind') == 'support' and isinstance(cue.get('source'), str):
            message = message.replace(cue['source'], ' ', 1)
    return any(not _NONPERFORMANCE.search(message[:m.start()]) for m in _VOCAL.finditer(message))


# Bind a quoted imperative to the lead, including a coordinated gesture.
# A third party giving a line needs its own grounded speech cue instead.
_LEAD_QUOTE = re.compile(
    r"""^\s*(?:(?:please\s+)?(?:you\s+)?(?:[a-z]+\s+and\s+)?say\b|"""
    r'(?:(?:\u4f60|\u8bf7|[\u671d\u5411\u5bf9]\u6211)[\u3400-\u9fff]{1,16}(?:\u5e76|\u540c\u65f6))?'
    r'[\u8bf4\u8bb2])\s*[:\uff1a]?\s*'
    r"""(?:"([^"]+)"|'([^']+)'|\u201c([^\u201d]+)\u201d|\u2018([^\u2019]+)\u2019|\u300c([^\u300d]+)\u300d)""",
    re.I)


def quoted_imperative(message):
    match = _LEAD_QUOTE.match(message)
    if not match and (cue := re.search(r'\bsay\b|[\u8bf4\u8bb2]', message, re.I)):
        # A complete gesture immediately before the quote can only be a lead
        # control. An actor name, third-party clause or question needs staging.
        from . import game_gestures
        before = re.sub(r'(?:\band|\bthen|\u5e76|\u540c\u65f6|\u7136\u540e)$', '',
                        message[:cue.start()].strip(), flags=re.I).rstrip(' ,\uff0c')
        if before and game_gestures.select(before, {}):
            match = _LEAD_QUOTE.match(message[cue.start():])
    if not match:
        return ''
    line = next(value.strip() for value in match.groups() if value)
    return line if re.search(r'\w', line) else ''


_DELIVERY = r'\b(says?|saying|speaks?|whispers?|shouts?|calls? out|yells?)\s*[:,]?\s*'
_INLINE_LINE = re.compile(_DELIVERY + r'''("[^"]+"|'(?:[^']|'(?=\w))+')''', re.I)


def separate_line(action, companion=''):
    """The transcript already owns the words. Keep delivery and simultaneous motion."""
    def delivery(match):
        verb = match[1]
        return {'says': 'speaks', 'say': 'speak', 'saying': 'speaking'}.get(verb.lower(), verb)

    action = _INLINE_LINE.sub(delivery, action)
    # A short action label may echo the quoted translation without marks.
    # Only remove wording explicitly identified as a line in the same shot.
    if isinstance(companion, str):
        for cue in _INLINE_LINE.finditer(companion):
            phrase = cue[2][1:-1].strip(' .!?')
            if phrase:
                action = re.sub(_DELIVERY + re.escape(phrase) + r'(?=[ .!?]*$)', delivery, action, flags=re.I)
    return action


# A game reaction needs an external event in this shot, not just movement by the lead.
_EVENT = re.compile(
    r'\b(?:shouts?|yells?|calls? out|cries out|warns?|screams?|speaks?|says?|'
    r'attacks?|strikes?|hits?|collides?|explodes?|erupts?|bursts?|crashes?|'
    r'rings?|sounds?|blasts?|flashes?|collapses?|ambushes?|appears?|falls?|breaks?)\b', re.I)
_SPEECH = re.compile(r'说|讲|喊|叫|吼|台词|\b(?:say|tell|shout|yell|scream|call)s?\b', re.I)


def staged_line(item, shot, message, mode, *, arriving=False):
    """Use only a separate cue grounded in a new visible beat. Never reuse reply."""
    cue = item.get('speech')
    if not cue or mode == 'dialogue':
        return '', ''
    speaker, trigger, source, line = (cue[k].strip() for k in ('speaker','trigger','source','line'))
    if not speaker or not trigger or not line or any(c in speaker + line for c in '<>|'):
        return '', ''
    if not speaker.isprintable():
        return '', ''
    scene = shot['fields'].get('scene','') if arriving else shot['edits'].get('scene','')
    visible = (shot['action'], scene, shot['edits'].get('surroundings',''))
    if not any(trigger in value for value in visible):
        return '', ''
    lead = speaker.casefold() in ('lead', 'the lead', 'player', 'the player')
    if not lead and speaker.casefold() not in trigger.casefold():
        return '', ''
    if cue['kind'] == 'support':
        if lead or source not in message or not _SPEECH.search(source):
            return '', ''
        # Quoted words belong to the user even if the model paraphrases them.
        quote = re.search(r"""[“‘"'「]([^”’"'」]+)[”’"'」]""", source)
        if quote:
            line = quote[1].strip()
        elif explicit := re.search(r'[:：]\s*(.+)$', source):
            line = explicit[1].strip()
        if not line or any(c in line for c in '<>|'):
            return '', ''
    else:
        event = _EVENT.search(trigger)
        if mode != 'game' or not event or source:
            return '', ''
        actor = trigger[:event.start()].strip()
        if not actor or re.search(r'\b(?:lead|player|user|camera)\b', actor, re.I):
            return '', ''
        if not lead and speaker.casefold() not in actor.casefold():
            return '', ''
    return line, '' if lead else speaker
