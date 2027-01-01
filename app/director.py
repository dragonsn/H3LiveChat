"""Structured LLM edits and one durable shot per call. Single uvicorn worker."""
from pathlib import Path
import hashlib
import json
import os
import re
import unicodedata
from . import game_player
from . import config, engine, providers, storage, worldcam, h3_prompt, camera as lens
from . import cast, camera_focus, visual_language
from .base_characters import text_catalog
from .identity import name_parts, stable_traits

ROOT = Path(__file__).resolve().parents[1]
SELFTEST = os.getenv('H3_SELFTEST') == '1'
TEXT_LEAD = dict(id='text-lead', name='\u81ea\u5b9a\u4e49\u4e3b\u89d2', prompt_name='Text Lead',
                 prompt_identity='An adult man with short dark hair and a plain shirt',
                 h3_subject='man', aliases=[], image=None, default_language='en',
                 persona='A friendly conversational partner. Follow the role and appearance requested by the user.',
                 visual='Natural expressions and gestures.', initial_fields={}, neutral=True)
PRESET = TEXT_LEAD['id']
CATALOG = text_catalog(json.loads((ROOT/'characters/characters.json').read_text('utf8')))
CATALOG[PRESET] = TEXT_LEAD
# Storage columns, never matched against a user's words or the model's prose.
WARDROBE = ('eyewear', 'hat', 'outfit', 'accessories')
STYLE_FIELDS = ('lighting', 'style', 'color_grade')
ENVIRONMENT = ('scene', *STYLE_FIELDS)
STYLING_FIELDS = (*WARDROBE, *ENVIRONMENT)
# Ambience persists within a world, independently of the home snapshot.
AMBIENCE = ('time_of_day', 'weather', 'ambient_light', 'surroundings')
# A physical override follows this lead across scenes, never across recasts.
DESCRIPTIONS = (*STYLING_FIELDS, *AMBIENCE, 'appearance')
FIELDS = (*STYLING_FIELDS, 'pose', 'framing', *AMBIENCE, 'appearance')
CLOSE_FOCUS_CLEAR = ("Keep the face and lips sharply focused with clear edges in every frame; no motion blur, "
                     "no out-of-focus blur. Clear dry air around the mouth; no breath vapor, no mist, "
                     "no spray, no fog, no smoke.")
PHOTO_SKIN_TEXTURE = ("Natural detailed skin texture with visible pores and fine microtexture; "
                      "no beauty filter, no skin smoothing.")
if config.ref2va():
    from . import character_pack
    CATALOG.update(character_pack.startup_scan(CATALOG, FIELDS))
# The role owns identity. Shot edits cannot silently replace it.
WORLD_FIELDS = ('world', 'world_kind', 'world_rules', 'camera_mode', 'world_return', 'world_title', 'world_camera_default',
                *game_player.FIELDS)
WORLD_LOCAL = (*game_player.FIELDS, *ENVIRONMENT, *AMBIENCE, 'pose', 'framing', 'user_framing',
               'active_action', 'active_action_silent')
STATE_FIELDS = {*FIELDS, *WORLD_FIELDS, 'identity', 'active_action', 'active_action_silent',
                'user_framing', 'user_fields', 'attributes', 'camera', 'actors', 'cast_focus', 'prop_refs', 'pose_view'}


def initialize():
    return providers.client(providers.configuration()[0])


async def close():
    await providers.close()


def legacy_name(name):
    # Older guest profiles stored the visual alone in prompt_identity.
    return name if name.isprintable() and not any(c in name for c in '<>|') else ''


def cast_identity(character):
    identity = character.get('prompt_identity') or ''
    name = legacy_name(character.get('prompt_name') or character.get('name') or '')
    if character.get('id', '').startswith('guest-'):
        identity = stable_traits(identity) if 'visual' in character else ''
        return visual_language.role_identity(identity or name) or 'The lead'
    return identity or name


def active_catalog():
    """Keep public calls isolated without changing the engine's shared catalogue."""
    from . import accounts
    if accounts.guest():
        from .account_gate import PUBLIC
        return PUBLIC
    return CATALOG


def initial_fields(character):
    # Catalogue styling is seeded once. A deleted field stays deleted on resume.
    return normalize_fields(dict(character.get('initial_fields') or {}, identity=cast_identity(character)))


def _previous_subject(before):
    """Match the outgoing name or form, not individual adjectives like 'red'."""
    canonical, _ = name_parts(before.get('identity', ''))
    name = re.split(r'[;:.]|\s+(?:with|wearing|in)\s+', canonical, 1, flags=re.I)[0]
    name = re.sub(r'^(?:a|an|the)\s+', '', name.strip(), flags=re.I)
    terms = [name, before.get('pose', ''), before.get('active_action', '')]
    if ' ' in name and ' of ' not in name.lower():
        terms.append(name.split()[-1])
    phrases = [re.escape(t.rstrip(' .')) for t in terms if t.rstrip(' .')]
    return re.compile(r'\b(?:' + '|'.join(phrases) + r')\b', re.I) if phrases else None


def _recast_value(key, value, old):
    if key == 'framing':
        return recast_view(value)
    if old and old.search(value):
        if key in ('outfit', 'hat', 'eyewear', 'accessories'):
            # A named owner's clothes can still be worn by the new lead.
            owner = r"\b(?:the\s+)?" + old.pattern + r"(?:'s\s+|\s+(?:wears|wearing)\s+)"
            value = re.sub(owner, '', value, flags=re.I)
        if old.search(value):
            return ''
    return value


def recast_fields(before, character):
    """Carry the set and wardrobe across a cut, leaving pose and motion behind."""
    legacy_view = before.get('framing') if 'camera' not in before and not before.get('user_framing') else None
    before = normalize_fields(before)
    if legacy_view and not before.get('world'):
        before['camera'] = lens.direct(before['camera'], recast_view(legacy_view))
    old = _previous_subject(before)

    def setting(source):
        return {key: value for key in (*STYLING_FIELDS, *AMBIENCE) if key in source
                and (value := _recast_value(key, source[key], old))}

    fields = setting(before)
    # Carry user-owned state across cast defaults, including explicit absences.
    owners = [k for k in before.get('user_fields', ()) if k not in ('pose', 'active_action', 'appearance')]
    if character.get('ref') and not before.get('world'):
        # A pack may fill missing styling, never replace a view or an explicit deletion.
        for key, value in (character.get('initial_fields') or {}).items():
            if key in STYLING_FIELDS and key not in owners:
                fields.setdefault(key, value)
    if owners:
        fields['user_fields'] = owners
        fields.update({k: before[k] for k in owners if k in before})
    set_attributes(fields, without_body_pose(before.get('attributes', ())))
    cam = fields['camera'] = before['camera']
    for key in ('default', 'target'):
        if old and key in cam and old.search(cam[key]):
            cam[key] = recast_view(cam[key]) or old.sub('the lead', cam[key])
    if before.get('world'):
        fields.update(world=before['world'], world_return=setting(before['world_return']))
        if 'camera' in before['world_return']:
            camera = fields['world_return']['camera'] = dict(before['world_return']['camera'])
            for key in ('default', 'target'):
                if old and key in camera:
                    camera[key] = old.sub('the lead', camera[key])
        if 'world_kind' in before:
            fields['world_kind'] = before['world_kind']
        for key in game_player.FIELDS:
            if key in before:
                fields[key] = before[key]
        if game_player.occupied(before) and before.get('active_action') and not before.get('active_action_silent'):
            # Vehicle motion belongs to the playable vehicle across driver changes.
            fields['active_action'] = before['active_action']
            if 'active_action' in before.get('user_fields', ()):
                fields.setdefault('user_fields', []).append('active_action')
        if 'world_title' in before:
            fields['world_title'] = before['world_title']
        rules = before['world_rules']
        fields['world_rules'] = old.sub('the lead', rules) if old else rules
    retire_props(fields)
    fields['identity'] = cast_identity(character)
    return cast.recast(before, fields, character)


def guest_profile(role):
    from . import role_cards
    return role_cards.profile(role)


def valid_cast(cid, guest):
    if guest is None:
        return cid in active_catalog()
    return (isinstance(cid,str) and cid.startswith('guest-') and len(cid)==22
            and all(c in '0123456789abcdef' for c in cid[6:]) and guest.get('id')==cid)


def valid_fields(fields):
    if not isinstance(fields, dict) or not fields.keys() <= STATE_FIELDS:
        return False
    if not cast.valid_fields(fields) or not game_player.valid(fields):
        return False
    if 'pose_view' in fields:
        from . import pose_view
        if not pose_view.valid(fields['pose_view']):
            return False
    if 'prop_refs' in fields:
        from . import prop_assets
        if not prop_assets.valid(fields['prop_refs']):
            return False
    if 'camera' in fields and not lens.valid(fields['camera']):
        return False
    owners = fields.get('user_fields', [])
    allowed = (*FIELDS, 'active_action', 'camera') if engine.REF2VA else (*FIELDS, 'active_action')
    if not isinstance(owners, list) or any(k not in allowed for k in owners):
        return False
    attrs = fields.get('attributes', [])
    if not isinstance(attrs, list) or not all(valid_attribute(a) for a in attrs):
        return False
    if 'user_framing' in fields and (fields['user_framing'] is not True
                                     or not isinstance(fields.get('framing'), str)
                                     or not fields['framing'].strip()):
        return False
    for key in (*AMBIENCE, 'appearance'):
        if key in fields:
            value = fields[key]
            if (not isinstance(value, str) or not value.strip() or len(value) > 220
                    or (key == 'appearance' and not value.isascii())
                    or not value.isprintable() or any(c in value for c in '<>|')):
                return False
    if fields.keys().isdisjoint(WORLD_FIELDS):
        return True
    if 'world_camera_default' in fields and not (
            isinstance(fields['world_camera_default'], str) and fields['world_camera_default'].strip()):
        return False
    home = fields.get('world_return')
    if 'world_kind' in fields and fields['world_kind'] not in ('game','film','other'):
        return False
    if 'world_title' in fields and not (isinstance(fields['world_title'], str)
                                        and 0 < len(fields['world_title']) <= 120):
        return False
    return (isinstance(home, dict) and home.keys() <= {*ENVIRONMENT, *AMBIENCE, 'camera'}
            and all(isinstance(v, str) for k, v in home.items() if k != 'camera')
            and ('camera' not in home or (lens.valid(home['camera']) and 'panel' not in home['camera']))
            and all(isinstance(fields.get(k), str) and fields[k].strip()
                    for k in ('world', 'world_rules')) and ('camera' in fields or bool(fields.get('camera_mode'))))


def legacy_versions(record, events):
    """Date existing values only, walking contiguous published snapshots backwards."""
    pending = set(record['fields']) - {'world_return'}
    expected = record['version']
    versions = {}
    for event in reversed(events):
        if event.get('event') != 'segment':
            continue
        state = (event.get('director_prompt') or {}).get('state')
        if event.get('shot_version') != expected or not isinstance(state, dict):
            break
        pending = {k for k in pending if state.get(k) == record['fields'][k]}
        if not pending:
            break
        versions.update(dict.fromkeys(pending, expected))
        expected -= 1
    return versions


def load(session=None):
    from copy import deepcopy
    # Game planning owns an isolated target snapshot, never a live media parent.
    if (record := getattr(session, '_game_planning_record', None)) is not None:
        return deepcopy(record)
    # A new visitor must never inherit another call's identity or latent tail.
    if session is not None:
        path = session.directory / 'shot.json'
        if path.exists():
            record = json.loads(path.read_text('utf8'))
            record['fields'] = metadata_fields(lens.migrate_snapshot(record['fields']))
            from . import role_cards
            cid = record['preset']
            if role_cards.guest_id(cid) and cid != cast.VACANT:
                record['guest'] = role_cards.restore_guest(record, cid, record.get('guest'), record['fields'])
            if not valid_cast(record['preset'], record.get('guest')) or not valid_fields(record['fields']):
                raise ValueError('Invalid session shot')
            actor = active_catalog().get(record['preset'], {})
            if actor.get('temporary') and record.get('portrait_hash') != actor['portrait_hash']:
                # A closed call can outlive several versions of the one slot.
                record['tail'] = None
                record['portrait_changed'] = True
            current = cast.lead(record)
            if 'actors' in record['fields']:
                cast.members(current, record['fields'])
            record['fields']['identity'] = cast_identity(current)
            if 'field_versions' not in record:
                record['field_versions'] = legacy_versions(record, getattr(session, 'events', ()))
            if 'attributes' in record['fields']:
                record['fields']['attributes'] = [scoped_attribute(a) for a in record['fields']['attributes']]
            record['fields'] = normalize_fields(record['fields'])
            ages = record['field_versions']
            ages.pop(lens.RETIRED_MOTION_FIELD, None)
            if any(k in ages for k in lens.LEGACY):
                ages['camera'] = max(ages.get('camera', 0), *(ages.pop(k, 0) for k in lens.LEGACY))
            reconcile_sky(record['fields'], ages)
            return record
    cid = getattr(session, 'cid', None)
    preset = cid if cid in active_catalog() else PRESET
    return dict(version=0, preset=preset, fields=initial_fields(active_catalog()[preset]), tail=None)


