"""The joint planner can end a turn with a control result instead of a shot."""
import re
from contextlib import nullcontext

from fastapi import HTTPException

from . import cast, character_pack, language


GUIDE = """
First decide whether the WHOLE current message is a system command. For a standalone operator request
return ONLY {"system_command":{...}}. This is a complete alternative to world/role/language/shots.
Never speak, act or describe the result of a control. Do not replay a command from recent history.
- add_actor: add an actor to a stated slot, including an empty primary slot. Copy a named actor's
  exact name, ID or alias from the request, even if absent from the directory. Do not translate
  names, recast the lead, substitute another person or turn a missing name into an unnamed guest.
  For a new named actor include role using the same complete guest role schema (target, name, identity, persona, visual, subject). Reuse resolved_roles for existing names. For unnamed actors leave name empty. Translate any given look or clothing to concise ASCII English
  in description. With no description use an empty string. Example: {"system_command":{"op":"add_actor",
  "slot":"M2","name":"","description":"An adult man with a dark crew cut wearing a black suit."}}
- remove_actor: remove the requested slot from the cast. Example: {"system_command":{"op":"remove_actor","slot":"F1"}}
- add_prop: register a reference image from the current frame only when the user explicitly asks
  to add a prop reference. Copy the exact prop name in name. Translate the appearance into a short
  English description. Do not issue this control for someone using or moving an object.
- remove_prop: remove a saved prop reference by exact name. Copy name from active_props.
- volume: set the output playback level, an integer percent. Use output_volume as the starting value
  for relative changes, ten points by default. This is distinct from the performer speaking softly.
- language: only switch the session speech, accent or UI preference. Give the final target, ui_language
  and pinned values following the Language rules. For speech changes use its mapped UI language.
An actor moving, entering/exiting the frame or wearing new clothes is a shot, not a cast command.
A genuine recast of the lead uses role.target as before. On a new guest role supply subject as
man, woman or character based on the requested identity, including the lead's explicit gender.
A question, mention, hypothetical, quoted command, line to say, translation, negative or combined
performance request uses the ordinary shot contract. Never include system_command on that path.
"""


DIRECTOR_NAMES = """
In Director, a name need not be in the catalogue. For add_actor copy the entire original
name including spaces into name. A named actor without a pack is a text identity, never
an anonymous guest. For a named lead change without an exact entry use role.target=guest
and preserve the user's spelling in name. Never substitute a similar catalogue name.
"""


ASSIGNMENT_GUIDE = (
    '\npossible_cast_assignment separates a leading add verb from a name and slot even without spaces. '
    'If the whole user turn assigns this actor to the cast, return system_command with op add_actor. '
    'Dialogue, questions and staging still use shots.\n'
)


def wire_schema(schema):
    """Keep the usual shot schema and its streaming order. Controls have no shot keys."""
    def variant(op, **props):
        fields = dict(op={'enum': [op]}, **props)
        return dict(type='object', properties=fields, required=list(fields), additionalProperties=False)

    slot = dict(enum=[*cast.SLOTS, 'unknown'])
    options = [
        variant('add_actor', slot=slot, name=dict(type='string', maxLength=80),
                description=dict(type='string', maxLength=220)),
        variant('remove_actor', slot=slot),
        variant('add_prop', name=dict(type='string', maxLength=64), description=dict(type='string', maxLength=220)),
        variant('remove_prop', name=dict(type='string', maxLength=64)),
        variant('volume', percent=dict(type='integer')),
        variant('language', target=dict(enum=list(language.PROFILES)),
                ui_language=dict(enum=sorted(set(language.LOCALES.values()))), pinned=dict(type='boolean')),
    ]
    from . import conversation
    actor_option = options[0]
    actor_option['properties']['role'] = dict(anyOf=conversation.ROLE['anyOf'][1:])
    from . import pose_view
    if pose_view.enabled():
        options.append(variant('pose_view', view=dict(enum=['freeze', 'clear', *pose_view.VIEWS])))
    props = dict(schema['properties'])
    if 'role' in props and 'anyOf' in props['role']:
        props['role'] = dict(props['role'], anyOf=[
            dict(v, required=[*v['required'], 'subject'])
            if 'subject' in v.get('properties', {}) and 'subject' not in v['required'] else v
            for v in props['role']['anyOf']])
    shared = ['switch'] if 'switch' in props else []
    return dict(schema, properties={'system_command': dict(anyOf=options), **props}, required=shared,
                anyOf=[dict(required=[*shared, 'system_command'], maxProperties=1+len(shared)),
                       dict(required=list(props), maxProperties=len(props))])


