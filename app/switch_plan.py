"""Bind the planner's switch decision before any role or world resolution."""
import logging
import re

from jsonschema import Draft202012Validator

from . import accounts, cast, character_pack, director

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
- Assigning an age or physical feature to the same lead is other, false. Keep the role and put
  the full resulting look in the first shot's explicit appearance change. A command marker does
  not form part of a name or target. Resolve a commanded new role by the same rules as any recast.
- Switch to a named performer: person, true. Use the matching cast ID, or guest with the canonical
  identity (including the known Chinese name in parentheses), ASCII English persona and physical
  visual traits for a new name if permitted. Keep the exact display name.
- Switch to a visual style: style, false. Set an explicit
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


def known_lead(record, name):
    """Direct selections can use saved cards and available catalogue entries only."""
    if accounts.guest():
        return resolve(record, name)
    from .libraries import libraries
    from . import role_cards
    actor = cast.known_actor(name, record)
    if actor and actor.get('text_name'):
        return None if role_cards.refresh_fields(actor) else actor
    if actor and actor['id'] in director.active_catalog() and (not actor.get('ref') or libraries.visible(actor)):
        return actor
    return None


def resolve(record, name, proposal=None):
    if accounts.guest():
        from .account_gate import public_actor
        actor = public_actor(name)
        if not actor:
            raise cast.CommandError('restricted_actor')
        return actor
    return cast.director_actor(name, record=record, proposal=proposal)


def bind(data, decision, record, validator=None, *, direct=False):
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
    from . import role_cards
    if not accounts.guest() and isinstance(proposed, dict) and proposed.get('target') == 'saved':
        # A refresh bypasses the shortcut, but the exact operand still wins over
        # a conflicting saved ID. Keep alias resolution for nonliteral matches.
        literal = role_cards.find(record, name)
        if literal and literal['id'] != proposed.get('id'):
            proposed = None
    if direct:
        actor = known_lead(record, name) or role_cards.resolve(record, name, proposed)
    else:
        actor = resolve(record, name, proposed)
    if actor['id'] in director.active_catalog():
        data['role']['target'] = actor['id']
        return None
    guest = actor
    data['role'] = role_cards.wire(guest)
    return guest