def english(value, field='Visual instruction'):
    """Validate protocol boundaries even for replayed or locally constructed shots."""
    if not value.isprintable() or any(c in value for c in '<>|'):
        raise ValueError(f'{field} must be printable without < > |')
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
    # Keep the original words and punctuation when the model used another language.
    if not value.isascii() and any(c.isalpha() and not c.isascii() for c in value):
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
    if action and (name == action or len(name) > 120 or any(c in name for c in '<>|')):
        name = ''  # Optional label. Never discard or transliterate the movement.
    shot.update(action_mode=mode, action=action, action_name=name)


def is_silent(shot, text):
    # A quiet transition or a wordless stop does not latch silence.
    if text and (shot.get('supporting_speaker') or shot.get('acknowledgement')):
        return False  # The lead's silence remains latched.
    return bool(shot.get('fields', {}).get('active_action_silent')) or (
        not text and (shot.get('action_mode') == 'stop' or shot.get('quiet_transition') is True))


def apply_action(fields, shot, *, replace_pose=False):
    """Only structured model decisions drive the single persistent slot."""
    mode, conflict = shot['action_mode'], shot['conflicts_active']
    if mode not in ACTION_MODES or type(conflict) is not bool:
        raise ValueError('Invalid action decision')
    action = english(shot['action'], 'action')
    name = english(shot['action_name'], 'action_name')
    if mode in ('ongoing', 'once'):
        if not action:
            raise ValueError('Describe the action for ongoing or once')
        if name and name.rstrip(' .').casefold() != action.rstrip(' .').casefold():
            action = name.rstrip(' .') + '. ' + action
    elif action or name or (mode == 'keep' and conflict):
        raise ValueError('keep, silence and stop require empty action and action_name; keep cannot conflict')

    # A whole-body beat displaces a held gesture even if the model missed
    # the conflict. Silence alone is not a physical hold.
    if replace_pose and mode == 'once' and not fields.get('active_action_silent'):
        conflict = True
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
        if conflict or replace_pose:
            fields.pop('pose', None)
        return action
    return ''


CHAT_CAMERA = lens.CHAT
STAGE_VIEW = ('Stationary eye-level medium-wide shot. Frame the action in its location from the first frame. '
              'Keep the entire interaction visible in one uninterrupted take.')


def metadata_fields(fields):
    """Normalize missing descriptors without changing camera, cast or field ownership."""
    clean = dict(fields or {})
    if 'identity' in clean and not isinstance(clean['identity'], str):
        clean.pop('identity')
    if 'identity' in clean and not clean['identity'].isascii():
        clean['identity'] = visual_language.role_identity(clean['identity']) or 'The lead'
    for key in DESCRIPTIONS:
        if isinstance(clean.get(key), str) and not clean[key].isascii():
            clean[key] = visual_language.ascii_description(clean[key])
            if not clean[key]:
                clean.pop(key)
    if clean.get('actors') is None:
        clean.pop('actors', None)
    elif isinstance(clean['actors'], dict):
        clean['actors'] = {slot: cast.slot_metadata(slot, spec) for slot, spec in clean['actors'].items()}
    for k in (*ENVIRONMENT, *AMBIENCE, 'appearance', 'world_title', 'world_camera_default', 'world', 'world_rules',
              'camera_mode', 'world_kind'):
        if k in clean and (not isinstance(clean[k], str) or not clean[k].strip()):
            clean.pop(k)
    if isinstance(clean.get('world_return'), dict):
        home = clean['world_return']
        clean['world_return'] = {k:v for k,v in home.items() if k == 'camera' or v is not None}
    if clean.keys().isdisjoint({'world', 'world_title', 'world_return', 'world_kind', 'world_rules'}):
        # Legacy camera hints alone do not imply a world transition.
        default = clean.pop('world_camera_default', None) or clean.get('camera_mode')
        clean.pop('camera_mode', None)
        if default:
            clean.setdefault('camera', dict(default=lens.native(default)))
    else:
        clean.setdefault('world', clean.get('world_title') or 'The current setting')
        clean.setdefault('world_rules', DEFAULT_RULES)
        if clean.get('world_return') is None:
            clean['world_return'] = {}
        if 'camera' not in clean and not clean.get('camera_mode'):
            clean['camera'] = dict(default=CHAT_CAMERA)
    game_player.normalize(clean)
    return clean


DEFAULT_RULES = 'The surroundings respond naturally to the actions in this setting.'


def entry_metadata(world, before):
    """Fill sparse destination descriptions before schema validation and replay."""
    if world.get('op') not in ('enter', 'enter_goal'):
        return world
    result = dict(world)
    def value(key, default):
        item = result.get(key)
        if not isinstance(item, str) or not item.strip():
            result[key] = default
    value('world', before.get('world') or 'The new setting')
    same = result['world'] == before.get('world')
    value('world_rules', (same and before.get('world_rules')) or DEFAULT_RULES)
    value('camera_mode', CHAT_CAMERA)
    value('scene', (same and before.get('scene')) or 'The lead in the requested setting.')
    value('style', before.get('style') or 'Natural detail.')
    value('lighting', '')
    value('color_grade', '')
    if not result.get('kind'):
        result.pop('kind', None)
    return result


def transition(fields, world):
    """Edit a private copy. The worker commits only after successful publication."""
    retire_props(fields)
    _replace_world(fields, entry_metadata(world, fields))


def clear_location(fields):
    """Drop the previous set and its ownership before staging an arrival."""
    for key in WORLD_LOCAL:
        fields.pop(key, None)
    owners = [k for k in fields.get('user_fields', ()) if k not in WORLD_LOCAL]
    if owners:
        fields['user_fields'] = owners
    else:
        fields.pop('user_fields', None)
    # Older plans sometimes filed blocking under character attributes.
    blocking = {'pose', 'posture', 'stance', 'action'}
    set_attributes(fields, [a for a in fields.get('attributes', ())
                            if a['property'].strip().casefold() not in blocking])


def _replace_world(fields, world):
    if game_player.occupied(fields):
        game_player.retire_motion(fields)
    home = fields.get('world_return')
    if home is None:
        home = {k: fields[k] for k in (*ENVIRONMENT, *AMBIENCE) if k in fields}
        # Store settled composition only. Do not reapply queued moves, undo or rack transitions.
        camera = dict(lens.settled(fields)['camera'])
        camera.pop('panel', None)
        camera.pop('reset_view', None)
        if camera != dict(default=CHAT_CAMERA):
            home['camera'] = camera
    for key in (*WORLD_FIELDS, *ENVIRONMENT, 'pose'):
        fields.pop(key, None)
    # A private-library world supplies a reset rig, never an implicit camera edit.
    if engine.REF2VA:
        fields['camera'] = dict(lens.settled(fields)['camera'])
        fields['camera'].pop('reset_view', None)
    else:
        fields['camera'] = dict(default=CHAT_CAMERA)
    if world['op'] == 'exit':
        for key in AMBIENCE:
            fields.pop(key, None)
        owners = set(fields.pop('user_fields', ())) - {*ENVIRONMENT, *AMBIENCE, 'camera', 'pose'}
        if owners:
            fields['user_fields'] = sorted(owners)
        fields.update(home)
        fields['camera'] = dict(home['camera']) if 'camera' in home else dict(default=CHAT_CAMERA)
        return
    clear_location(fields)
    if 'kind' in world:
        fields['world_kind'] = world['kind']
    for key in ('world', 'world_rules', 'camera_mode', *ENVIRONMENT):
        value = english(world[key], f'world.{key}')
        if value:
            fields[key] = value

    if world.get('surroundings'):
        fields['surroundings'] = english(world['surroundings'], 'world.surroundings')
    rig = lens.native(fields.pop('camera_mode'))
    if engine.REF2VA:
        fields['camera']['reset_view'] = rig
    else:
        fields['camera'] = dict(default=rig)
    fields['style'] = static_style(fields['style'])
    fields['world_return'] = home
    game_player.normalize(fields)


def staged(fields, cid):
    """Non-world scenes can use the displayed endpoint without opting into a world camera."""
    if fields.get('world'):
        return False
    default = active_catalog().get(cid, {}).get('initial_fields', {}).get('scene')
    return bool(any(k in fields for k in AMBIENCE) or fields.get('pose') or (fields.get('active_action') and not fields.get('active_action_silent'))
                or (fields.get('scene') and fields['scene'] != default))


def motion(shot):
    return bool(shot.get('action') or shot.get('action_mode', 'keep') != 'keep'
                or 'pose' in shot.get('edits', {}))


_CLOSE = re.compile(
    r'\b(?:close[- ]?up|close (?:two|three|four|group)[- ]shot|tight (?:portrait|head ?shot|face shot)|E?CU|'
    r'(?:face|eyes|head|nose bridge) (?:fills?|filling) (?:the )?(?:frame|screen))\b', re.I)
_FACE_ONLY = re.compile(r'\b(?:extreme close[- ]?up|ECU|close[- ]?up of (?:the )?(?:eyes|face)|'
                        r'(?:face|eyes|head) (?:fills?|filling) (?:the )?(?:frame|screen))\b', re.I)


def close_view(fields):
    return bool(_CLOSE.search(lens.view(lens.read(fields))))


def face_filling(view):
    return bool(_FACE_ONLY.search(view))


HOLD_VIEW = ('One continuous take, fixed focal length. Preserve the opening composition, '
             'subject scale, camera angle and background alignment throughout. No cuts or zoom.')


STATIC_CAMERA = 'Locked-off camera.'
RESET_VIEW = 'Reframe smoothly from the opening image to this tripod-mounted view, then hold. '
LOCK_VIEW = ('Tripod-mounted, fixed focal length. One continuous image of the same lead. '
             'Keep subject scale, viewpoint and background alignment constant throughout.')


def text_reset(visual):
    """On a fresh text root, describe the locked destination without an imaginary parent."""
    camera, sep, rest = visual.partition('\n')
    prefix = 'Throughout the take: '
    if camera.startswith(prefix + RESET_VIEW):
        camera = prefix + camera.removeprefix(prefix + RESET_VIEW)
        camera = camera.replace('Tripod-mounted, fixed focal length.', 'Fixed viewpoint and focal length.')
        camera = camera.replace('constant after settling.', 'constant throughout.')
    return camera + sep + rest


def normalize_fields(fields):
    result = lens.settled(metadata_fields(fields))
    cam = result['camera']
    if engine.REF2VA and cam.get('locked'):
        cam['default'] = endpoint_view(cam['default'])
    if 'user_fields' in result:
        owners = sorted(set(result.pop('user_fields')) - {'framing'})
        if owners:
            result['user_fields'] = owners
    if 'style' in result:
        result['style'] = static_style(result['style'])
    if 'world_return' in result:
        home = result['world_return'] = dict(result['world_return'])
        if 'style' in home:
            home['style'] = static_style(home['style'])
    return result


_CAMERA_STYLE = re.compile(
    r'\bhand[- ]?held(?: (?:phone|smartphone|selfie[- ]style|selfie|camera))?(?: (?:framing|shot|sway|footage))?\b'
    r'(?! microphone)|\b(?:tracking|following|panning|zooming) (?:the lead|turns|movement|camera|shot)\b[^,;.!]*|'
    r'\b(?:(?:the )?camera )?(?:reframes?|moves? (?:\w+ ){0,3}closer|'
    r'pushes in|pulls back|zooms? (?:in|out)|dollies (?:in|out))\b[^,;.!\n]*', re.I)


def static_style(text):
    text, count = _CAMERA_STYLE.subn('', text)
    text, aspect = re.subn(
        r'\b(?:with\s+)?(?:anamorphic\s+)?(?:wide[- ]?screen|portrait|landscape|vertical|horizontal)'
        r'(?:\s+\d+:\d+)?\s+(?:composition|framing|aspect ratio)\b', '', text, flags=re.I)
    text, geometry = re.subn(
        r'\b(?:(?:the )?camera (?:pans?|orbits?|tracks?|tilts?|sways?|shakes?)\b[^,;.!]*|'
        r'(?:locked(?:-off)?|static|fixed|tracking|shaky|moving) camera|'
        r'(?:medium|wide|full[- ]body|tight|close[- ]up|side|rear|overhead) (?:shot|view|framing)|'
        r'(?:tight )?close[- ]up|(?:slow )?(?:push[- ]in|pull[- ]back|zoom (?:in|out)))\b', '', text, flags=re.I)
    count += geometry + aspect
    if not count:
        return text
    text = re.sub(r'\s*[,;]\s*(?=[,;.]|$)', '', text)
    text = re.sub(r'\s+\.|(?<=\.)\s*\.', '.', text)
    text = re.sub(r'\s+([,;])', r'\1', text)
    return ' '.join(text.lstrip(' ,;.').split())


SETTLE = ('Complete the move before the final second. Stop smoothly and hold a locked-off '
          'viewpoint and fixed focal length through the last frame.')
STILL = ('From the first frame the lead holds the body still in place through the last frame. '
         'Only subtle breathing, blinking and necessary lip sync.')


_DEPTH_MOTION = re.compile(
    r'\b(?:walk|run|step|stride|move)\w*\s+(?:forward|backward|towards?|away|closer)\b', re.I)


def camera_line(fields, action='', *, moving_lead=False, lead=''):
    geometry = _camera_geometry(fields, action, moving_lead=moving_lead)
    focus = camera_focus.cue(fields, lead) if fields.get('camera', {}).get('focus') else ''
    return ' '.join(filter(None, (geometry, focus)))