def language_only(plan):
    """Read the older switch_only classification, respecting combined performances."""
    if not isinstance(plan, dict) or not isinstance(plan.get('language'), dict):
        return False
    if plan['language'].get('switch_only') is not True:
        return False
    role, world = plan.get('role'), plan.get('world', {})
    if not isinstance(role, dict) or not isinstance(world, dict) or not isinstance(plan.get('shots'), list):
        return False
    if role.get('target') != 'keep' or world.get('op', 'keep') != 'keep':
        return False
    return not any(s.get('user_action') or s.get('camera') or s.get('focus') or s.get('changes') or s.get('attributes')
                   or s.get('explicit_fields') or s.get('cuts') or s.get('speech')
                   for s in plan.get('shots', ()) if isinstance(s, dict))


def result(record, command, started, calls):
    import time
    return dict(system_command=command, record=record, parts=[], text='',
                timing=dict(segment_count=0, model_calls=len(calls), calls=calls,
                            parse_s=time.perf_counter() - started))


# Keep the entire numeral, including out-of-range values. "M10" must not
# become M1 or fall back to a slot guessed by the planner.
_SLOT = (r'(?:[\u7537\u5973]\s*(?:[0-9]+|[\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341]+)'
         r'(?:\s*\u53f7)?|(?<![a-z0-9_])[MF][0-9]+(?![a-z0-9_]))')
_NAME_QUOTES = {'"': '"', "'": "'", '\u201c': '\u201d', '\u2018': '\u2019'}
_ADD_AS = re.compile(
    r'(?:\u8bf7\s*)?(?P<verb>\u6dfb\u52a0|\u52a0\u5165?)\s*(?P<name>.{1,80}?)\s*'
    r'(?:\u4e3a|\u4f5c\u4e3a|\u62c5\u4efb)\s*(?P<slot>' + _SLOT + ')', re.I)
_END = ' \t\n.!\u3002\uff01'


def assignment_hint(text):
    """Separate a joined verb and alias for the planner without deciding the intent."""
    match = _ADD_AS.fullmatch(text.strip(_END))
    if match and not re.search(r'[,;!?\uff0c\u3002\uff1b\uff01\uff1f\n]', match['name']):
        return match.groupdict()
    return None


def _name(command, text):
    """Ground the operand only after the model explicitly chose add_actor."""
    name = command.get('name')
    if name is None:
        name = ''
    if not isinstance(name, str) or len(name) > 80:
        raise cast.CommandError('invalid_command')
    # The unmodified name in a named assignment takes precedence over any
    # transliteration, guessed directory hit or empty name in the response.
    source = text.strip(_END)
    match = _ADD_AS.fullmatch(source)
    if not match:
        match = re.fullmatch(r'(?:please\s+)?(?:add|cast)\s+(?P<name>.{1,80}?)\s+as\s+' + _SLOT, source, re.I)
        # A descriptive noun phrase is still a guest, e.g. "add a man
        # in a black suit as M2". Quoted aliases remain literal names.
        if match and re.match(r'(?:an?|the|someone)\s+', match['name'], re.I):
            match = None
    if match:
        literal = match['name'].strip()
        if len(literal) >= 2 and _NAME_QUOTES.get(literal[0]) == literal[-1]:
            literal = literal[1:-1].strip()
        if not literal:
            raise cast.CommandError('invalid_command')
        return literal
    if name and character_pack.normalized(name) not in character_pack.normalized(text):
        raise cast.CommandError('actor_not_found', name=name)
    return name.strip()


