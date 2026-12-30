"""Session cast. The current character owns the lead. Other slots store IDs or guest looks."""
import hashlib
import re

from . import character_pack, director_names, engine


SLOTS = {'M1': '\u7537\u4e00', 'M2': '\u7537\u4e8c', 'F1': '\u5973\u4e00', 'F2': '\u5973\u4e8c'}
SUBJECT = {'M': 'man', 'F': 'woman'}
# Use the existing session guest storage for an explicitly vacant lead. It has
# neither a portrait nor an identity. Never fall through to the library preset.
VACANT = 'guest-' + hashlib.sha256(b'h3:vacant-lead').hexdigest()[:16]
EMPTY = dict(id=VACANT, name='', prompt_name='', persona='', visual='', prompt_identity='',
             image=None, h3_subject='character', default_language=None)


class CommandError(ValueError):
    def __init__(self, code, **details):
        super().__init__(code)
        self.code, self.details = code, details


def slot_id(label):
    text = str(label).strip().removesuffix('\u53f7')
    if text[:1] in ('\u7537', '\u5973'):
        text = text.replace('1', '\u4e00').replace('2', '\u4e8c')
    return next((slot for slot, title in SLOTS.items() if text in (title, slot, slot.lower())), None)


def subject(actor):
    value = actor.get('h3_subject')
    if value in SUBJECT.values():
        return value
    # Only use explicit descriptions, never infer gender from a name or portrait.
    text = ' '.join(actor.get(k, '') for k in ('prompt_identity', 'visual'))
    male = re.search(r'\b(?:man|male|boy|gentleman)\b', text, re.I)
    female = re.search(r'\b(?:woman|female|girl|lady)\b', text, re.I)
    if bool(male) != bool(female):
        return 'man' if male else 'woman'
    return 'character'


def lead_slot(actor):
    if not actor or actor.get('id') == VACANT:
        return None
    return {'man': 'M1', 'woman': 'F1'}.get(subject(actor), 'lead')


def lead(record):
    from . import director
    return record.get('guest') or director.active_catalog()[record['preset']]


def _profiles():
    """Look up both libraries without switching the running model."""
    from . import director
    from .libraries import libraries
    from . import accounts
    if accounts.guest():
        return list(director.active_catalog().values())
    installed = {**libraries.public, **libraries.private, **director.active_catalog()}
    if engine.REF2VA:
        # Only the public catalogue authorizes an image-free named identity.
        # A custom profile with a failed pack must still report missing_pack.
        for cid, actor in libraries.public.items():
            if installed[cid] is actor:
                installed[cid] = text_profile(actor, base=True)
    return [a for a in (*installed.values(), *libraries.text_profiles)
            if not a.get('temporary') and not a.get('photo')]


def library():
    profiles = {}
    for actor in _profiles():
        key = actor['id']
        profiles[key] = None if key in profiles else actor
    return profiles


def labels(actor):
    return character_pack.labels(actor)


def require_identity(actor):
    if engine.REF2VA and not (actor.get('ref') or actor.get('base_text')):
        raise CommandError('missing_pack', name=actor['name'])


def lookup(name):
    key = character_pack.normalized(name)
    profiles = _profiles()
    found = [a for a in profiles if key in labels(a)]
    if len(found) != 1:
        raise CommandError('ambiguous_actor' if found else 'actor_not_found', name=name)
    actor = found[0]
    if sum(a['id'] == actor['id'] for a in profiles) != 1:
        raise CommandError('ambiguous_actor', name=name)
    require_identity(actor)
    return actor


def director_actor(name, kind='character'):
    """Exact catalogue hits win. Unavailable references never stand in for a name."""
    try:
        return lookup(name)
    except CommandError as exc:
        if exc.code not in ('actor_not_found', 'missing_pack'):
            raise
    from . import accounts
    if accounts.guest():
        raise CommandError('restricted_actor')
    return director_names.profile(name, kind)


def text_lead(record, name, kind='character'):
    """Promote a named participant without losing the slot's explicit subject."""
    from . import accounts
    if accounts.guest():
        return lookup(name)
    actor = director_names.profile(name, kind)
    for slot, spec in record['fields'].get('actors', {}).items():
        if spec.get('text_name') and director_names.identity(spec['text_name']) == actor['id']:
            actor['h3_subject'] = SUBJECT[slot[0]]
    previous = record.get('guest')
    if previous and previous['id'] == actor['id']:
        return previous
    return actor