def _camera_geometry(fields, action, *, moving_lead):
    cam = lens.read(fields)
    vehicle = game_player.occupied(fields)
    if vehicle and not (cam.get('locked') or cam.get('path') or cam.get('cuts')):
        return worldcam.framing(fields)
    target = (lens.view(cam).rstrip('.') if vehicle else lens.geometry(lens.view(cam))) + '.'
    path = cam.get('path')
    if cam.get('cuts'):
        opening = lens.geometry(cam.get('opening') or 'Start in the established view.')
        return opening + '. Hold each view stationary between cuts and after the last cut.'
    if path:
        target = re.sub(r'^(?:locked(?:-off)?|fixed|stationary|static)\s+', '', target, flags=re.I)
        move = path if target[:-1].casefold() in path.casefold() else f'Target view: {target} {path}'
        step, total = cam.get('progress', (1, 1))
        if total > 1:
            move = f'One continuous move over {total} segments. Segment {step} of {total}. Overall route: {move}'
            if step < total:
                return f'{move} Cover only this fraction of the route and keep moving into the next segment.'
            move += ' Continue from the displayed position to finish the remaining fraction.'
        return move.rstrip(' .') + '. ' + SETTLE
    if vehicle:
        return f'Camera: {target} Hold this framing relative to the vehicle.'
    if rear := lens.rear_player_view(fields):
        return (f'Camera: {rear}. Keep the same distance behind the player through each turn, '
                'with the path ahead in view.')
    if cam.get('locked'):
        target = re.split(r'[,;.]?\s+(?:tracking|following|panning|zooming)\b', target, 1, flags=re.I)[0].rstrip('.') + '.'
        if engine.REF2VA and moving_lead:
            return f'Camera: locked-off {target} Fixed viewpoint and focal length as the lead moves.'
        # Constant subject size would require tracking a lead walking toward the lens.
        if _DEPTH_MOTION.search(action) or _DEPTH_MOTION.search(fields.get('active_action', '')):
            return (f'Camera: locked-off {target} Tripod-mounted, fixed focal length. '
                    'Keep viewpoint and background alignment constant as the lead moves in depth.')
        detail = ' A single face stays at the same scale against a continuous background.' if close_view(fields) else ''
        return f'Camera: locked-off {target} {LOCK_VIEW}{detail}'
    if fields.get('world'):
        return worldcam.framing(fields)
    return 'Camera: ' + target


_FACE = re.compile(r'\b(?:eyes?|brows?|eyebrows?|eyelids?|lashes|face|facial|cheeks?|'
                   r'lips?|mouth|chin|hair|nose|beard|head|neck|shoulders?|smil\w*|blink\w*|wink\w*|'
                   r'nod\w*|gaze\w*|breath\w*|frown\w*|whisper\w*|silent)\b', re.I)
_BODY = re.compile(r'\b(?:full[- ]body|head to (?:toe|feet)|feet|legs?|foot|shoes?|'
                   r'stand\w*|walk\w*|run\w*|jump\w*|desk|floor|stage|room|build|stature)\b', re.I)


def face_detail(text):
    """Project free-form traits or choreography without mutating persistent state."""
    return '. '.join(part for part in re.split(r'[.,;]\s*|\s+and\s+', text.strip())
                     if _FACE.search(part) and not _BODY.search(part))


# Framing is owned by the camera, independently of performance.
FULL_VIEW = 'Full-body view from head to feet with room for movement.'
WARDROBE_VIEW = 'Waist-up shot with ample headroom, the entire head and upper body clearly visible.'
_HEAD_ONLY = re.compile(r'\b(?:head[- ]?shot|head[- ]and[- ]shoulders|shoulders?[- ]up|forehead to chin)\b', re.I)
_OUTFIT_HAT = re.compile(
    r'(?:,? and| with|,) (?:a |an |the )?(?:(?!(?:and|with|or)\b)[\w-]+ ){0,5}(?:cap|hat)(?=\.?$)', re.I)
_PARTIAL = re.compile(
    r'\b(?:(?:waist|chest|bust|shoulders?|hips?|knees?)[- ]up|above (?:the )?waist|'
    r'(?:from (?:the )?)?(?:waist|chest|knees?) (?:upwards?|and above)|half[- ](?:body|length)|upper[- ]body|medium(?:[- ]close)? (?:shot|view)|'
    r'head[- ]and[- ]shoulders|headshot|portrait shot|mid[- ]shot|medium (?:two|three|four|group)[- ]shot)\b', re.I)
_FULL = re.compile(
    r'\b(?:full[- ](?:body|length)|head[- ]to[- ](?:toe|feet)|entire (?:figure|body)|'
    r'wide(?:[- ]long)? (?:(?:two|three|four|group)[- ])?(?:shot|view))\b', re.I)
# A visible foot or shoe can affect projection without starting a new routine.
_BODY_ACTION = re.compile(
    r'\b(?:danc(?:e[sd]?|ing)|choreograph\w*|jump\w*|leap\w*|hop(?:s|ping)?|'
    r'run(?:s|ning)?|walk\w*|strid\w*|step(?:s|ping)?|kick\w*|fight\w*|climb\w*|crawl\w*|swim\w*|'
    r'squat\w*|workout|exercise|footwork|full[- ]?body|kneel\w*|crouch\w*|'
    r'ballet|waltz\w*|tango|tai[- ]?chi|martial arts|'
    r'sprint\w*|jog\w*|skat(?:e[sd]?|ing)|lunges?|cartwheel\w*|stand(?:s|ing)? up|sit(?:s|ting)? down|'
    r'turn(?:s|ing)? (?:around|in a circle)|somersault\w*|gymnastics|boxing)\b', re.I)
_WHOLE_BODY = re.compile(_BODY_ACTION.pattern +
    r'|\b(?:spin(?:s|ning)?|twirl\w*|legs?|feet|foot|shoes?|football|soccer|basketball|tennis)\b', re.I)
_GESTURE = re.compile(r'\b(?:wav(?:e[sd]?|ing)|gestur\w*|stretch\w*|bow(?:s|ing)?|arms?|torso|hips?|sway\w*)\b', re.I)
_LOCK = re.compile(r'\b(?:fixed|locked|stationary|static|motionless|tripod|no camera movement)\b', re.I)
_HOLD = re.compile(r'\b(?:same framing|preserve (?:the )?(?:opening )?composition|'
                   r'unchanged view|no movement|maintain (?:the )?current framing)\b', re.I)
_IN = re.compile(r'\b(?:zoom(?:s|ing)?|push(?:es|ing)?|doll(?:y|ies|ying)|mov(?:e|es|ing)) (?:in\b|closer)|\btighten\w*\b', re.I)
_OUT = re.compile(r'\b(?:zoom(?:s|ing)? out|pull(?:s|ing)? back|doll(?:y|ies|ying) (?:back|out)|widen\w*)\b', re.I)
_IMMOBILE = re.compile(r'\b(?:remain(?:s|ing)?|stay(?:s|ing)?|sit(?:s|ting)?|stand(?:s|ing)?) '
                       r'(?:completely |perfectly )?(?:motionless|still|seated|immobile)\b', re.I)
_LEGACY_LOCK = re.compile(r'^(?:same framing|(?:maintain|preserve|hold|keep) (?:the )?'
                          r'(?:(?:same|current|opening) )?(?:framing|composition)|'
                          r'one continuous take|fixed focal length|no cuts or zoom)\b', re.I)
_STATIC_POSE = re.compile(r'\b(?:seated|sitting|lying|kneeling|motionless|immobile|still|planted|crossed|folded)\b', re.I)


FOLLOW_BODY = 'One continuous take. Keep the entire moving figure in view.'


def narrow(view):
    return bool(_CLOSE.search(view) or _PARTIAL.search(view))


def matches_crop(view, crop):
    """Preserve specific angles and subject detail within a requested scale."""
    if crop == 'reset':
        return not view
    if crop == 'wide':
        return bool(_FULL.search(view) and not narrow(view))
    if crop == 'full':
        return bool(_FULL.search(re.sub(r'\bwide (?:shot|view)\b', '', view, flags=re.I)) and not narrow(view))
    if _FULL.search(view):
        return False
    if crop == 'inward':
        return narrow(view)
    if crop in ('close', 'long'):
        return bool(_CLOSE.search(view))
    if _CLOSE.search(view):
        return False
    if crop == 'waist':
        return bool(re.search(r'\b(?:waist|half[- ]body|upper[- ]body)\b', view, re.I))
    return bool(re.search(r'\b(?:medium|mid)[- ](?:(?:two|three|four|group)[- ])?(?:shot|view)\b', view, re.I))


def conflicting_path(camera, crop):
    target = camera_target(camera)
    if crop == 'reset':
        return True
    if narrow(target) or _FULL.search(target):
        return not matches_crop(target, crop)
    return bool((_OUT.search(camera) and crop in ('close', 'long', 'inward'))
                or (_IN.search(camera) and crop in ('full', 'wide')))


def wardrobe_edit(edits):
    # A property delta can also change the cast's visible traits. Never
    # condition that shot on a conflicting portrait or previous layout.
    return 'attributes' in edits or any(key in edits for key in WARDROBE)


def camera_target(camera):
    # Do not mistake the starting crop of an explicit pullback for its endpoint.
    return re.split(r'\b(?:until|ending (?:at|in)|to (?:a |the )?)\b', camera, flags=re.I)[-1]


# A crop can outlive several casts. Extract geometry even if the named
# subject no longer matches the immediately preceding identity.
_GEOMETRY = re.compile(
    r'\b(?:telephoto(?: lens)?|extreme|tight|medium|wide(?= (?:shot|view|full|angle))|long shot|establishing|macro|'
    r'frontal|front[- ]facing|from (?:above|below|behind)|'
    r'straight[- ]on|three[- ]quarter|3/4|side|profile|rear|overhead|top[- ]down|'
    r'(?:high|low|dutch)[- ]angle|eye[- ]level|cent(?:ered|red)|(?:left|right) third|'
    r'close[- ]?up|E?CU|MCU|shot|view|portrait|headshot|(?:fixed|locked|static) camera|'
    r'with room for movement|'
    + _PARTIAL.pattern + '|' + _FULL.pattern + r')\b', re.I)
_CROP_DETAIL = re.compile(r'\b(?:eyes(?: and nose bridge)?|face|head) fill(?:s|ing)? the frame\b', re.I)


def recast_view(view):
    if not view or view in (CHAT_CAMERA, FULL_VIEW):
        return view
    # Keep punctuation and wording on already neutral endpoints.
    if not _CROP_DETAIL.sub('', _GEOMETRY.sub('', view)).strip(' ,.-'):
        return view
    terms = [m[0] for m in _GEOMETRY.finditer(view)]
    if _CLOSE.search(view) and not _CLOSE.search(' '.join(terms)):
        terms.append('close-up')
    return ' '.join(terms) + '.' if terms else ''


def angle_view(fields, angle):
    """Change one camera axis without carrying a scene or subject into the endpoint."""
    view = lens.geometry(lens.effective_view(fields))
    discard = (r'frontal|front[- ]facing|from behind|straight[- ]on|three[- ]quarter|3/4|side|profile|rear'
               if angle == 'rear' else r'(?:high|low|dutch)[- ]angle|eye[- ]level|from (?:above|below)|overhead|top[- ]down')
    retained = [m[0] for m in _GEOMETRY.finditer(view) if not re.fullmatch(discard, m[0], re.I)]
    return ' '.join([angle.capitalize(), *retained]).rstrip('.') + '.'


def endpoint_view(view):
    # A camera outlives the move and the set. Recover the composition when
    # the planner puts the path in both camera and framing.
    if _IN.search(view) or _OUT.search(view) or re.search(r'\b(?:pans?|orbits?|tilts?|dollies)\b', view, re.I):
        parts = re.split(r'\b(?:until|ending (?:at|in)|to (?:a |the )?)\b', view, 1, flags=re.I)
        if len(parts) == 2 and _GEOMETRY.search(parts[1]):
            view = parts[1]
        elif _OUT.search(view):
            view = recast_view(view) or 'Wide full-body shot with surroundings visible.'
        elif _IN.search(view):
            view = recast_view(view) or 'Close-up, face fills the frame.'
        else:
            view = recast_view(view) or 'Settled view at the current angle.'
    return re.sub(r'\s+with (?:the |a )?[^.,]+? and (?:the )?surroundings visible\b',
                  ' with surroundings visible', view, flags=re.I)


def recast_edits(shots, before):
    """The same director response can echo the old state back into the cut."""
    old = _previous_subject(before)
    for shot in shots:
        changes = []
        for edit in shot['changes']:
            if edit['field'] in shot.get('explicit_fields', ()):
                changes.append(edit)
                continue
            value = _recast_value(edit['field'], edit['value'], old)
            if value or not edit['value']:  # retain explicit removals
                changes.append(dict(edit, value=value))
        shot['changes'] = changes
        camera = shot['camera']
        if old and old.search(camera) and 'framing' not in shot.get('explicit_fields', ()):
            # Substituting a name would leave the outgoing anatomy as a target.
            move = _IN.search(camera) or _OUT.search(camera)
            shot['camera'] = move[0] + '.' if move else 'Frame the lead.'
        if old and not shot.get('user_action') and (old.search(shot['action']) or old.search(shot['action_name'])):
            shot.update(action_mode='keep', action='', action_name='', conflicts_active=False)


