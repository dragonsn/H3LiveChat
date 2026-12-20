"""Structured LLM edits and one durable shot per call. Single uvicorn worker."""
from pathlib import Path
import hashlib
import json
import os
import re
import unicodedata
from . import providers, storage, worldcam
from .identity import stable_traits

ROOT = Path(__file__).resolve().parents[1]
SELFTEST = os.getenv('H3_SELFTEST') == '1'
PRESET = 'einstein'
CATALOG = {c['id']: c for c in json.loads((ROOT/'characters/characters.json').read_text('utf8'))}
# Storage columns, never matched against a user's words or the model's prose.
STYLING_FIELDS = ('eyewear', 'hat', 'outfit', 'accessories', 'scene', 'lighting', 'style', 'color_grade')
FIELDS = (*STYLING_FIELDS, 'pose', 'framing')
# The role owns identity. Shot edits cannot silently replace it.
WORLD_FIELDS = ('world', 'world_rules', 'camera_mode', 'world_return')
ENVIRONMENT = ('scene', 'lighting', 'style', 'color_grade')
STATE_FIELDS = {*FIELDS, *WORLD_FIELDS, 'identity', 'active_action', 'active_action_silent'}


def initialize():
    return providers.client(providers.configuration()[0])


async def close():
    await providers.close()


def legacy_name(name):
    # Older guest profiles stored the visual alone in prompt_identity.
    return name if name.isprintable() and not any(c in name for c in '<>|') else ''


def cast_identity(character):
    if character.get('id', '').startswith('guest-'):
        if 'visual' not in character:
            return legacy_name(character['prompt_name'])
        return stable_traits(character['prompt_identity']) or legacy_name(character['prompt_name'])
    # Catalogue identities include the full name. prompt_name is a short alias.
    return character['prompt_identity']


def initial_fields(character):
    # Catalogue styling is seeded once. A deleted field stays deleted on resume.
    return dict(character.get('initial_fields', {}), identity=cast_identity(character))


def recast_fields(before, character):
    """Carry the set and wardrobe across a cut, leaving pose and motion behind."""
    fields = {key: before[key] for key in (*STYLING_FIELDS, 'framing', *WORLD_FIELDS) if key in before}
    fields['identity'] = cast_identity(character)
    return fields


def guest_profile(role):
    """A guest has no filesystem path or shared catalogue entry from the model."""
    name = role['name'].strip()
    persona = role['persona'].strip()
    visual = english(role['visual'], 'role.visual')
    identity = english(role['identity'], 'role.identity') if 'identity' in role else legacy_name(name)
    if 'identity' in role and not identity:
        raise ValueError('Guest identity must describe the named role or actual form')
    if not all((name, persona, visual)):
        raise ValueError('新角色需要名称、角色设定和英文外形描述')
    digest = hashlib.sha256(json.dumps(role, sort_keys=True).encode()).hexdigest()[:16]
    return dict(id='guest-'+digest, name=name+' · AI', prompt_name=name, persona=persona,
                prompt_identity=stable_traits(identity) or legacy_name(name),
                visual=stable_traits(visual), image=None,
                default_language=None, h3_subject='character')


def valid_cast(cid, guest):
    if guest is None:
        return cid in CATALOG
    return (isinstance(cid,str) and cid.startswith('guest-') and len(cid)==22
            and all(c in '0123456789abcdef' for c in cid[6:]) and guest['id']==cid)


def valid_fields(fields):
    if not isinstance(fields, dict) or not fields.keys() <= STATE_FIELDS:
        return False
    if fields.keys().isdisjoint(WORLD_FIELDS):
        return True
    home = fields.get('world_return')
    return (isinstance(home, dict) and home.keys() <= set(ENVIRONMENT)
            and all(isinstance(v, str) for v in home.values())
            and all(isinstance(fields.get(k), str) and fields[k].strip()
                    for k in ('world', 'world_rules', 'camera_mode')))


def load(session=None):
    # A new visitor must never inherit another call's identity or latent tail.
    if session is not None:
        path = session.directory / 'shot.json'
        if path.exists():
            record = json.loads(path.read_text('utf8'))
            if not valid_cast(record['preset'], record.get('guest')) or not valid_fields(record['fields']):
                raise ValueError('Invalid session shot')
            record['fields']['identity'] = cast_identity(record.get('guest') or CATALOG[record['preset']])
            return record
    return dict(version=0, preset=PRESET, fields=initial_fields(CATALOG[PRESET]), tail=None)