def uses_description(command, text):
    """Only prop references and unnamed actors carry the supplied appearance into H3."""
    if not isinstance(command, dict):
        return False
    if command.get('op') == 'add_actor':
        try:
            return not _name(command, text)
        except cast.CommandError:
            return False
    return command.get('op') == 'add_prop'


def _change_cast(s, record, command, text, *, panel=False):
    from . import director, visuals
    slot = cast.slot_id(command.get('slot'))
    # Bind the explicit operand only after a positive control decision.
    # In particular, a model must not silently move a mismatched actor to
    # a different gendered slot or change the requested removal.
    stated = {cast.slot_id(''.join(m[0].split())) for m in re.finditer(_SLOT, text, re.I)}
    if panel:
        slot = command['slot']
    elif stated:
        slot = next(iter(stated)) if len(stated) == 1 else None
    elif command['op'] == 'remove_actor' and re.fullmatch(
            r'\s*(?:(?:\u8bf7)?(?:\u79fb\u9664|\u5220\u9664)\s*(?:\u4f60|\u4e3b\u89d2)|'
            r'(?:please )?remove (?:you|the lead))[.!?\u3002\uff01]?\s*', text, re.I):
        slot = cast.lead_slot(cast.lead(record))
    name = command.get('name', '') if panel else (
        _name(command, text) if command['op'] in ('add_actor', 'replace_actor') else '')
    description = '' if name or command.get('description') is None else command['description']
    if not cast.valid_text(description):
        raise cast.CommandError('invalid_description')
    # Keep the operator's short display label separate from the translated
    # English H3 description. It never drives lookup or classification.
    label = ''
    if description.strip() and slot:
        match = re.fullmatch(
            r'(?:\u8bf7)?(?:\u518d)?(?:\u6dfb\u52a0|\u52a0\u5165?)\s*(?:\u4e00[\u4e2a\u4f4d])?'
            r'(.{0,64}?)\u7684?\s*[\u7537\u5973][\u4e00\u4e8c12]\u53f7?[.!\u3002\uff01]?', text.strip())
        if match and match[1].isprintable():
            label = match[1].strip()
    actor, fields, details = cast.edit(record, dict(op=command['op'], slot=slot, name=name,
                                                  description=description.strip(), label=label, role=command.get('role')),
                                       free_text=s.performance_mode == 'director')
    prompt = s.prompt
    if command['op'] in ('remove_actor', 'replace_actor'):
        details['removed'] = cast.public(record)['slots'][slot]
        old = cast.members(cast.lead(record), record['fields'])[slot]
        prompt = '' if actor['id'] == cast.VACANT else cast.retire_prompt(prompt, slot, old)
    guest = actor if actor['id'].startswith('guest-') else None
    new = dict(record, preset=actor['id'], guest=guest)
    if record['fields'].get('prop_refs'):
        from . import prop_assets
        fields['prop_refs'] = record['fields']['prop_refs']
        prop_assets.ensure_room(actor, fields, len(fields['prop_refs']))
    parent = director.tail(record)
    if (s.performance_mode == 'director' and actor['id'] == record['preset']
            and command['op'] in ('add_actor', 'replace_actor') and slot in fields['actors']):
        if parent:
            # A roster edit is not staging. Keep even the previous pose, props and lens.
            prior = record['fields']
            actors = dict(prior.get('actors', {}))
            entry = fields['actors'][slot]
            if slot not in actors or actors[slot].get('offstage'):
                entry = dict(entry, offstage=True)
            actors[slot] = entry
            fields = dict(prior, actors=actors)
            details['continuity_from'] = record['version']
        saved = director.commit(s, record['version'], actor['id'], fields, parent, guest)
        if getattr(s, 'anchor_version', None) == record['version']:
            s.anchor_version = saved['version']
        if s.history_version == record['version']:
            s.history_version = saved['version']
    else:
        saved = visuals.clear_tail(s, new, fields=fields, force=True, notify=False,
                                   reason='lead_recast' if actor['id'] != record['preset'] else command['op'])
        s.history.clear()
        s.history_version = None
        s.root_pending = s.mode_cut_pending = False
    if s.prompt != prompt:
        details['prompt'] = s.prompt = prompt
    if s.cid != actor['id']:
        prior, s.cid = s.cid, actor['id']
        s.role_name = actor['prompt_name']
        s.switch_revision = s.revision
        s.emit('role_changed', previous=prior, character=s.cid, direct=True)
    return dict(details, shot_version=saved['version'], character=s.cid, role_name=s.role_name)