# Recognize motion from choreography across dialogue, idle and split windows.
# A space hint can additionally help with blocking on the directed window.
_PERFORMANCE = re.compile(
    r'\b(?:danc(?:e[sd]?|ing)|(?:spin(?:s|ning)?|twirl\w*|turn(?:s|ing)?) (?:once|around|in place|in a circle)|'
    r'spin(?:s|ning)?(?=[.!]|$)|step(?:s|ping)? (?:forward|backwards?)|'
    r'walk(?:s|ing)?|strid(?:es?|ing)|run(?:s|ning)?|jog\w*|jump\w*|kick\w*|squat\w*|work[- ]?out|'
    r'exercis(?:e[sd]?|ing)|tai[- ]?(?:chi|ji)(?:quan)?|martial arts|balance[sd]?|balancing|'
    r'lunges?|footwork|sprints?|(?:shifts?|transfers?) (?:the |her |his |their )?weight|'
    r'(?:taps?|stomps?|plants?) (?:the |both |her |his )?(?:feet|foot))\b', re.I)


def physical_motion(*actions):
    """Recognize a performance from action prose, independent of shot hints."""
    return any(_PERFORMANCE.search(action) for action in actions if action)


def resolve_pose(fields, action, edits, *, full_body=False):
    # Visibility and blocking never feed back into the camera.
    held = performance(fields.get('active_action', ''))
    action = performance(action)
    if (held and action and not fields.get('active_action_silent')
            and 'active_action' not in fields.get('user_fields', ()) and (
            (_IMMOBILE.search(held) and _WHOLE_BODY.search(action)) or
            (_IMMOBILE.search(action) and _WHOLE_BODY.search(held)))):
        fields.pop('active_action', None)
        held = ''
    body = ' '.join((held, action))
    pose = performance(fields.get('pose', ''))
    moving = full_body or _WHOLE_BODY.search(body) or physical_motion(body)
    if ('pose' not in fields.get('user_fields', ()) and (moving or _GESTURE.search(body))
            and _STATIC_POSE.search(pose) and (
            moving or re.search(r'folded|crossed|immobile|motionless', pose, re.I))):
        # A one-off may specify its landing. Store that endpoint, but do not
        # describe a static end pose as simultaneous with the action.
        if not (action and not held and 'pose' in edits):
            fields.pop('pose')


# The director writes English choreography. Keep intact clauses and remove
# only the mechanics outside a partial view. Never write this text to fields.
_LOWER = re.compile(
    r'\b(?:legs?|knees?|feet|foot(?:work)?|ankles?|heels?|toes?|thighs?|calves|shins?|'
    r'shoes?|boots?|stance|strides?|kicks?|kicking|floor|ground|kneel\w*|tiptoes?|footfalls?|steps?|stepping|lunges?|lunging|'
    r'shoulder[- ]width|on (?:the )?(?:wet )?sand)\b', re.I)
_ACTOR = re.compile(r'^(?:(?:the )?(?:lead|player|performer|person|character)|she|he|they)\s+', re.I)
_UPPER = re.compile(r'\b(?:hands?|arms?|palms?|fingers?|fists?|wrists?|torso|chest|elbows?|shoulders?|'
                    r'head|face|eyes?|gaze|weight)\b', re.I)


def visible_clause(part):
    """Separate concurrent actions before trimming a lower-body modifier."""
    # Leave coordinated upper-body words intact unless their shared clause
    # includes a hidden action. A visible modifier can follow a hidden one.
    part = re.sub(r'\s+with\s+(?:the |both |one |her |his )?(?:feet|foot|knees?|legs?)\b'
                  r'(?:(?!\s+(?:and|while|as|with)\s+).)*', '', part, flags=re.I)
    if not _LOWER.search(part):
        return part
    pieces = re.split(r'\s+(and|while|as|with|then)\s+', part, flags=re.I)
    kept = []
    for index in range(0, len(pieces), 2):
        piece = pieces[index]
        if _LOWER.search(piece):
            # Keep the weight transfer, balance or reach preceding a foot position.
            prefix = re.split(r'\s+(?:between|over|from|onto|on|through|in|by|to)\s+', piece, 1, flags=re.I)[0]
            if _UPPER.search(prefix) or re.search(r'\b(?:balanc\w*|walk\w*|danc\w*|stand\w*)\b', prefix, re.I):
                piece = prefix
        if not _LOWER.search(piece):
            if kept:
                kept.append(pieces[index - 1])
            kept.append(piece)
    return ' '.join(kept)


_STEP_DIRECTION = r'(?:back(?:wards?)?|forwards?|(?:sideways )?(?:to (?:the |her |his |their )?)?(?:left|right))'
_COUNTED_STEPS = re.compile(
    r'\b(take|takes|taking) (a|one|two|three|four|five|six|seven|eight|nine|ten|\d+) '
    r'((?:small |short |quick |slow |large |long |deliberate |careful |steady |single )*)'
    r'(?:steps? (' + _STEP_DIRECTION + r')|(backwards?|forwards?|left|right) steps?)\b', re.I)


def _visible_steps(match):
    verb, count, pace, after, before = match.groups()
    move = {'take': 'move', 'takes': 'moves', 'taking': 'moving'}[verb.lower()]
    if verb[0].isupper():
        move = move.capitalize()
    count = 'one' if count.lower() == 'a' else count
    unit = 'beat' if count.lower() in ('one', '1') else 'beats'
    return f'{move} {after or before} in {count} {pace}{unit}'


def upper_motion(text):
    """Keep visible motion, including the visible rhythm of lower-body actions."""
    if not _LOWER.search(text) and not re.search(r'\b(?:squat|crouch)\w*\b', text, re.I):
        return text
    text = re.sub(r'\brhythm of squats?,?\s+(?:rising and sinking|sinking and rising)\b',
                  'rise and fall', text, flags=re.I)
    text = re.sub(r'\b(?:performs?|does) (?:one|a(?: single)?) (?:deep )?squat\b',
                  'lowers and raises the torso once', text, flags=re.I)
    text = re.sub(r'\b(?:performs?|does|repeats?) (?:deep )?squats\b',
                  'lowers and raises the torso repeatedly', text, flags=re.I)
    text = re.sub(r'\bsquats? (?:down )?in rhythm and rises\b',
                  'lowers and raises the torso in rhythm', text, flags=re.I)
    text = re.sub(r'\b(?:squats?|crouches)(?: down)?(?: low (?:to the ground|on the floor)|(?= with ))',
                  'lowers the torso', text, flags=re.I)
    text = re.sub(r'\bkneels?(?: down)? (?:on|onto) (?:one|a single) knee\b',
                  'lowers the torso and settles low on one side', text, flags=re.I)
    text = re.sub(r'\b(?:stamps?|stomps?) (?:the |her |his |their )?(left|right) foot\b',
                  r'jolts the \1 side of the torso downward', text, flags=re.I)
    if re.search(r'\b(?:rises|stands up)\b', text, re.I):
        text = re.sub(r'\b(?:squats?|crouches)(?: down)?\b', 'dips down', text, flags=re.I)
    text = re.sub(r'\b(?:squats?|crouches)(?: down)?\b', 'dips down and rises', text, flags=re.I)
    text = re.sub(r'\b(?:squatting|crouching)\b', 'lowering the torso', text, flags=re.I)
    text = re.sub(r'\band stands up\b', 'and rises', text, flags=re.I)
    text = re.sub(r'\s+and rising to stand\b', '', text, flags=re.I)
    # Cropping the legs must retain the direction and rhythm of a displacement.
    text = _COUNTED_STEPS.sub(_visible_steps, text)
    text = re.sub(r'\b(?:feet|legs) (?:step|move) in rhythm\b',
                  'The torso sways in rhythm', text, flags=re.I)
    text = re.sub(r'\b(?:steps?|lunges?) (' + _STEP_DIRECTION + r')\b',
                  r'moves \1', text, flags=re.I)
    text = re.sub(r'\b(land(?:s|ing)?(?: \w+ly)?) (?:back )?on (?:both |her |his |their )*feet\b',
                  r'\1', text, flags=re.I)
    text = re.sub(r'\b(jump(?:s|ing)?|leap(?:s|ing)?|spring(?:s|ing)?)( straight up)? (?:from|off) the ground\b',
                  r'\1\2', text, flags=re.I)
    text = re.sub(r'\b(?:stepping|lunging)\b', 'moving', text, flags=re.I)
    text = re.sub(r'\b(?:with )?alternating kicks and (?:arm swings|swinging arms)\b',
                  'while swinging both arms', text, flags=re.I)
    sentences = []
    for sentence in re.split(r'(?<=[.!?])\s+', text):
        if not _LOWER.search(sentence):
            sentences.append(sentence.rstrip(' ,.') + '.')
            continue
        subject = _ACTOR.match(sentence)
        body = sentence[subject.end():] if subject else sentence
        kept = []
        for part in re.split(r'[,;]\s*', body.rstrip(' .')):
            part = re.sub(r'^and\s+', '', part.strip(), flags=re.I)
            if _LOWER.search(part):
                part = visible_clause(part)
            part = re.sub(r'^(?:then |and )(?=\w)', '', part, flags=re.I) if not kept else part
            part = part.strip(' ,.')
            if part and not _LOWER.search(part):
                kept.append(part)
        if kept:
            body = ', '.join(kept)
            if len(kept) == 2 and re.match(r'(?:turns|extends|guides|swings|raises|lowers|rolls|sweeps|rises)\b', kept[-1]):
                body = ', '.join(kept[:-1]) + ' and ' + kept[-1]
            if subject and not re.match(r'(?:both|her|his|their|the)\b', body, re.I):
                # A surviving participle can become the first verb after cropping.
                if re.match(r'\w+ing\b', body) and not re.match(r'(?:swing|spring|bring|sing)\b', body):
                    body = ('are ' if subject[0].strip().lower() == 'they' else 'is ') + body
                body = subject[0] + body
            sentences.append(body[:1].upper() + body[1:] + '.')
    result = ' '.join(sentences)
    if _UPPER.search(result) or physical_motion(result):
        return result
    # Infer a visible effect only when all of the mechanics were cropped.
    if re.search(r'\b(?:knees?|kneeling|lunges?)\b', text, re.I):
        return 'The torso dips and rises with the movement.'
    if re.search(r'\b(?:taps?|tapping|stomps?)\b', text, re.I):
        return 'Small rhythmic pulses travel through the torso with each beat.'
    if re.search(r'\bkick\w*\b', text, re.I):
        return 'The torso tilts and recovers with each sharp extension.'
    if re.search(r'\b(?:steps?|footwork|shifts?|alternat\w*|strides?)\b', text, re.I):
        return 'The torso shifts from side to side with the weight transfer.'
    if not result and re.search(r'\b(?:plants?|braces?|stands?)\b', text, re.I):
        return 'The torso steadies as the lead settles into position.'
    if not result and _LOWER.search(text):
        return 'The upper body adjusts to maintain balance.'
    return result


def visible_motion(fields, text):
    view = lens.view(lens.read(fields))
    if not text or not narrow(view):
        return text
    if 'actors' in fields and close_view(fields):
        from . import cast_direction
        # Facial projection loses the actor attached to the other half of
        # an exchange, and can discard the entire gesture in a detail shot.
        if not cast_direction.portrait_frame(fields, view):
            return text if _LOWER.search(view) else upper_motion(text)
    if _FACE_ONLY.search(view) and physical_motion(text):
        movement = 'The eyes move' if re.search(r'\beyes\b', view, re.I) else 'The face moves'
        if re.search(r'\btai[- ]?(?:chi|ji)', text, re.I):
            return f'Tai chi. {movement} with each slow weight shift and turn.'
        if re.search(r'\bdanc\w*', text, re.I):
            return ('The eyes move with the sway of the dance.' if 'eyes' in movement else
                    'The face sways with the rhythm of the dance.')
        if re.search(r'\bsquat\w*|workout', text, re.I):
            return 'Workout. A steady rise and fall remains visible in the facial crop.'
        if re.search(r'\b(?:spin|turn)\w*', text, re.I):
            return f'{movement} through the turn.'
        if re.search(r'\b(?:walk|stride|step)\w*', text, re.I):
            return f'{movement} with the walking rhythm.'
        if re.search(r'\b(?:balance|balances|balancing)\b', text, re.I):
            return 'The gaze steadies as the lead holds balance.'
        if _LOWER.search(text):
            return f'{movement} with the weight transfer.'
    if engine.REF2VA or _LOWER.search(text) or physical_motion(text):
        return upper_motion(text)
    return face_detail(text) if close_view(fields) else text


def intent(shot, changing=False):
    # The player has four existing labels. A visual edit is not a camera move.
    if changing or shot.get('reset') or shot.get('changed'):
        return 'scene'
    if lens.directed(shot):
        return 'camera'
    return 'action' if motion(shot) else 'reply'