def english(value, field='Visual instruction'):
    if not value.isascii() or not value.isprintable() or any(c in value for c in '<>|'):
        raise ValueError(f'{field} must be printable ASCII English without < > |. '
                         'Translate all visual fields, including action_name. Keep reply in the requested language.')
    return value.strip()


ACTION_MODES = ('keep', 'once', 'ongoing', 'silence', 'stop')
REST = 'Relax naturally with quiet breathing and soft blinks.'


def model_key(value):
    """Use only for protocol names, never for dialogue or identity values."""
    if not isinstance(value, str):
        return ''
    return re.sub(r'[_\s-]+', '', value).casefold()


def model_fields(data, names):
    if not isinstance(data, dict):
        return data
    keys = {model_key(k): v for k, v in data.items()}
    return {name: data.get(name, keys[model_key(name)]) for name in names if model_key(name) in keys}


def model_bool(value):
    if isinstance(value, str):
        return {'true': True, 'false': False, 'yes': True, 'no': False,
                '1': True, '0': False}.get(value.strip().lower(), value)
    return bool(value) if type(value) is int and value in (0, 1) else value


def visual_text(value):
    """Normalize typography without stripping arbitrary letters or H3 delimiters."""
    if not isinstance(value, str):
        return value
    value = unicodedata.normalize('NFKC', value).translate(str.maketrans(
        {'’': "'", '‘': "'", '“': '"', '”': '"', '–': '-', '—': '-', '。': '.', '、': ','}))
    return ' '.join(value.split())


def model_changes(changes):
    if isinstance(changes, dict):
        changes = ([changes] if 'field' in model_fields(changes, ('field',)) else
                   [dict(field=k, value=v) for k, v in changes.items()])
    if not isinstance(changes, list):
        return changes
    allowed = {model_key(k): k for k in FIELDS}
    edits = {}
    for change in changes:
        if not isinstance(change, dict):
            continue
        pair = model_fields(change, ('field', 'value'))
        field = allowed.get(model_key(pair.get('field')))
        value = pair.get('value')
        # Only a deliberate empty string can remove an existing visual field.
        if field and isinstance(value, str):
            edits[field] = visual_text(value)
    return [dict(field=k, value=v) for k, v in edits.items()]


_MODES = {**{m: m for m in ACTION_MODES}, 'continuous': 'ongoing', 'continuing': 'ongoing',
          'ongoingaction': 'ongoing', 'onging': 'ongoing', 'ongiong': 'ongoing', 'onoging': 'ongoing',
          'repeat': 'ongoing', 'repeating': 'ongoing', 'loop': 'ongoing', 'sustained': 'ongoing',
          'persistent': 'ongoing', '持续': 'ongoing', 'oneshot': 'once', 'single': 'once',
          'silent': 'silence', '保持': 'keep', '停止': 'stop', '静音': 'silence'}
_REPEATING = re.compile(r'\b(?:repeatedly|continuously|continually|nonstop|ongoing|sustained|continuous)\b|持续|不停|反复', re.I)
_SUSTAINED_CUE = re.compile(r'^(?:请)?(?:你(?:和[^，。！？不别停]{1,20})?)?(?:持续|不停地?|一直|反复)')


def normalize_motion(shot, message=''):
    """Repair redundant model fields before strict plan validation."""
    action = shot['action']
    name = shot['action_name'] if isinstance(shot['action_name'], str) else ''
    mode = _MODES.get(model_key(shot['action_mode']))
    if mode in ('stop', 'silence'):
        action = name = ''
    elif not isinstance(action, str):
        return
    elif mode in ('once', 'ongoing') and not action and name:
        action, name = name, ''
    elif mode in ('keep', None):
        # An explicit movement wins over an inherited/default mode. Never
        # invent motion solely because a user mentioned a continuous action.
        if action:
            repeated = _REPEATING.search(action + ' ' + name)
            mode = 'ongoing' if repeated else 'once'
        elif mode == 'keep' or not name:
            mode, name = 'keep', ''
        else:
            return
    if mode == 'once' and action and _SUSTAINED_CUE.match(message.strip()):
        mode = 'ongoing'
    if mode == 'keep':
        shot['conflicts_active'] = False
    if action and (name == action or not name.isascii() or len(name) > 120 or any(c in name for c in '<>|')):
        name = ''  # Optional label. Never discard or transliterate the movement.
    shot.update(action_mode=mode, action=action, action_name=name)


