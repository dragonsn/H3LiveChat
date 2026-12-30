"""Bind the planner's switch decision before any role or world resolution."""
import logging
import re

from jsonschema import Draft202012Validator

from . import accounts, cast, character_pack, director, speaker

KINDS = ('none', 'person', 'style', 'scene', 'world', 'game', 'camera', 'other')
SCHEMA = dict(type='object', additionalProperties=False,
              required=['kind', 'is_person_name', 'target_name'],
              properties=dict(kind=dict(enum=list(KINDS)), is_person_name=dict(type='boolean'),
                              target_name=dict(type='string', maxLength=120)))
_VALID = Draft202012Validator(SCHEMA)
GUIDE = """
Switch decision (required at the top level, including alongside system_command):
This decision takes precedence over generic cast matching. Use the full shot plan for a switch,
except standalone language or volume controls which use kind=other with system_command.
Classify the intended target BEFORE choosing any role. Write switch with kind, is_person_name and
target_name (exact operand in the user's language). A generic switch/change request in any language
is not evidence of a person. Only kind=person has is_person_name=true. Otherwise ALWAYS keep the same
lead, identity, voice and persona, even if an alias resembles the target. Use the normal plan:
- A declarative "you are X" assigning a named person is person, true. Resolve the new self before
  composing any dialogue. For "who are you?" and "are you X?" answer as the current self, kind=none.
- Switch to Stephen Chow: person, true. Use the matching cast ID, or guest with full English identity,
  persona and physical visual traits for a new name if permitted. Keep the exact display name.
- Switch to Shaw Brothers film style, film style or film noir style: style, false. Set an explicit
  style change in the first shot with English visual detail, no world entry and no recast.
- Switch to a restaurant scene or another location: scene, false. Change scene in the first shot.
- Switch to a martial arts world or enter a world: world, false. Use world.op=enter with complete fields.
- Switch to a playable game: game, false. Enter the world with world.kind=game.
- Switch to a side view or close-up: camera, false. Set explicit framing and camera in the first shot.
For a different control (including language) or uncertainty choose other, false. For a mention, quote,
negation or question without a directive use none, false and an empty target_name. Never invent a person.
"""


def require(schema):
    return dict(schema, properties={'switch': SCHEMA, **schema['properties']},
                required=['switch', *schema['required']])


def classify(raw, message, revision):
    decision = raw.get('switch') if isinstance(raw, dict) else None
    if _VALID.is_valid(decision):
        kind = decision['kind']
        name = decision['target_name'].strip()
        if (decision['is_person_name'] == (kind == 'person') and name.isprintable()
                and (name or kind in ('none', 'other'))):
            if kind != 'person':
                return dict(decision, target_name=name)
            # Preserve the literal operand. Never promote an invented translation or an unrelated role.
            literal = re.search(r'\s+'.join(map(re.escape, name.split())), message, re.I)
            if literal:
                return dict(decision, target_name=literal[0])
    logging.getLogger(__name__).warning('switch_classification_missing_or_invalid revision=%s keeping lead', revision)
    return dict(kind='other', is_person_name=False, target_name='', fallback=True)


def resolve(record, name):
    if accounts.guest():
        from .account_gate import public_actor
        actor = public_actor(name)
        if not actor:
            raise cast.CommandError('restricted_actor')
        return actor
    previous = record.get('guest')
    if speaker.same_person(previous, name):
        return previous
    return cast.director_actor(name)


def bind(data, decision, record, validator):
    """Use the existing shot and guest contracts. A contradictory role cannot override the decision."""
    kind = decision['kind']
    proposed = data.get('role')
    data['role'] = dict(target='keep', use_default_language=False)
    world = data.get('world') or {}
    if kind in ('style', 'scene', 'camera', 'person') and isinstance(world, dict):
        data['world'] = dict(op='keep')
    if kind in ('game', 'world') and isinstance(world, dict) and world.get('op') in ('enter', 'enter_goal'):
        if kind == 'game':
            world['kind'] = 'game'
        elif world.get('kind') == 'game':
            world['kind'] = 'other'
    if kind != 'person':
        return None
    name = decision['target_name']
    actor = resolve(record, name)
    if actor is record.get('guest'):
        return None
    if actor['id'] in director.active_catalog():
        data['role']['target'] = actor['id']
        return None
    # Keep the stable session-only ID and any previous slot assignment.
    valid = (validator.is_valid(proposed) and proposed['target'] == 'guest'
             and character_pack.normalized(proposed['name']) == character_pack.normalized(name))
    guest = cast.text_lead(record, name, proposed.get('subject', 'character') if valid else 'character')
    if valid and guest is not record.get('guest'):
        card = director.guest_profile(proposed)
        guest.update({key: card[key] for key in ('persona', 'prompt_identity', 'visual')})
    data['role'] = dict(target='guest', name=name, identity=guest['prompt_identity'][:160],
                        visual=guest['visual'][:240], persona=guest['persona'][:180],
                        subject=guest['h3_subject'])
    return guest