def stage_action(item, before, world, cutscene):
    """Resolve automatic travel against the immediately preceding result."""
    if item.get('user_action'):
        return item
    if item.get('user_action') is False:
        # A full performance marked as automatic can compete with the current
        # routine or replay one after stop. Keep small beats and scene staging.
        owned = 'active_action' in before.get('user_fields', ())
        summary = item.get('summary') or {}
        if (engine.REF2VA and item['action_mode'] in ('once', 'ongoing')
                and not (world or cutscene or item.get('reset'))
                and all(e['field'] == 'framing' for e in item['changes'])
                and physical_motion(item['action'])):
            return dict(item, action_mode='keep', action='', action_name='', conflicts_active=False,
                        summary=dict(summary, full_body=False))
        if owned and (item['action_mode'] in ('ongoing', 'silence', 'stop') or item['conflicts_active']):
            return dict(item, action_mode='keep', action='', action_name='', conflicts_active=False)
    if item.get('action_mode') == 'stop':
        return item
    held = before.get('active_action')
    if not (world or cutscene):
        # Plain location changes can also arrive as world.keep.
        if not held or not any(e['field'] == 'scene' and e['value'] != before.get('scene')
                               for e in item['changes']):
            return item
    # Incompatible staging must not compete with the live action even for
    # one window. Compatible beats remain visible only in their own shot.
    incompatible = held and (item['conflicts_active'] or item['action_mode'] == 'ongoing')
    if incompatible or (world and world['op'] == 'exit') or not item['action'].strip():
        return dict(item, action_mode='keep', action='', action_name='', conflicts_active=False)
    return dict(item, action_mode='once', conflicts_active=False)


def next_versions(previous, before, after, revision):
    """Only real deltas advance a field. A split line or idle never refreshes its age."""
    return {k: revision if before.get(k) != v else previous.get(k, 0)
            for k, v in after.items() if k != 'world_return'}


def summarize(fields, before, versions, summary, action, camera, edits):
    """Apply extractive LLM decisions once. No second description reaches the renderer."""
    sources = dict(fields, action=action, camera=camera)
    ages = next_versions(versions, before, sources, max(versions.values(), default=0)+1)
    protected = set(edits).union(fields.get('user_fields', ()))
    for item in summary.get('remove', []):
        key, winner, fragment = (item[k] for k in ('field', 'winner', 'fragment'))
        value = fields.get(key, '')
        if (not isinstance(value, str) or not fragment.strip() or value.count(fragment) != 1 or not sources.get(winner)
                or ages[key] >= ages[winner] or key in protected or key == 'framing'):
            continue
        if winner in ('action', 'camera') and key != 'pose':
            continue  # A one-window instruction cannot rewrite the set.
        # Preserve the named cast, wardrobe and location even across stylistic changes.
        new = ' '.join(value.replace(fragment, '').split()).strip(' ,;.')
        if not new and key in ('outfit', 'eyewear', 'hat', 'accessories', 'scene', 'style'):
            continue
        edits[key] = new
        if new:
            fields[key] = new
        else:
            fields.pop(key, None)


_COLORS = (r'red|orange|yellow|green|blue|purple|violet|pink|brown|black|white|gr[ae]y|'
           r'gold(?:en)?|silver|crimson|scarlet|teal|cyan|magenta|turquoise|indigo|amber')


ATTRIBUTE_SCOPES = ('scene_prop', 'character', 'persistent')
# Bare "cup" and "brush" can be verbs in legacy actions. Match them only in noun targets.
_LEGACY_PROP = r'mic(?:rophone)?s?|pianos?|tea[ -]?cups?|mugs?|(?:calligraphy |writing |ink |paint ?)brush(?:es)?'
_PROP = re.compile(rf'\b(?:{_LEGACY_PROP}|cups?|brush(?:es)?)\b', re.I)
_WORN = re.compile(r'\b(?:hats?|caps?|glasses|eyewear|earrings?|necklaces?|rings?|bracelets?|'
                   r'jewel(?:ry|lery)|gowns?|dresses|dress|shirts?|coats?|jackets?|robes?|'
                   r'outfits?|shoes?|hair|eyes?|skin|lips?)\b', re.I)
_PRESENCE = ('held', 'present', 'visible', 'worn', 'equipped', 'carried')
_TRUE = ('yes', 'true', 'on')


def scoped_attribute(item):
    """Migrate identifiable legacy records without guessing the lifetime of unknown effects."""
    if 'scope' in item:
        return item
    target, prop = item['target'], item['property'].casefold()
    if _PROP.search(target):
        return dict(item, scope='scene_prop')
    if prop == 'worn' or _WORN.search(target):
        return dict(item, scope='character')
    if prop in ('held', 'gripped', 'in hand'):
        return dict(item, scope='scene_prop')
    return item


def absent(item):
    return (item['property'].casefold() in _PRESENCE
            and item['value'].casefold() in ('no', 'false', 'off', 'absent', 'none', 'removed'))


def clean_prop_prose(fields, targets, *, legacy=False):
    """Remove legacy prop clauses from a private snapshot, keeping unrelated cues."""
    if not targets and not legacy:
        return
    nouns = {_LEGACY_PROP} if legacy else set()
    for target in targets:
        match = _PROP.search(target)
        if match and match[0].lower() in ('mic', 'mics', 'microphone', 'microphones'):
            nouns.add(r'mic(?:rophone)?s?')
        else:
            nouns.add(re.escape(match[0] if match else target) + 's?')
    prop = re.compile(r'\b(?:' + '|'.join(sorted(nouns)) + r')\b', re.I)
    if isinstance(fields.get('camera'), dict):
        cam = fields['camera'] = dict(fields['camera'])
        for key in ('target', 'default', 'path'):
            if key in cam and prop.search(cam[key]):
                fragment = dict(framing=cam[key])
                clean_prop_prose(fragment, targets, legacy=legacy)
                cam[key] = fragment['framing']
    if fields.get('world_return'):
        fields['world_return'] = dict(fields['world_return'])
        clean_prop_prose(fields['world_return'], targets, legacy=legacy)
    for key in ('scene', 'surroundings', 'accessories', 'outfit', 'active_action', 'pose', 'framing',
                'action', 'camera'):
        text = fields.get(key, '')
        if not isinstance(text, str) or not prop.search(text):
            continue
        # Keep the verb in "Dancing with a microphone" and the crop in
        # "Medium shot ... with the microphone and face clearly visible".
        parts = re.split(r'([,;.] +(?:and )?| +(?:and |with |into ))', text, flags=re.I)
        kept = ''
        for i in range(0, len(parts), 2):
            if prop.search(parts[i]):
                continue
            sep = parts[i-1] if i and kept else ''
            kept += sep + parts[i]
        kept = kept.strip(' ,;')
        if kept and text.endswith('.') and not kept.endswith('.'):
            kept += '.'
        if key == 'framing':
            # A trailing object detail can be dropped without rebuilding the crop.
            prefix = re.split(r'\s+with\s+', text, 1, flags=re.I)[0]
            if not prop.search(prefix) and _GEOMETRY.search(prefix):
                kept = prefix.rstrip(' ,.') + '.'
            else:
                kept = recast_view(text) or kept or CHAT_CAMERA
        if kept:
            fields[key] = kept
        else:
            fields.pop(key, None)
    if not fields.get('active_action'):
        fields.pop('active_action_silent', None)
        if 'active_action' in fields.get('user_fields', ()):
            fields['user_fields'] = [k for k in fields['user_fields'] if k != 'active_action']


def retire_props(fields):
    """Expire the source set before taking a home snapshot or applying new edits."""
    attrs = [scoped_attribute(a) for a in fields.get('attributes', ())]
    targets = {a['target'] for a in attrs if a.get('scope') == 'scene_prop'}
    expired = {t.casefold() for t in targets}
    # Historical shots can store a held object solely in accessories or motion.
    clean_prop_prose(fields, targets, legacy=True)
    set_attributes(fields, [a for a in attrs if a['target'].casefold() not in expired])


def set_attributes(fields, attrs):
    if attrs:
        fields['attributes'] = attrs
    else:
        fields.pop('attributes', None)


_BODY_TARGET = re.compile(
    r'\b(?:player|lead|performer|character|body|head|torso|hips?|shoulders?|arms?|elbows?|'
    r'wrists?|hands?|fingers?|palms?|legs?|knees?|feet|foot)$', re.I)


def without_body_pose(attributes):
    """Older plans also stored held limbs as durable character properties."""
    return [a for a in attributes if not (
        a.get('scope', 'character') == 'character'
        and a['property'].strip().casefold() in ('position', 'pose', 'posture', 'stance', 'action', 'gesture')
        and _BODY_TARGET.search(a['target'].strip()))]


def hide_absences(fields, window=None):
    attrs = fields.get('attributes', ())
    removed = [a for a in attrs if absent(a)]
    if not removed:
        return
    hidden = {attribute_key(a)[0] for a in removed}
    # Legacy color repair used the bare noun even when the held object
    # had a longer target. Retire that generic modifier with the object.
    for item in removed:
        if re.search(r'\bmic(?:rophone)?s?$', item['target'], re.I):
            hidden.update(('mic', 'microphone'))
    props = {a['target'] for a in removed if scoped_attribute(a).get('scope') == 'scene_prop'}
    clean_prop_prose(fields, props)
    if window is not None:
        clean_prop_prose(window, props)
    set_attributes(fields, [a for a in attrs if attribute_key(a)[0] not in hidden])


def valid_attribute(item):
    return (isinstance(item, dict) and item.keys() - {'scope'} == {'target', 'property', 'value', 'previous'}
            and ('scope' not in item or item['scope'] in ATTRIBUTE_SCOPES)
            and all(isinstance(v, str) and v.isprintable() and not set(v) & set('<>|')
                    and len(v) <= 80 and (k == 'previous' or v.strip()) for k, v in item.items()))


def attribute_key(item):
    target = item['target'].casefold()
    if len(target) > 2 and target.endswith('s') and not target.endswith(('ss', 'us')):
        target = target[:-1]
    prop = item['property'].casefold()
    return target, 'color' if prop == 'colour' else prop


def color_deltas(before, edits, explicit):
    """Recover an omitted color record only for a matching, conflicting noun.
    Never guess a target from a color alone or translate free-form speech.
    """
    pattern = re.compile(rf'\b({_COLORS})\s+([a-z][a-z-]{{1,59}})\b', re.I)
    previous = {a['target'].casefold(): a['value'] for a in before.get('attributes', ())
                if attribute_key(a)[1] == 'color'}
    for key in (*STYLING_FIELDS, *AMBIENCE, 'identity', 'world_rules', 'active_action'):
        if key in edits:
            continue
        for value, noun in pattern.findall(before.get(key, '')):
            previous.setdefault(noun.casefold(), value)
    for key, text in edits.items():
        if key not in explicit or key == 'appearance':
            continue
        for value, noun in pattern.findall(text):
            old = previous.get(noun.casefold())
            if old and old.casefold() != value.casefold():
                yield dict(target=noun, property='color', value=value, previous=old)


def merge_attributes(saved, updates):
    """Property ownership is local to an object. Never recolor the entire scene."""
    result = {attribute_key(a): scoped_attribute(a) for a in saved}
    for update in updates:
        item = {k: english(v, 'attribute') for k, v in update.items()}
        if not item['target'] or not item['property']:
            raise ValueError('An attribute needs a target and property')
        key = attribute_key(item)
        if item['value']:
            if 'scope' not in item and key in result and 'scope' in result[key]:
                item['scope'] = result[key]['scope']
            if not valid_attribute(item):
                raise ValueError('Invalid attribute')
            result[key] = scoped_attribute(item)
        else:
            result.pop(key, None)
    return list(result.values())


def apply_attributes(text, attributes):
    """Project stale adjectives in defaults, inherited motion and cast prose.
    Match only the named object. Never run this over spoken dialogue.
    """
    for item in attributes:
        if item['property'].casefold() in _PRESENCE:
            continue
        target, prop = attribute_key(item)
        value = item['value']
        old = re.escape(item['previous']) if item['previous'] else ''
        if prop == 'color':
            old = '|'.join(filter(None, (old, _COLORS)))
        if not old:
            continue
        # Recognize simple singular/plural pairs without substring matches.
        noun = rf'\b{re.escape(target)}s?\b'
        old = re.escape(value) + '|' + old
        text = re.sub(rf'\b(?:{old})(?=\s+{noun})', lambda m: value, text, flags=re.I)
        text = re.sub(rf'({noun}\s+(?:is|are|glows?|burns?)\s+)(?:{old})\b',
                      lambda m: m[1] + value, text, flags=re.I)
    return text


def update_attributes(before, fields, shot, edits, explicit):
    """Merge each property once and keep the accepted deltas for diagnostics."""
    if not explicit and not shot.get('attributes'):
        return []
    # Structured attributes have the final say over compatibility inference.
    sources = dict(edits)
    if 'active_action' in explicit:
        sources['active_action'] = fields['active_action']
    updates = list(color_deltas(before, sources, explicit))
    updates.extend(shot.get('attributes', ()))
    # Retire modifiers of replaced garments and physical features. Otherwise
    # an old character color could repaint newly directed hair during projection.
    for item in fields.get('attributes', ()):
        target = attribute_key(item)[0]
        noun = rf'\b{re.escape(target)}s?\b'
        physical = ('appearance' in explicit and scoped_attribute(item).get('scope') == 'character'
                    and re.search(noun, edits['appearance'], re.I))
        if physical or any(re.search(noun, before.get(k, ''), re.I)
                           for k in explicit.intersection(WARDROBE) if edits[k] != before.get(k)):
            updates.insert(0, dict(item, value=''))
    attributes = merge_attributes(fields.get('attributes', ()), updates)
    set_attributes(fields, attributes)
    return updates