def is_silent(shot, text):
    # A quiet transition or a wordless stop does not latch silence.
    return bool(shot.get('fields', {}).get('active_action_silent')) or (
        not text and (shot.get('action_mode') == 'stop' or shot.get('quiet_transition') is True))


def apply_action(fields, shot):
    """Only structured model decisions drive the single persistent slot."""
    mode, conflict = shot['action_mode'], shot['conflicts_active']
    if mode not in ACTION_MODES or type(conflict) is not bool:
        raise ValueError('Invalid action decision')
    action = english(shot['action'], 'action')
    name = english(shot['action_name'], 'action_name')
    if mode in ('ongoing', 'once'):
        if not action:
            raise ValueError('Describe the action for ongoing or once')
        if name:
            action = name.rstrip(' .') + '. ' + action
    elif action or name or (mode == 'keep' and conflict):
        raise ValueError('keep, silence and stop require empty action and action_name; keep cannot conflict')

    if mode in ('stop', 'ongoing', 'silence') or conflict:
        fields.pop('active_action', None)
        fields.pop('active_action_silent', None)
    if mode == 'silence':
        fields['active_action'] = 'Remain silent with relaxed closed lips.'
        fields['active_action_silent'] = True
    elif mode == 'ongoing':
        fields.pop('pose', None)
        fields['active_action'] = action
    elif mode == 'once':
        if conflict:
            fields.pop('pose', None)
        return action
    return ''


CHAT_CAMERA = ('Stationary eye-level video call camera, straight on. Centered head and shoulders, '
               'face clearly visible, looking into the lens.')


def transition(fields, world):
    """Edit a private copy. The worker commits only after successful publication."""
    home = fields.get('world_return', {k: fields[k] for k in ENVIRONMENT if k in fields})
    for key in (*WORLD_FIELDS, *ENVIRONMENT, 'pose'):
        fields.pop(key, None)
    if not fields.get('active_action_silent'):
        fields.pop('active_action', None)
    if world['op'] == 'exit':
        fields.update(home)
        return
    for key in ('world', 'world_rules', 'camera_mode', *ENVIRONMENT):
        value = english(world[key], f'world.{key}')
        if value:
            fields[key] = value
        elif key not in ('lighting', 'color_grade'):
            raise ValueError(f'Entering a world requires {key} in English')
    fields['world_return'] = home


def staged(fields, cid):
    """Non-world scenes can use the displayed endpoint without opting into a world camera."""
    if fields.get('world'):
        return False
    default = CATALOG.get(cid, {}).get('initial_fields', {}).get('scene')
    return bool(fields.get('pose') or (fields.get('active_action') and not fields.get('active_action_silent'))
                or (fields.get('scene') and fields['scene'] != default))


def motion(shot):
    return bool(shot.get('action') or shot.get('action_mode', 'keep') != 'keep'
                or 'pose' in shot.get('edits', {}))


def framing(fields, *, cut=False):
    # The movement belongs to one shot. Subsequent cuts need an absolute view.
    view = fields.get('framing')
    if not view or fields.get('world'):
        return ''
    if cut:
        return f"Locked camera. {view.rstrip(' .')}. Maintain this framing."
    return ("Static shot, fixed focal length. Keep the exact same face size and position "
            "as the first frame throughout. " + view.rstrip(' .') + '.')


def intent(shot, changing=False):
    # The player has four existing labels. A visual edit is not a camera move.
    if changing or shot.get('reset') or shot.get('changed'):
        return 'scene'
    if shot.get('camera'):
        return 'camera'
    return 'action' if motion(shot) else 'reply'