def guest(slot, description, label=''):
    base = {
        'M1': 'A tall adult man with wavy dark hair and a narrow face.',
        'M2': 'An athletic adult man with cropped auburn hair and a square jaw.',
        'F1': 'An adult woman with long black hair and high cheekbones.',
        'F2': 'An adult woman with a copper bob and a heart-shaped face.',
    }[slot]
    # A garment alone is not an identity. Preserve explicit physical traits.
    look = description or base
    if description and not re.search(
            r'\b(?:hair\w*|bald|curls?|locks?|beard\w*|mousta?che|face\w*|eyes?|skin|jaw|cheek\w*|'
            r'young|elderly|older|tall|short|muscular|slim|athletic|build|aged?|years?|height)\b',
            description, re.I):
        look = description.rstrip(' .') + ', with ' + base.partition(' with ')[2]
    return dict(id='guest-' + hashlib.sha256((slot + look).encode()).hexdigest()[:16],
                name=description or look, prompt_name=SUBJECT[slot[0]].title() + ' ' + slot[1],
                aliases=[label] if label else [],
                persona=look, prompt_identity=look, visual=look, image=None,
                h3_subject=SUBJECT[slot[0]], default_language=None)


def text_profile(actor, *, base=False):
    """Copy only textual fields. Public roles keep their catalogue key in reference mode."""
    profile = {k: actor[k] for k in ('name', 'persona', 'prompt_name', 'prompt_identity', 'visual',
                                     'h3_subject', 'initial_fields', 'default_language', 'aliases') if k in actor}
    if base:
        return dict(profile, id=actor['id'], image=None, base_text=True, reference_mode='text')
    profile.update(id='guest-' + hashlib.sha256(('catalog:' + actor['id']).encode()).hexdigest()[:16],
                   catalog_id=actor['id'], image=None)
    return profile


def actor_id(actor):
    return actor.get('catalog_id', actor['id'])


def valid_text(value):
    return (isinstance(value, str) and len(value) <= 220 and value.isprintable()
            and not set(value) & set('<>|'))


def valid_fields(fields):
    actors = fields.get('actors', {})
    if not isinstance(actors, dict) or not actors.keys() <= SLOTS.keys():
        return False
    for spec in actors.values():
        if not isinstance(spec, dict):
            return False
        if 'offstage' in spec:
            if spec['offstage'] is not True:
                return False
            spec = {k:v for k,v in spec.items() if k != 'offstage'}
        if 'text_name' in spec:
            if (spec.keys() - {'text_name', 'outfit'} or not director_names.valid(spec['text_name'])
                    or not valid_text(spec.get('outfit', ''))):
                return False
            continue
        if spec.keys() - {'id', 'description', 'outfit', 'label'}:
            return False
        if ('id' in spec) == ('description' in spec) or not all(
                valid_text(v) for k, v in spec.items() if k != 'label'):
            return False
        if 'label' in spec and ('id' in spec or not isinstance(spec['label'], str)
                                or not 1 <= len(spec['label']) <= 64 or not spec['label'].isprintable()):
            return False
    return 'cast_focus' not in fields or fields['cast_focus'] in (*SLOTS, 'lead')


def members(actor, fields):
    """Resolve the active roster only. Never serialize pack data into the shot or client event."""
    lead_key = lead_slot(actor)
    result = {lead_key: actor} if lead_key else {}
    specs = fields.get('actors', {})
    catalog = library() if any('id' in spec for spec in specs.values()) else {}
    for slot, spec in specs.items():
        if slot in result:
            raise CommandError('slot_occupied', slot=slot)
        if 'text_name' in spec:
            other = director_names.profile(spec['text_name'], SUBJECT[slot[0]])
        elif 'id' in spec:
            other = catalog.get(spec['id'])
            if not other:
                raise CommandError('ambiguous_actor' if spec['id'] in catalog else 'actor_not_found',
                                   name=spec['id'])
            require_identity(other)
        else:
            other = guest(slot, spec['description'], spec.get('label', ''))
        if subject(other) != SUBJECT[slot[0]]:
            raise CommandError('gender_mismatch', slot=slot, name=other['name'])
        if any(actor_id(other) == actor_id(prior) for prior in result.values()):
            raise CommandError('duplicate_actor', slot=slot, name=other['name'])
        result[slot] = other
    if len(result) > 4:
        raise CommandError('cast_full')
    if fields.get('cast_focus') and fields['cast_focus'] not in result:
        raise CommandError('empty_slot', slot=fields['cast_focus'])
    return result