def plan(before, shot, *, world=None, cutscene=False, versions=None, user_camera=False, game_controls=True):
    replace_pose = (shot.get('user_action') and shot['action_mode'] in ('once', 'ongoing')
                    and ((shot.get('summary') or {}).get('full_body')
                         or _BODY_ACTION.search(shot['action_name'] + ' ' + shot['action']) is not None))
    if replace_pose and before.get('attributes'):
        # Retiring legacy blocking alone is not a wardrobe cut. Merge this
        # shot's fresh attributes later, against the cleaned parent.
        before = dict(before)
        set_attributes(before, without_body_pose(before.get('attributes', ())))
    entering = world and world['op'] in ('enter', 'enter_goal')
    before = lens.migrate_snapshot(before)
    fields = normalize_fields(before)
    if 'attributes' in fields:
        fields['attributes'] = [scoped_attribute(a) for a in fields['attributes']]
        hide_absences(fields)
    if entering:
        transition(fields, world)
        if not shot.get('user_action') and before.get('active_action'):
            # A legacy planner may copy the held motion into a transient beat.
            beat = shot['action'].strip().rstrip('.').casefold()
            if beat and before['active_action'].strip().rstrip('.').casefold() in (
                    beat, shot['action_name'].strip().rstrip('.').casefold() + '. ' + beat):
                shot = dict(shot, action_mode='keep', action='', action_name='', conflicts_active=False)
    if game_controls and (not world or entering):
        shot = game_player.apply(fields, shot)
    source = fields if entering or fields.get('world_kind') == 'game' else before
    shot = stage_action(shot, source, world, cutscene)
    edits = {}
    for index, change in enumerate(shot['changes']):
        key = change['field']
        if key in edits or key not in FIELDS:
            raise ValueError('Duplicate or unknown visual field')
        edits[key] = english(change['value'], f'changes[{index}].value')
    explicit = set(shot.get('explicit_fields', ())).intersection(edits) - {'framing'}
    # Keep inferred descriptions and incidental mentions out of the lead's look.
    if 'appearance' not in explicit or not edits['appearance'].isascii():
        edits.pop('appearance', None)
        explicit.discard('appearance')
    owners = set(source.get('user_fields', ())) if not shot['reset'] else set()
    if engine.REF2VA and shot.get('user_action') and shot['action_mode'] == 'once' and edits.get('pose'):
        explicit.add('pose')
    if shot['reset']:
        fields.pop('appearance', None)
    if entering:
        # Only this turn's directed changes can override the destination.
        for key in set(edits) - explicit - {'framing'}:
            if key in WORLD_LOCAL or 'explicit_fields' in shot:
                edits.pop(key, None)
    # An automatic echo cannot replace an owned field, even after deletion.
    for key in owners - explicit:
        edits.pop(key, None)
    sky = (*SKY, 'ambient_light')
    sky_changed = any(k in edits for k in sky)
    # A previously superseded natural light must not come back on the next sky edit.
    reconcile_sky(fields, versions or {})
    # Some plans echo the dedicated pose as the location, or append it
    # verbatim to the current place. Never infer a new set from that echo.
    # Preserve any genuinely different place, even during a pose change.
    if 'scene' not in explicit and not world and not shot['reset'] and edits.get('pose') and edits.get('scene'):
        place = fields.get('scene', '').rstrip(' .')
        pose = edits['pose'].rstrip(' .')
        scene = edits['scene'].rstrip(' .')
        if pose and (scene == pose or (place and scene == place + '. ' + pose)):
            edits.pop('scene')
    moved = 'scene' in edits and edits['scene'] != fields.get('scene', '')
    if not entering and (world or moved or shot['reset']):
        retire_props(fields)
    inherited = dict(fields)
    if world and not entering:
        _replace_world(fields, entry_metadata(world, fields))
        # Ownership inside the departing world cannot override the saved home.
        owners = set(fields.get('user_fields', ()))
        for key in set(ENVIRONMENT) - explicit:
            edits.pop(key, None)
    elif shot['reset'] and 'world' not in fields:
        fields = {k: inherited[k] for k in ('identity', *AMBIENCE) if k in inherited}
        fields['camera'] = inherited['camera']
    if game_player.hidden(fields):
        fields.pop('pose', None)
        edits.pop('pose', None)
        explicit.discard('pose')
        owners.discard('pose')
    if 'lighting' not in owners and 'scene' in edits and edits['scene'] != fields.get('scene', ''):
        fields.pop('lighting', None)
    action = apply_action(fields, shot, replace_pose=replace_pose)
    if 'pose' in owners and 'pose' in inherited and not shot.get('user_action'):
        fields['pose'] = inherited['pose']
    elif 'pose' not in fields and 'pose' in before:
        owners.discard('pose')
    camera = english(shot['camera'], 'camera') if user_camera else ''
    if camera:
        camera = camera.replace(HOLD_VIEW, '').replace(FOLLOW_BODY, '').strip()
        # Window timing belongs to the planner, including the last leg of a long move.
        camera = re.sub(r'\s+(?:throughout (?:the (?:entire |whole )?(?:shot|take|clip|window))?|'
                        r'(?:until|through) the (?:last frame|very end)|without stopping|'
                        r'(?:across|into) (?:the )?(?:next|all) (?:clips?|segments?|windows?))(?=[.,! ]|$)',
                        '', camera, flags=re.I)
        camera = ' '.join(dict.fromkeys(part for part in re.split(r'(?<=[.!?])\s+', camera)
                                        if not _LEGACY_LOCK.match(part)))
    endpoint = edits.pop('framing', None)
    explicit_view = user_camera and (endpoint is not None or camera or shot.get('cuts'))
    if explicit_view:
        if endpoint is None:
            endpoint = lens.effective_view(fields)
        if engine.REF2VA and endpoint:
            endpoint = endpoint_view(endpoint)
        if camera in (STATIC_CAMERA, CHAT_CAMERA) or not endpoint:
            camera = ''
        fields['camera'] = lens.frame(fields, endpoint, camera)
    if change := shot.get('focus'):
        cam = fields['camera']
        panel = cam.get('panel', {})
        if 'focus' in panel:
            # The pending operator selection is older than this shot's explicit change.
            panel = dict(panel, focus=camera_focus.merge(panel['focus'], change))
            fields['camera'] = dict(cam, panel=panel)
        else:
            fields['camera'] = camera_focus.apply(cam, change)
    if engine.REF2VA:
        if fields['camera'].get('locked') or fields['camera'].get('path'):
            owners.add('camera')
        else:
            owners.discard('camera')
    if 'style' in edits:
        edits['style'] = static_style(edits['style'])
    for key, value in edits.items():
        if value:
            fields[key] = value
        else:
            fields.pop(key, None)
    if 'active_action' not in fields or shot['action_mode'] in ('ongoing', 'silence') or shot['conflicts_active']:
        owners.discard('active_action')
    if shot.get('user_action') and shot['action_mode'] in ('ongoing', 'silence'):
        explicit.add('active_action')
    owners.update(explicit)
    if owners:
        fields['user_fields'] = sorted(owners)
    else:
        fields.pop('user_fields', None)
    updates = update_attributes(inherited, fields, shot, edits, explicit)
    window = dict(action=action)
    hide_absences(fields, window)
    action = window.get('action', '')
    camera = fields['camera'].get('path', '')
    attributes = fields.get('attributes', [])
    summary = shot.get('summary') or {}
    summarize(fields, before, versions or {}, summary, action, camera, edits)
    if sky_changed:
        if 'lighting' not in owners and 'lighting' not in edits and any(fields.get(k) != before.get(k) for k in sky):
            fields.pop('lighting', None)
        # Schema asks for one coherent final sky. For malformed legacy plans
        # use the order of explicit edits, including a reaffirmed condition.
        ages = dict(versions or {})
        start = max(ages.values(), default=0) + 1
        ages.update((k, i) for i, k in enumerate(edits, start) if k in sky)
        reconcile_sky(fields, ages)
    full_body = summary.get('full_body', False)
    if engine.REF2VA and shot.get('user_action') and shot['action_mode'] in ('ongoing', 'once'):
        full_body = full_body or bool(_PERFORMANCE.search(action or fields.get('active_action', '')))
    resolve_pose(fields, action, edits, full_body=full_body)
    # Keep every effective state update for commit, including a final
    # posture. Only actual visual deltas invalidate the appearance scope.
    reset = bool(world) or shot['reset']
    edits = {k: fields.get(k, '') for k in edits if fields.get(k) != before.get(k)}
    if shot['reset'] and before.get('appearance') and 'appearance' not in fields:
        edits['appearance'] = ''
    if 'hat' in edits and 'outfit' not in edits and fields.get('outfit') and ('hat' in explicit or 'outfit' not in owners):
        # Older outfits may end in "and a simple cloth cap". Don't let
        # that inherited item compete with a dedicated hat edit or removal.
        outfit = _OUTFIT_HAT.sub('', fields['outfit'])
        if outfit != fields['outfit']:
            fields['outfit'] = edits['outfit'] = outfit
    if attributes:
        # Update mutable prose as well as projecting immutable catalogue traits.
        for key in (*STYLING_FIELDS, *AMBIENCE, 'active_action', 'world_rules', 'pose'):
            if key in fields:
                fields[key] = apply_attributes(fields[key], attributes)
        action = apply_attributes(action, attributes)
        edits = {k: fields.get(k, '') for k in edits if fields.get(k) != before.get(k)}
    # A legacy held prop may have lived only in the old wardrobe prose.
    for key in ('accessories', 'outfit'):
        if key in before and key not in edits and before[key] != fields.get(key) and not reset:
            edits[key] = fields.get(key, '')
    if attributes != before.get('attributes', []):
        edits['attributes'] = attributes
    if explicit_view:
        explicit.add('framing')
    if shot.get('user_action') and shot['action_mode'] == 'once':
        explicit.add('action')
    displaced = bool(action and before.get('active_action') and not fields.get('active_action'))
    return dict(fields=fields, action=action, full_body=full_body,
                **({'world_exit': True} if world and world['op'] == 'exit' and before.get('world') else {}),
                **({'camera_reset': True} if explicit_view and endpoint == '' else {}),
                explicit_fields=sorted(explicit),
                explicit_attributes=updates,
                action_mode=shot['action_mode'], conflicts_active=shot['conflicts_active'] or displaced,
                changed=reset or bool(edits.keys() - {'pose', 'framing'}), reset=reset,
                edits=edits)


def prompt_info(payload, fields, sequence, role, shot=None):
    """Capture the exact shot, never mix an older prompt with the latest global state."""
    info = {k:payload.get(k) for k in ('prompt','size','steps','sampler','frames')}
    mode = shot['action_mode'] if shot else 'keep'
    info['prompt_format'] = ('ref2va' if (info['prompt'] or '').startswith('subject_definitions:')
                             else 'base' if h3_prompt.structured(info['prompt'] or '') else 'plain')
    info['prompt_version'] = 'v1' if info['prompt_format'] == 'plain' else 'v2'
    info['conditioning'] = dict(refs=len(payload.get('refs') or ()), first_frame=bool(payload.get('first_frame')),
                                history=payload.get('_handoff') if payload.get('_context') else None)
    if payload.get('ref_audio'):
        info['conditioning'].update(refs=info['conditioning']['refs'] + 1, reference_mode='identity_voice')
    if payload.get('_prop_refs'):
        info['conditioning']['props'] = [
            dict(picture=i, name=row['name'], sha256=row['sha256'], ref_mode='ref2va')
            for i, row in enumerate(payload['_prop_refs'], 1 + len(payload.get('refs') or []))]
        info['conditioning']['refs'] += len(payload['_prop_refs'])
    return dict(info, sequence=sequence, role=role, state=lens.migrate_snapshot(fields), action_mode=mode,
                explicit_fields=(shot or {}).get('explicit_fields', []),
                explicit_attributes=(shot or {}).get('explicit_attributes', []),
                action=(shot or {}).get('action', ''),
                conflicts_active=shot['conflicts_active'] if shot else False,
                action_source=('new' if mode in ('ongoing','silence') else
                               'inherited' if fields.get('active_action') else 'none'))


SKY = ('time_of_day', 'weather')
_SOLAR = re.compile(r'\b(?:day|daytime|daylight|sun(?:light|shine|ny|lit)|morning|noon|afternoon|sunrise|sunset|dawn)\b', re.I)
_LUNAR = re.compile(r'\b(?:night(?:time|fall)?|midnight|moonlit|moonlight|starlight|dusk|evening)\b', re.I)
_WET = re.compile(r'\b(?:rain(?:y|ing|fall)?|snow(?:y|ing|fall)?|storm(?:s|y)?|fog(?:gy)?|overcast|cloudy|drizzle)\b', re.I)
_CLEAR = re.compile(r'\b(?:clear (?:blue )?sk(?:y|ies)|sunny|cloudless)\b', re.I)
_TIME_DEFAULT = re.compile(
    r'\b(?:(?:at|in|under|during|with) (?:the )?)?(?:(?:bright|broad|warm|cool|early|late|soft|silver) )*'
    r'(?:daylight|daytime|nighttime|nightfall|sunrise|sunset|dawn|dusk|noon|morning|'
    r'afternoon|evening|sunlit|moonlit|moonlight|sunlight|sunshine|sunny|(?:day|night)(?=[.,;]|$))\b', re.I)