def _language(s, command):
    target = command.get('target')
    if not isinstance(target, str) or target not in language.PROFILES:
        raise cast.CommandError('invalid_language')
    ui = command.get('ui_language', language.LOCALES[target])
    pinned = command.get('pinned', True)
    if ui not in language.LOCALES.values() or type(pinned) is not bool:
        raise cast.CommandError('invalid_language')
    if target != s.language:
        ui = language.LOCALES[target]
    decision = dict(target=target, ui_language=ui, pinned=pinned,
                    switch_language=target != s.language, switch_only=True)
    language.check(decision, language.current(s))
    s.apply_language(decision)
    return decision


async def execute(s, result, text, *, panel=False):
    """Commit only a current plan and notify the native worker for visual changes."""
    from . import command_continuation
    from . import director, engine, lifecycle, server
    record = result['record']
    command = result['system_command']
    revision = s.revision
    op = command.get('op') if isinstance(command, dict) else None
    if not isinstance(op, str):
        op = 'invalid'
    try:
        if director.load(s)['version'] != record['version']:
            raise cast.CommandError('stale_cast')
        if op in ('add_actor', 'remove_actor', 'replace_actor'):
            if record['fields'].get('pose_view'):
                raise cast.CommandError('pose_cast')
            values = _change_cast(s, record, command, text, panel=panel)
        elif op == 'camera':
            from . import camera_panel
            action = camera_panel.match(s, text)
            if not action or action != command.get('action'):
                raise cast.CommandError('invalid_command')
            values = camera_panel.change(s, record, action, camera_panel.origin.get())
        elif op == 'pose_view':
            from . import pose_view
            values = await pose_view.change(s, record, command.get('view'))
        elif op in ('add_prop', 'remove_prop'):
            from . import prop_assets
            if s.performance_mode != 'director':
                raise cast.CommandError('prop_mode')
            values = prop_assets.change(s, record, command)
        elif op == 'language':
            values = _language(s, command)
        elif op == 'volume':
            percent = command.get('percent')
            if type(percent) is not int or not 0 <= percent <= 100:
                raise cast.CommandError('invalid_volume')
            # Startup holds the lifecycle lock for the full load. A gain
            # change affects only publication. No other settings writer can
            # be active during that load, and engine.save serializes writes.
            async with (nullcontext() if lifecycle.starting_at is not None else lifecycle.lock):
                if s.closed or s.revision != revision:
                    return
                server.libraries.check(s.library)
                debug = dict(engine.load()['debug'], output_volume=percent)
                await server.save_options(dict(debug=debug), render=False)
            values = dict(percent=percent)
        elif op in ('ambiguous_actor', 'restricted_actor'):
            raise cast.CommandError(op, name=command.get('name', ''))
        elif op in ('no_lead', 'empty_slot'):
            raise cast.CommandError(op, slot=command.get('slot'))
        else:
            raise cast.CommandError('invalid_command')
        values['ok'] = True
    except cast.CommandError as exc:
        values = dict(ok=False, error=exc.code, **exc.details)
    except (HTTPException, ValueError, OSError):
        values = dict(ok=False, error='command_failed')
    if s.closed or s.revision != revision:
        return
    s.command_hold = op != 'camera'
    s.playout.planning = None
    event = dict(op=op, **values, cast=cast.public(director.load(s)),
                 model_calls=result['timing']['model_calls'])
    command_continuation.schedule(s, event, before=record if op == 'camera' else None)
    if op == 'camera' or s.control_pending:
        event['render_pending'] = bool(s.control_pending)
    s.emit('system_command', **event)
    return event