def public(record):
    actor = lead(record)
    active = members(actor, record['fields'])
    slots = {slot: dict(name=a.get('name') or a['prompt_name'], id=actor_id(a), lead=a is actor,
                        source='reference' if engine.REF2VA and a.get('ref') else 'text')
             for slot, a in active.items()}
    for key, a in active.items():
        if zh := next((n for n in a.get('aliases', ()) if re.search(r'[\u3400-\u9fff]', n)), None):
            slots[key]['zh_name'] = zh
        if not slots[key]['name'].isascii() and a['prompt_name'].isascii():
            slots[key]['en_name'] = a['prompt_name']
        if key in SLOTS and a['id'] == guest(key, '')['id']:
            slots[key]['unnamed'] = True
    data = dict(count=len(slots), lead=lead_slot(actor), slots=slots, version=record.get('version', 0))
    if record['fields'].get('prop_refs'):
        data['props'] = record['fields']['prop_refs']
    from . import pose_view
    if pose_view.enabled() or record['fields'].get('pose_view'):
        data['pose_view'] = pose_view.public(record)
    from . import camera_panel
    if camera_panel.enabled():
        data['camera'] = camera_panel.public(record)
    return data


def latest_segment(events, sequence=None):
    """Leave numbered provenance intact, but never label an earlier cast as current."""
    for event in reversed(events):
        if event['event'] == 'segment' and (sequence is None or event['sequence'] == sequence):
            return event
        if (sequence is None and event['event'] == 'system_command' and event.get('ok')
                and event['op'] in ('add_actor', 'remove_actor')):
            return {}


def recast(before, fields, actor):
    """Move an existing actor to the lead only once. Keep all compatible slots."""
    if 'actors' in before:
        fields['actors'] = {k: v for k, v in before['actors'].items()
                            if (director_names.identity(v['text_name']) if 'text_name' in v else v.get('id'))
                            != actor_id(actor)}
        members(actor, fields)
    if before.get('prop_refs'):
        from . import prop_assets
        prop_assets.ensure_room(actor, fields, len(before['prop_refs']))
        fields['prop_refs'] = before['prop_refs']
    return fields


def mentions(slot, actor):
    names = {slot, *labels(actor), actor.get('visual', '')}
    if slot in SLOTS:
        names.update((SLOTS[slot], SUBJECT[slot[0]] + ' ' + slot[1]))
    # A slot or name may be embedded in a sentence with no word separators.
    pattern = r'(?<![a-z0-9_])(?:' + '|'.join(re.escape(n.strip(' .')) for n in names
                                               if n.strip(' .')) + r')(?![a-z0-9_])'
    return re.compile(pattern, re.I)


_GROUP = re.compile(
    r'\b(?:(?:two|three|four|[234])[- ](?:person(?=[ ,.-]*(?:waist|medium|full|close|wide|long|shot|'
    r'view|portrait|frame|framing|composition|scene|head|$))|shot)|'
    r'(?:both|two|three|four|[234]) (?:actors|people|performers|characters|subjects|cosplayers|figures)|'
    r'(?:pair|duo|group) (?:portrait|shot))\b|'
    r'(?:\u53cc|\u4e24|\u4e09|\u56db)\u4eba(?=\u540c\u6846|\u6784\u56fe|\u5168\u8eab|\u7279\u5199|'
    r'\u5408\u5f71|\u955c\u5934|\u8170\u90e8|[\u4e2d\u5168\u8fd1\u8fdc]\u666f)|\u4e24\u4f4d\u6f14\u5458', re.I)
_SOLO = re.compile(r'\b(?:(?:one|single)[- ](?:actor|person|performer|subject)|'
                   r'solo (?:portrait|shot|view|close[- ]?up))\b', re.I)


def _without_blocking(text, old):
    # The room and the blocking can occupy different sentences in the same field.
    if not old.search(text) and not _GROUP.search(text):
        return text
    return ''.join(sentence for sentence in re.split(r'(?<=[.!?\u3002\uff01\uff1f\n])', text)
                   if not (old.search(sentence) or _GROUP.search(sentence))).strip()


def retire_prompt(prompt, slot, actor):
    """Keep unrelated user direction without feeding a removed actor back to the next plan."""
    return _without_blocking(prompt, mentions(slot, actor))