def opposite(a, b):
    return bool((_SOLAR.search(a) and _LUNAR.search(b)) or (_LUNAR.search(a) and _SOLAR.search(b)))


def reconcile_sky(fields, versions):
    """Newest natural condition wins. Ties and legacy records prefer time, then weather."""
    # A deliberately impossible combination is valid. Reconcile defaults
    # against the explicit values, never the other way around.
    owners = set(fields.get('user_fields', ()))
    pinned = {k: fields[k] for k in (*SKY, 'ambient_light') if k in owners and k in fields}
    keys = sorted((*SKY, 'ambient_light'), key=lambda k: (k in pinned, versions.get(k, 0)), reverse=True)
    source = next((fields[k] for k in keys if k in fields and (
        _SOLAR.search(fields[k]) or _LUNAR.search(fields[k]))), '')
    weather = fields.get('weather', '')
    light = fields.get('ambient_light', '')
    if opposite(source, fields.get('time_of_day', '')):
        fields.pop('time_of_day', None)
    if opposite(source, weather):
        clean = ' '.join(_TIME_DEFAULT.sub('', weather).split()).strip(' ,.')
        if _CLEAR.search(weather) and clean.lower() in ('', 'weather', 'clear weather'):
            clean = 'Clear sky'
        if clean:
            fields['weather'] = clean
        else:
            fields.pop('weather', None)
    wet = _WET.search(weather) and not re.match(r'no\b', weather, re.I)
    if opposite(source, light):
        fields.pop('ambient_light', None)
    elif wet and re.search(r'\b(?:sun(?:light|shine|ny|lit)|moonlight|moonlit)\b', light, re.I):
        if keys.index('weather') < keys.index('ambient_light'):
            fields.pop('ambient_light', None)
        else:
            fields.pop('weather', None)

    fields.update(pinned)


def visible_fields(fields):
    """One projection for director and video. Never edit the history in place."""
    current = {k: v for k, v in fields.items() if k not in ('world_return', 'world_title')}
    current = normalize_fields(current)
    cam = current['camera']
    if game_player.occupied(current) and not cam.get('locked'):
        cam['default'] = lens.effective_view(current)
    if engine.REF2VA:
        cam.pop('reset_view', None)
    elif cam.get('locked'):
        current['camera'] = dict(target=lens.view(cam), locked=True)
        if 'focus' in cam:
            current['camera']['focus'] = cam['focus']
    hide_absences(current)
    reconcile_sky(current, {})
    time, weather = (current.get(k, '') for k in SKY)
    light = current.get('ambient_light', '')
    wet = _WET.search(weather) and not re.match(r'no\b', weather, re.I)
    owners = set(current.get('user_fields', ()))
    if 'lighting' not in owners and (time or weather or light):
        current.pop('lighting', None)
    if current.get('style') and not re.search(r'live[- ]action', current['style'], re.I):
        for key in ('color_grade', 'scene', 'surroundings'):
            if key in current and key not in owners:
                current[key] = re.sub(r'\b(?:clean )?live[- ]action(?: footage)?\b', '',
                                      current[key], flags=re.I).strip(' ,.')
    if 'time_of_day' not in owners and time and (weather or light):
        # Old time fields often contain an entire sky description.
        current['time_of_day'] = re.split(r'\s+with\b|[,;.]', time, 1, flags=re.I)[0]
        if wet:
            current['time_of_day'] = ' '.join(_CLEAR.sub('', current['time_of_day']).split())
    for key in ('scene', 'color_grade', 'surroundings'):
        if key not in current or key in owners:
            continue
        value = current[key]
        if time or light or wet or _SOLAR.search(weather) or _LUNAR.search(weather):
            value = _TIME_DEFAULT.sub('', value)
            value = re.sub(r'\b(?:silver|sun|moon)[- ]lit\b', '', value, flags=re.I)
        if weather:
            stopped = re.match(r'no (rain|snow)\b', weather, re.I)
            if stopped:
                value = re.sub(r'\b' + stopped[1] + r'(?:y|ing|fall)?\b', '', value, flags=re.I)
            elif wet:
                value = _CLEAR.sub('', value)
            elif _CLEAR.search(weather):
                value = _WET.sub('', value)
        if value != current[key]:
            current[key] = ' '.join(value.split()).strip(' ,.')
    attributes = current.get('attributes', ())
    return {k: apply_attributes(v, attributes) if isinstance(v, str) else v
            for k, v in current.items() if v}


def vehicle_prose(text, fields, character):
    """Project the set and motion without legacy on-foot blocking or a second subject."""
    if not text:
        return ''
    actor = character or dict(prompt_identity=fields.get('identity', ''))
    # Old world scenes may contain a separate sentence staging the player.
    clauses = re.split(r'(?<=[.!?;])\s+|,\s+(?=(?:the )?(?:player|lead)\b)', text, flags=re.I)

    def independent(clause):
        bound = label_references(clause, actor, '<lead>')
        return '<lead>' not in bound and not re.search(r'\b(?:player|lead)\b', clause, re.I)

    return ' '.join(clause for clause in clauses if independent(clause))


def vehicle_description(fields, character, label):
    """Select only the visible world, playable vehicle and optional seated occupant."""
    vehicle = fields['vehicle']
    details = [f'Playable vehicle: {vehicle}']
    if not game_player.hidden(fields):
        identity = cast_identity(character) if character else fields.get('identity')
        driver = label or identity or 'The driver'
        if label and identity:
            details.append(f'{label} is {identity}')
        details.append(f'{driver} stays seated inside the cabin of the {vehicle}, behind the controls')
        details.append(fields.get('appearance') or (character or {}).get('visual'))
        details.extend(fields.get(key) for key in (*WARDROBE, 'pose'))
    for key in (*ENVIRONMENT, *AMBIENCE, 'active_action'):
        if key == 'active_action' and fields.get('active_action_silent'):
            continue
        details.append(vehicle_prose(fields.get(key), fields, character))
    if not hud_requested(fields):
        details.append('Clean full-bleed view without HUD or overlays')
    details.append(f"Setting: {fields['world']}")
    text = ' '.join(dict.fromkeys(v.rstrip(' .') + '.' for v in details if v))
    return apply_attributes(text, fields.get('attributes', ()))


def vehicle_direction(shot, character):
    fields = shot['fields']
    cue = camera_line(fields)
    context = describe(fields, character, label=actor_label(shot, character))
    action = performance(shot.get('action') or '')
    if game_player.hidden(fields):
        action = vehicle_prose(action, fields, character)
    if holds_still(shot) or lens.read(fields).get('panel', {}).get('frozen'):
        action = 'The vehicle remains stationary throughout.'
    return f'Throughout the take: {cue}\n' + ' '.join(filter(None, (context, action)))


def hud_requested(fields):
    return any(re.search(r'\b(?:HUD|overlays?|mini[- ]?map|speedometer)\b', fields.get(k, ''), re.I)
               for k in ('style', 'scene', 'surroundings', 'active_action'))


def describe(fields, character=None, *, idle=False, label='', rear_player=False):
    """Use the effective cast for this shot, including silent successors."""
    fields = visible_fields(fields)
    if game_player.occupied(fields):
        return vehicle_description(fields, character, label)
    # Consume the replacement once, before close/idle projection or generic field output.
    appearance = fields.pop('appearance', '')
    close = close_view(fields)
    owners = set(fields.get('user_fields', ()))
    attributes = fields.get('attributes', ())
    if idle:
        # The visible parent already supplies the blocking. Re-describing a set
        # or posture can ask the model to reveal off-screen geometry.
        for key in ('scene', 'pose', 'surroundings'):
            if key not in owners:
                fields.pop(key, None)
    if close:
        # Project the visible costume without asking for a second, distant figure.
        fields = {k: v for k, v in fields.items() if k in owners or k in (
            'identity', 'camera', 'world', 'active_action', *WARDROBE, 'style', 'color_grade',
            'lighting', 'time_of_day', 'ambient_light')}
        if idle:
            # The established background remains visible without re-staging
            # a platform or a seated body behind a close-up.
            fields.pop('scene', None)
            fields.pop('surroundings', None)
        if fields.get('outfit'):
            outfit = re.split(r'(?:,|\s+with)\s+(?=[^,.]*\b(?:sash|belt|boots?|shoes?|'
                              r'sleeves?|trousers|skirt|pants)\b)', fields['outfit'], 1, flags=re.I)[0]
            fields['outfit'] = outfit.rstrip(' .') + '.'
        if fields.get('pose'):
            # Project the relative position of a step without staging the legs.
            if engine.REF2VA and fields['pose'] == 'Standing farther back from the lens.':
                fields['pose'] = 'Farther back from the lens.'
            else:
                fields['pose'] = face_detail(fields['pose'])
    ambience = [fields.pop(k) for k in AMBIENCE if k in fields]
    cast = cast_identity(character) if character else stable_traits(fields.get('identity', ''))
    visual = ''
    if character and character.get('id', '').startswith('guest-'):
        # Only pre-split cards stored appearance in prompt_identity.
        traits = character.get('visual', character.get('prompt_identity'))
        visual = stable_traits(visual_language.ascii_description(traits or ''))
        if close:
            visual = face_detail(visual)
    if character and character.get('ref'):
        # The reference supplies biometric detail. Keep the actor's biography
        # and off-screen features from suggesting a second scene or insert.
        cast = ('Temporary character' if character.get('photo') else character.get('prompt_name')) or cast
        if not matches_crop(lens.view(fields['camera']), 'wide'):
            visual = stable_traits(character.get('visual') or character.get('prompt_identity') or '')
            # World prose wraps the cast name in a sentence, so a bare
            # fallback identity would escape the final sentence deduplication.
            if visual.rstrip(' .').casefold() == cast.rstrip(' .').casefold():
                visual = ''
        if close:
            if fields.get('scene') and not fields['camera'].get('focus'):
                place = fields['scene'].split(',')[0].rstrip('.')
                fields['scene'] = 'Softly blurred background of ' + place
            if fields.get('outfit'):
                fields['outfit'] = re.split(r'\s+and\s+(?=[^,.]*\b(?:trousers|pants|boots|shoes|skirt)\b)',
                                            fields['outfit'], 1, flags=re.I)[0]
    if appearance:
        visual = appearance
    if rear_player:
        visual = game_player.rear_appearance(visual)
    introduction = ''
    if label:
        introduction = f'{label} is {cast}'
        cast = label if fields.get('world') else ''
        if fields.get('pose'):
            fields['pose'] = label_references(fields['pose'], character, label)
    if fields.get('world'):
        # Bind the effective cast to the lead on every shot, including
        # restored worlds and idle. Keep reusable world fields independent of cast.
        # An explicit endpoint replaces the native scale and angle.
        setting = []
        if fields.get('active_action'):
            cue = visible_motion(fields, fields['active_action'])
            if cue:
                if label:
                    cue = label_references(cue, character, label, movement=True)
                setting.append("Continuing action: " + cue)
        setting.append(fields.get('style'))
        cast = f"The foreground player and on-screen protagonist is {cast or 'the current character'}"
        details = [f"Show {label or 'this lead'} exactly once as a clearly visible figure in the same style as the world",
                   ('Keep the silhouette recognizable at player scale, simplifying freely' if rear_player
                    else 'Keep distinctive features readable at player scale, simplifying freely')]
        if not hud_requested(fields):
            details.append('Clean full-bleed view without HUD or overlays')
        details.append('Scenery alone fills the background')
        if fields['camera'].get('locked'):
            details = [f"Show {label or 'the lead'} once in the requested crop, in the same style as the world"]
        details.extend(fields[k] for k in FIELDS if k not in ('style', 'framing') and fields.get(k))
        # World rules inform the director, not the current choreography.
        # Older records can contain whole scripts in the present tense.
        details.append(f"Setting: {fields['world']}")
    else:
        setting = []
        details = [fields[k] for k in FIELDS if k != 'framing' and fields.get(k)]
    if ambience:
        cues = dict.fromkeys(v.rstrip(' .') for v in ambience)
        details.append('Current environment: ' + '. '.join(cues))
    for item in attributes:
        target, value = item['target'], item['value']
        prop = item['property'].casefold()
        if prop in ('color', 'colour'):
            details.append(f'{value} {target}')
        elif prop in _PRESENCE and value.casefold() in _TRUE:
            verb = {'held': 'Holding', 'worn': 'Wearing', 'carried': 'Carrying'}.get(prop)
            details.append(f'{verb} the {target}' if verb else f'The {target} is visible')
        else:
            details.append(f'{target} {prop}: {value}')
    if close:
        style_text = (fields.get('style') or '').casefold()
        if 'no motion blur' not in style_text and not fields['camera'].get('focus'):
            details.append(CLOSE_FOCUS_CLEAR)
        if character and character.get('photo') and 'visible pores' not in style_text:
            details.append(PHOTO_SKIN_TEXTURE)
    text = ' '.join(dict.fromkeys(v.rstrip(' .') + '.' for v in [introduction, *setting, cast, visual, *details] if v))
    return apply_attributes(text, attributes)