def plan(before, shot, *, world=None):
    edits = {}
    for index, change in enumerate(shot['changes']):
        key = change['field']
        if key in edits or key not in FIELDS:
            raise ValueError('Duplicate or unknown visual field')
        edits[key] = english(change['value'], f'changes[{index}].value')
    fields = dict(before)
    if world:
        transition(fields, world)
        # A transition owns the set, including restoration on exit.
        for key in ENVIRONMENT:
            edits.pop(key, None)
    elif shot['reset'] and 'world' not in fields:
        fields = {'identity': before['identity']} if 'identity' in before else {}
    # Some plans echo the dedicated pose as the location, or append it
    # verbatim to the current place. Never infer a new set from that echo.
    # Preserve any genuinely different place, even during a pose change.
    if not world and not shot['reset'] and edits.get('pose') and edits.get('scene'):
        place = fields.get('scene', '').rstrip(' .')
        pose = edits['pose'].rstrip(' .')
        scene = edits['scene'].rstrip(' .')
        if pose and (scene == pose or (place and scene == place + '. ' + pose)):
            edits.pop('scene')
    if 'scene' in edits and edits['scene'] != fields.get('scene', ''):
        fields.pop('lighting', None)
    action = apply_action(fields, shot)
    camera = english(shot['camera'], 'camera')
    if not camera or fields.get('world'):
        edits.pop('framing', None)
    for key, value in edits.items():
        if value:
            fields[key] = value
        else:
            fields.pop(key, None)
    if fields.get('world'):
        camera = worldcam.movement(fields, camera)
    # Keep every effective state update for commit, including a final
    # posture. Only actual visual deltas invalidate the appearance scope.
    reset = bool(world) or shot['reset']
    edits = {k: v for k, v in edits.items() if fields.get(k) != before.get(k)}
    return dict(fields=fields, action=action, camera=camera,
                action_mode=shot['action_mode'], conflicts_active=shot['conflicts_active'],
                changed=reset or bool(edits.keys() - {'pose', 'framing'}), reset=reset,
                edits=edits)


def prompt_info(payload, fields, sequence, role, shot=None):
    """Capture the exact shot, never mix an older prompt with the latest global state."""
    info = {k:payload.get(k) for k in ('prompt','size','steps','sampler','frames')}
    mode = shot['action_mode'] if shot else 'keep'
    return dict(info, sequence=sequence, role=role, state=dict(fields), action_mode=mode,
                camera=(shot or {}).get('camera', ''), action=(shot or {}).get('action', ''),
                conflicts_active=shot['conflicts_active'] if shot else False,
                action_source=('new' if mode in ('ongoing','silence') else
                               'inherited' if fields.get('active_action') else 'none'))


def describe(fields, character=None):
    """Use the effective cast for this shot, including silent successors."""
    cast = cast_identity(character) if character else stable_traits(fields.get('identity', ''))
    visual = ''
    if character and character.get('id', '').startswith('guest-'):
        visual = stable_traits(character.get('visual', character['prompt_identity']))
    if fields.get('world'):
        # Bind the effective cast to the moving body on every shot, including
        # restored worlds and idle. Keep reusable world fields independent of cast.
        setting = [worldcam.framing(fields), fields.get('style'),
                   'Upright composition, ground along the bottom edge']
        if 'side' in fields['camera_mode'].lower() and 'locked' in fields['camera_mode'].lower():
            setting.insert(0, 'Upright composition, level horizon, heads above feet, ground along the bottom edge')
        cast = f"The foreground player and on-screen protagonist is {cast or 'the current character'}"
        details = ['Show this lead exactly once as a clearly visible moving body in the same style as the world',
                   'Keep distinctive features readable at player scale, simplifying freely',
                   'Track this body throughout as the surroundings react to its movements',
                   'Clean full-bleed view without HUD or overlays. Scenery alone fills the background']
        details.extend(fields[k] for k in FIELDS if k not in ('style', 'framing') and fields.get(k))
        details += [f"World rules: {fields['world_rules']}", f"Setting: {fields['world']}"]
    else:
        setting = []
        details = [fields[k] for k in FIELDS if k != 'framing' and fields.get(k)]
    return ' '.join(v.rstrip(' .') + '.' for v in [*setting, cast, visual, *details] if v)


def tail(record):
    if record.get('tail'):
        p = ROOT / 'runtime' / record['tail']
        if p.is_file():
            return p


def commit(session, version, cid, fields, image, guest=None):
    # No await between the version check and atomic replace. Never use a
    # session event log to reconstruct state or resurrect an older tail.
    if not valid_cast(cid, guest) or not valid_fields(fields):
        raise ValueError('Invalid character or fields.')
    if load(session)['version'] != version:
        raise ValueError('另一会话已更新画面，请重试。')
    fields = dict(fields, identity=cast_identity(guest or CATALOG[cid]))
    record = dict(version=version+1, preset=cid, fields=fields, guest=guest,
                  tail=image.relative_to(ROOT/'runtime').as_posix() if image else None)
    storage.atomic_json(session.directory / 'shot.json', record)
    return record