def _retire(fields, slot, removed):
    """Discard actor blocking and contaminated prose at a cast boundary."""
    from . import director
    fields = director.normalize_fields(fields)
    fields.pop('cast_focus', None)
    for key in ('active_action', 'active_action_silent', 'active_full_body', 'pose', 'surroundings'):
        fields.pop(key, None)
    director.retire_props(fields)
    old = mentions(slot, removed) if removed else None
    cam = fields['camera']
    for key in ('default', 'target', 'reset_view'):
        view = cam.get(key, '')
        if _GROUP.search(view) or _SOLO.search(view) or (old and old.search(view)):
            # Do not retain a prior cast size just because the camera used no
            # proper names. Keep angle and crop, including the world's reset view.
            view = re.sub(r'\bfront (?=(?:two|three|four)[- ])', 'frontal ', view, flags=re.I)
            view = re.sub(r'\b(?:two|three|four|[234])[- ]shot\b', 'shot', view, flags=re.I)
            neutral = director.recast_view(view)
            cam[key] = (neutral if neutral and not _GROUP.search(neutral) and not (old and old.search(neutral))
                        else director.CHAT_CAMERA)
    if removed:
        for group in (fields, fields.get('world_return', {})):
            for key in (*director.STYLING_FIELDS, *director.AMBIENCE):
                if key not in group:
                    continue
                kept = _without_blocking(group[key], old)
                if kept:
                    group[key] = kept
                else:
                    group.pop(key, None)
        if fields.get('world_rules'):
            # World records require a nonempty physics rule. Neutralize the
            # old headcount without discarding the environmental reaction.
            rules = old.sub('the set', fields['world_rules'])
            fields['world_rules'] = _GROUP.sub('the cast', rules)
        director.set_attributes(fields, [a for a in fields.get('attributes', ())
                                         if not any(old.search(v) or _GROUP.search(v) for v in a.values())])
    if 'user_fields' in fields:
        fields['user_fields'] = [k for k in fields['user_fields'] if k not in (
            'pose', 'active_action', 'surroundings')]
    return fields


def edit(record, command, *, free_text=True):
    """Validate the entire mutation before touching session state or render queues."""
    from . import director
    from . import accounts
    slot, op = command['slot'], command['op']
    if accounts.guest() and op in ('add_actor', 'replace_actor'):
        lookup(command.get('name') or '')
        free_text = False
    actor = lead(record)
    current = lead_slot(actor)
    fields = record['fields']
    active = members(actor, fields)
    specs = dict(fields.get('actors', {}))
    # The default Text Lead occupies M1 before a director has chosen anyone.
    if (free_text and op == 'add_actor' and command.get('name') and actor.get('neutral')
            and slot == current and len(active) < 4):
        op = 'replace_actor'
    if op == 'replace_actor':
        if slot not in active:
            raise CommandError('empty_slot', slot=slot)
        # Both edits are pure. Validate the replacement before any durable change.
        base, retained, _ = edit(record, dict(op='remove_actor', slot=slot), free_text=free_text)
        scratch = dict(record, preset=base['id'], fields=retained, guest=base)
        return edit(scratch, dict(command, op='add_actor'), free_text=free_text)
    if op == 'add_actor' and len(active) >= 4:
        raise CommandError('cast_full', slot=slot)
    if slot not in SLOTS and not (op == 'remove_actor' and slot == current == 'lead'):
        raise CommandError('invalid_slot')
    if op == 'add_actor':
        if slot in active:
            raise CommandError('slot_occupied', slot=slot)
        name, description = command['name'], command.get('description', '')
        if not name and subject(dict(visual=description)) not in ('character', SUBJECT[slot[0]]):
            raise CommandError('gender_mismatch', slot=slot)
        label = command.get('label', '') if not name else ''
        if not name:
            other = guest(slot, description, label)
        elif free_text:
            other = director_actor(name, SUBJECT[slot[0]])
        else:
            other = lookup(name)
        if subject(other) != SUBJECT[slot[0]]:
            raise CommandError('gender_mismatch', name=other['name'], slot=slot)
        if any(actor_id(a) == actor_id(other) for a in active.values()):
            raise CommandError('duplicate_actor', name=other['name'], slot=slot)
        fields = _retire(fields, slot, None)
        if not current and slot.endswith('1'):
            actor = other if other['id'] in director.active_catalog() or not name or other.get('text_name') else text_profile(other)
            fields = director.initial_fields(actor)
        elif other.get('text_name'):
            specs[slot] = {'text_name': other['text_name']}
        else:
            specs[slot] = {'id': other['id']} if name else {'description': description}
            if label:
                specs[slot]['label'] = label
    else:
        if slot not in active:
            raise CommandError('empty_slot', slot=slot)
        other = active[slot]
        if slot == current:
            actor = EMPTY
            fields = director.initial_fields(actor)
        else:
            del specs[slot]
            fields = _retire(fields, slot, other)
    fields['actors'] = specs
    members(actor, fields)
    return actor, fields, dict(slot=slot, name=other.get('name') or other['prompt_name'])