_CAMERA_CLAUSE = re.compile(
    r'^(?:(?:the )?camera\b|(?:maintain|preserve|keep|hold|same|fixed|locked|unchanged)\b'
    r'[^.]{0,55}\b(?:composition|framing|camera|shot|view|focal length)\b|'
    r'(?:one )?continuous (?:take|shot)\b|no cuts\b|fixed focal length\b|'
    r'(?:pan|zoom|dolly|track) (?:in|out|left|right)\b|'
    r'(?:maintain|lock|hold|keep) (?:the )?(?:current |same )?pose\b)', re.I)


def performance(text, *, physical=True):
    """Project legacy action prose; never scan the transcript or user request."""
    text = text.replace(HOLD_VIEW, '').replace(FOLLOW_BODY, '').strip()
    text = re.sub(r'\b(?:(?:maintain|keep|hold|preserve) (?:the )?)?(?:same|current|opening) '
                  r'(?:framing|composition|camera angle|pose)\b[,;]?\s*', '', text, flags=re.I)
    text = re.sub(r'\b(?:while|as) (?:the )?camera (?:zoom|pan|track|tilt|move|doll|stay)\w*[^.!?]*',
                  '', text, flags=re.I)
    pieces = []
    for part in re.split(r'(?<=[.!?;])\s+', text):
        if not part.strip(' .,;') or _CAMERA_CLAUSE.search(part):
            continue
        if not physical:
            pieces.append(part)
            continue
        part = re.sub(r'^((?:the (?:lead|player|person|character)|he|she|they) )?'
                      r'(?:singing|sings?) (?:and|while) ', r'\1', part, flags=re.I)
        part = re.sub(r'\s+(?:and sings?|while singing)\b[^,.!?]*', '', part, flags=re.I)
        part = re.sub(r'^(?:while )?singing,\s*', '', part, flags=re.I)
        if part.lower() == 'dancing.':
            part = 'Dancing.'
        if not re.fullmatch(r'(?:(?:the (?:lead|player|person|character)|he|she|they) )?(?:singing|sings?)[.!]?', part, re.I):
            pieces.append(part)
    return ' '.join(dict.fromkeys(pieces)).strip()


def holds_still(shot):
    if shot.get('action_mode') == 'stop' or shot.get('hold_still'):
        return True
    fields = shot.get('fields', {})
    return ('pose' in fields.get('user_fields', ()) and not fields.get('active_action')
            and not shot.get('action') and bool(re.search(r'\b(?:still|motionless|immobile)\b',
                                                          fields.get('pose', ''), re.I)))


def staged_action(text):
    """Keep movement in 'the camera pulls back as both actors raise their arms'."""
    return re.sub(r'(^|[.!?;]\s+)(?:the )?camera\b[^.!?;]*?\s+(?:as|while)\s+'
                  r'(?!(?:the )?(?:camera|view|framing)\b)', r'\1', text, flags=re.I)


def actor_label(shot, character):
    """Single text lead only. Reference bindings and staged casts own their labels."""
    if (game_player.hidden(shot.get('fields', {})) or engine.REF2VA or not character or not cast_identity(character)
            or any(character.get(k) for k in ('ref', 'image', 'photo', 'temporary'))
            or any(k in shot.get('fields', {}) for k in ('actors', 'pose_view', 'prop_refs'))
            or shot.get('supporting_speaker') or shot.get('director_partner')):
        return ''
    kind = character.get('h3_subject')
    if kind not in ('man', 'woman', 'character'):
        kind = cast.subject(character)
    return f'<{kind} 1>'


def label_references(value, character, label, *, movement=False):
    """Bind projected pose and action only. Names can also be colors or common verbs."""
    identity = cast_identity(character)
    primary, _ = name_parts(identity)
    terms = [identity.partition(',')[0], primary, character.get('text_name')]
    slot = cast.lead_slot(character)
    if slot in ('M1', 'F1'):
        terms.append(slot)
    names = [re.escape(t) if ' ' in t else f'(?-i:{re.escape(t)})'
             for t in dict.fromkeys(terms) if isinstance(t, str) and t and not t.isnumeric()]
    terms = names + [r'the (?:same )?(?:player|lead|person|character)', 'he', 'she']
    pattern = r"(?<![\w<])(?:" + '|'.join(terms) + r")(?!\w)"
    result, matches = re.subn(pattern, lambda _: label, value, flags=re.I)
    return f'{label}: {value}' if movement and not matches else result


def screen_direction(shot, character=None, *, continuing=False, idle=False, subject='', structured=False, supplements=()):
    """Only writer of view, movement and cast for speech, song and idle."""
    fields = dict(shot.get('fields', {}))
    if game_player.occupied(fields):
        return vehicle_direction(shot, character)
    if shot.get('performance_mode') in ('dialogue', 'director') or shot.get('director_scene'):
        fields.pop('occupancy', None)  # Projection only. Retain the player's saved state.
    camera = lens.read(fields)
    rear = lens.rear_player_view(fields)
    if rear and camera['default'] == CHAT_CAMERA:
        camera = fields['camera'] = dict(camera, default=rear)
    reset = shot.get('camera_reset') and not lens.moving(fields)
    chained = continuing and shot.get('director_lead') and not lens.moving(fields) and not reset
    if reset:
        # Project the destination without rewriting the stored native world rig.
        target = lens.view(camera)
        if target == CHAT_CAMERA:
            target = 'Medium shot at eye level, centered lead, head to waist visible, same set behind.'
        camera = fields['camera'] = dict(camera, default=target, locked=True)
    if ((shot.get('director_scene') or fields.get('actors') or chained) and camera.get('default') == CHAT_CAMERA
            and (len(camera) == 1 or (chained or 'focus' in camera) and not camera.keys() - {'default', 'focus', 'panel'})):
        # The video-call default can force a fresh portrait before each
        # scene. This is a render hint, never an edit to a directed lens.
        default = 'Maintain the established composition of the opening frame.' if chained else STAGE_VIEW
        fields['camera'] = dict(camera, default=default)
    if 'actors' not in fields and (partner := shot.get('director_partner')):
        fields['surroundings'] = f"Second actor: {partner}. " + fields.get('surroundings', '')
    hide_absences(fields)
    edits = dict(shot.get('edits', {}))
    for key in ('active_action', 'pose', *STYLING_FIELDS, *AMBIENCE):
        if fields.get(key) and (key == 'active_action' or key not in fields.get('user_fields', ())):
            fields[key] = performance(fields[key], physical=key in ('active_action', 'pose'))
    raw = shot.get('action', '') or ''
    extra = performance(staged_action(raw) if shot.get('director_scene') else raw)
    notes = [performance(value) for value in supplements if value]
    action = ' '.join(filter(None, (extra, *notes)))
    resolve_pose(fields, action, edits)
    landing = character and character.get('ref') and shot.get('action_mode') == 'once'
    if extra and not fields.get('active_action') and 'pose' in edits and (landing or 'pose' not in fields.get('user_fields', ())):
        pose = fields.pop('pose', '')
        if shot.get('director_scene'):
            # Preserve an explicit facial reaction on landing, without
            # showing the end pose before the actors have moved there.
            for part in re.split(r'[.,;]\s*', shot.get('director_landing', pose)):
                if (re.search(r'\b(?:faces?|eyes?|brows?|eyebrows?|expressions?|smil\w*|frown\w*)\b', part, re.I)
                        and not _BODY.search(part) and part.casefold() not in extra.casefold()):
                    extra += ' ' + part + '.'
    held = fields.get('active_action', '')
    world = fields.get('world')
    cut = not continuing or shot.get('changed') or shot.get('reset') or lens.directed(shot)
    moving_lead = engine.REF2VA and physical_motion(held, extra)
    lead = cast.lead_slot(character) if fields.get('actors') and character else ''
    cue = camera_line(fields, extra, moving_lead=moving_lead, lead=lead)
    rear_player = bool(rear and not game_player.directed_facing(fields, extra))
    if rear and not rear_player:
        # Eye contact is a player direction. Do not pin the lens behind the
        # head and force a neck twist. Directed rigs already bypass this path.
        cue = 'Camera: Full-body view aligned with the requested sightline. Natural head and torso alignment.'
    if rear_player:
        cue += (' The player is seen from the back, looking along the route toward the in-world target. '
                'Head, shoulders and hips stay aligned and turn together with the feet.')
    cam = lens.read(fields)
    subject_line = '<Subject 1>.'
    if character and character.get('ref') and cam.get('locked') and not lens.moving(fields):
        if matches_crop(lens.view(cam), 'wide'):
            subject_line = ('A single uninterrupted long shot of <Subject 1> from head to toe. '
                            'Both feet and the ground remain visible in every frame.')
        elif close_view(fields):
            subject_line = ('One continuous close-up of <Subject 1> in motion.' if moving_lead
                            else 'One continuous close-up of <Subject 1> filling the frame.')
    if reset:
        cue = RESET_VIEW + cue.replace('constant throughout.', 'constant after settling.')
    if chained and not camera.get('cuts'):
        cue += ' Continue the published frame in one unbroken shot. Keep the camera position, angle and focal length fixed.'
    view = 'Throughout the take: ' + cue + '\n'
    notes = [static_style(note) for note in notes]
    if fields.get('pose') and fields['pose'] in (held, extra):
        fields.pop('pose')
    movement = []
    for cue in ('' if world else held, extra):
        if not cue or (world and cue == held):
            continue
        # Preserve the prop or other actor's event under a tight lead crop.
        visible = cue if chained or (shot.get('staged_event') and cue == extra) else visible_motion(fields, cue)
        if visible:
            movement.append(visible.rstrip(' .') + '.')
    if moving_lead and narrow(lens.view(cam)):
        if not _FACE_ONLY.search(lens.view(cam)) and not re.search(
                r'\bbalanc\w*\b', held + ' ' + extra, re.I) and re.search(
                r'\b(?:arms?|hands?|palms?|tai[- ]?(?:chi|ji)(?:quan)?)\b', held + ' ' + extra, re.I):
            movement.append('Show the torso motion and the paths of the arms and hands wherever visible.')
        movement.append('Movement outside the crop continues unseen.')
    if holds_still(shot):
        movement.append(STILL)
        if not fields.get('pose') and not world:
            movement.append(REST)
    if idle and world and not held and not shot.get('fields', {}).get('pose'):
        movement.append('The lead stays in place with subtle breathing.')
    if character and 'actors' in fields:
        from . import cast_direction
        return cast_direction.compose(character, fields, view, movement, notes, edits=edits, rear_player=rear_player)
    label = actor_label(shot, character)
    context = describe(fields, character, idle=idle and continuing and not cut, label=label, rear_player=rear_player)
    if not label and character and shot.get('director_lead') and (slot := cast.lead_slot(character)):
        context = f'{slot} (you, the lead) is ' + context
    if label:
        movement = [label_references(line, character, label, movement=not shot.get('staged_event'))
                    for line in movement]
        parts = [context, *movement]
    elif character and character.get('ref'):
        parts = [subject_line, context, *movement]
    else:
        parts = [context, *movement] if world else [*movement, subject, context]
    text = ' '.join(dict.fromkeys(x for x in (*parts, *notes) if x))
    return view + apply_attributes(text, fields.get('attributes', ()))


def tail(record):
    if record.get('tail'):
        p = ROOT / 'runtime' / record['tail']
        if p.is_file():
            return p


def commit(session, version, cid, fields, image, guest=None, *, versions=None):
    # No await between the version check and atomic replace. Never use a
    # session event log to reconstruct state or resurrect an older tail.
    if not isinstance(fields, dict) or ('camera' in fields and not isinstance(fields['camera'], dict)):
        raise ValueError('Invalid camera state.')
    fields = metadata_fields(lens.migrate_snapshot(fields))
    if 'camera' not in fields and not valid_fields(fields):
        raise ValueError('Invalid legacy shot fields.')
    fields = normalize_fields(fields)
    previous = load(session)
    if previous['version'] != version:
        raise ValueError('另一会话已更新画面，请重试。')
    from . import role_cards
    if role_cards.guest_id(cid) and cid != cast.VACANT:
        guest = role_cards.restore_guest(previous, cid, guest, fields)
    if not valid_cast(cid, guest) or not valid_fields(fields):
        raise ValueError('Invalid character or fields.')
    actor = guest or active_catalog()[cid]
    if 'actors' in fields or 'cast_focus' in fields:
        cast.members(actor, fields)
    fields = dict(fields, identity=cast_identity(actor))
    if versions is None:
        versions = next_versions(previous.get('field_versions', {}), previous['fields'], fields, version+1)
    record = dict(version=version+1, preset=cid, fields=fields, guest=guest, field_versions=versions,
                  tail=image.relative_to(ROOT/'runtime').as_posix() if image else None)
    saved_cards = role_cards.cards(previous)
    if guest and guest.get('name') and role_cards.guest_id(cid):
        saved_cards[cid] = guest
    record['role_cards'] = saved_cards
    if active_catalog().get(cid, {}).get('temporary'):
        record['portrait_hash'] = active_catalog()[cid]['portrait_hash']
    storage.atomic_json(session.directory / 'shot.json', record)
    return record
