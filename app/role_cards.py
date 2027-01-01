"""Session identities. Missing descriptive data never prevents a render."""
from copy import deepcopy
from . import character_pack, director_names, visual_language
from .identity import name_parts

NEUTRAL = 'Natural appearance with consistent features'
UNNAMED = 'The lead'
IDENTITY_VERSION = 1


def text(value):
    return value.strip() if isinstance(value, str) else ''


def key(value):
    return character_pack.normalized(text(value))


def guest_id(cid):
    return (isinstance(cid, str) and cid.startswith('guest-') and len(cid) == 22
            and all(c in '0123456789abcdef' for c in cid[6:]))


def refresh_fields(actor):
    """Fields to resolve on activation. Never infer a person's origin from a spelling."""
    if not actor or not guest_id(actor.get('id')) or actor.get('catalog_id'):
        return set()
    gaps = set(actor.get('metadata_gaps') or ())
    identity = text(actor.get('prompt_identity'))
    primary, native = name_parts(identity)
    names = {key(actor.get(k)) for k in ('name', 'prompt_name', 'text_name')}
    names.update(map(key, (primary, native, identity, NEUTRAL)))
    appearance = key(text(actor.get('visual')).rstrip(' .'))
    if not appearance or appearance in names:
        gaps.add('visual')
    else:
        gaps.discard('visual')
    if 'persona' in gaps and text(actor.get('persona')):
        defaults = {director_names.persona(value) for value in (primary, text(actor.get('name')))}
        if actor['persona'] not in defaults:
            gaps.discard('persona')
    # A missing annotation can also be correct. Remember a successful check even
    # when the planner knows only one name, so normal switches stay local.
    if native and 'visual' not in gaps:
        gaps.discard('identity')
    elif (not identity or identity == UNNAMED or actor.get('identity_version') != IDENTITY_VERSION
          or 'visual' in gaps):
        gaps.add('identity')
    return gaps


def complete(actor):
    """A diagnostic for enrichment and cache preference, never a dispatch condition."""
    if not isinstance(actor, dict) or not guest_id(actor.get('id')) or actor.get('metadata_gaps'):
        return False
    names = {key(actor.get(k)) for k in ('name', 'prompt_name', 'text_name', 'prompt_identity')}
    return bool(text(actor.get('prompt_identity')) and text(actor.get('persona'))
                and text(actor.get('visual')) and key(actor['visual']) not in names)


def profile(role, *, subject='character'):
    """Project only descriptive fields. Never accept model-supplied files or reference bindings."""
    from . import director
    role = role if isinstance(role, dict) else {}
    identity = director.english(text(role.get('identity')), 'role.identity')
    visual = director.english(text(role.get('visual')), 'role.visual')
    name = visual_language.clean(text(role.get('name'))) or identity.partition(',')[0].strip()
    persona = visual_language.ascii_description(text(role.get('persona')))
    identity = director.stable_traits(visual_language.role_identity(
        identity, international_name=role.get('international_name')))
    name = name or name_parts(identity)[0] or UNNAMED
    visual = director.stable_traits(visual_language.ascii_description(visual))
    canonical, _ = name_parts(identity or name)
    if key(visual) in (key(name), key(identity), key(canonical)):
        visual = ''
    gaps = [k for k, v in (('identity', identity), ('visual', visual), ('persona', persona)) if not v]
    # Preserve the literal lookup key and distinct ID even without a usable English name.
    identity = identity or visual_language.role_identity(name) or UNNAMED
    kind = role.get('subject')
    actor = dict(id=director_names.identity(canonical), name=name,
                 prompt_name=name, text_name=name, persona=persona or director_names.persona(canonical),
                 base_text=True, reference_mode='text', prompt_identity=identity,
                 visual=visual or NEUTRAL, image=None, default_language=None,
                 h3_subject=kind if kind in ('man', 'woman', 'character') else subject)
    if gaps:
        actor['metadata_gaps'] = gaps
    actor['identity_version'] = IDENTITY_VERSION
    return actor


def renderable(actor, fields=None):
    """Fill legacy profiles on a copy, retaining the original ID and any trusted bindings."""
    from . import cast
    if actor is None or actor.get('id') == cast.VACANT:
        return actor
    fields = fields or {}
    if not actor.get('id') and not actor.get('ref'):
        # Raw prompt callers can supply a descriptor without a catalogue or session ID.
        return profile(dict(name=actor.get('name') or actor.get('text_name') or actor.get('prompt_name'),
                            identity=actor.get('prompt_identity') or actor.get('identity') or fields.get('identity'),
                            international_name=actor.get('international_name'),
                            visual=actor.get('visual'), persona=actor.get('persona'),
                            subject=actor.get('h3_subject') or actor.get('subject')))
    named_guest = guest_id(actor.get('id')) and not actor.get('catalog_id')
    if named_guest:
        # Keep valid cards verbatim. Clean localized legacy prose on a copy.
        updates = {}
        if not text(actor.get('text_name')) and text(actor.get('name')):
            updates['text_name'] = actor['name']
        for field in ('visual', 'persona'):
            value = text(actor.get(field))
            if not value.isascii():
                updates[field] = visual_language.ascii_description(value)
        identity = text(actor.get('prompt_identity'))
        if not identity.isascii():
            cleaned = visual_language.role_identity(identity)
            if cleaned != identity:
                updates['prompt_identity'] = cleaned
        if updates:
            actor = dict(actor, **updates)
    if all(text(actor.get(k)) for k in ('name', 'prompt_name', 'persona', 'visual', 'prompt_identity')):
        return actor
    name = text(actor.get('name')) or text(actor.get('text_name')) or text(actor.get('prompt_name'))
    identity = text(actor.get('prompt_identity')) or text(actor.get('identity')) or text(fields.get('identity'))
    name = name or identity.partition(',')[0].strip() or 'The lead'
    fixed = dict(actor, name=name, prompt_name=text(actor.get('prompt_name')) or name)
    if named_guest:
        fixed['text_name'] = text(actor.get('text_name')) or name
        identity = visual_language.role_identity(identity or name) or UNNAMED
    gaps = list(actor.get('metadata_gaps') or ())
    for field, default in (('prompt_identity', identity or name), ('visual', NEUTRAL),
                           ('persona', director_names.persona(name))):
        if not text(fixed.get(field)):
            fixed[field] = default
            gaps.append('identity' if field == 'prompt_identity' else field)
    if gaps and guest_id(actor.get('id')):
        fixed['metadata_gaps'] = sorted(set(gaps))
    return fixed


def restore_guest(record, cid, guest, fields):
    """Recover missing profile data without changing the durable ID or masking an ID conflict."""
    if not isinstance(guest, dict):
        guest = None
    if guest and guest.get('id') not in (None, cid):
        return guest
    saved = cards(record).get(cid)
    if saved and guest and guest.get('id') == cid and guest.get('identity_version') == IDENTITY_VERSION:
        # Publication reloads the old record before committing. Only accept the
        # upgrade fields, never bindings or other edits from a proposed profile.
        return merge(saved, guest)
    if saved and (complete(saved) or not guest):
        return saved
    if not guest:
        guest = profile(dict(identity=fields.get('identity')))
    if saved:
        guest = dict(guest)
        for field in ('name', 'prompt_name', 'text_name', 'prompt_identity', 'visual', 'persona', 'h3_subject'):
            gap = 'identity' if field == 'prompt_identity' else field
            if gap not in saved.get('metadata_gaps', ()) and text(saved.get(field)) and not text(guest.get(field)):
                guest[field] = saved[field]
    return renderable(dict(guest, id=cid), fields)


def cards(record):
    result = {}
    def remember(actor):
        if (isinstance(actor, dict) and guest_id(actor.get('id'))
                and any(text(actor.get(k)) for k in ('name', 'text_name', 'prompt_name', 'prompt_identity', 'identity'))):
            cid = actor['id']
            if cid not in result or (not complete(result[cid]) and complete(actor)):
                result[cid] = renderable(actor)
    stored = record.get('role_cards')
    if isinstance(stored, dict):
        for cid, actor in stored.items():
            if isinstance(actor, dict) and actor.get('id', cid) == cid:
                remember(dict(actor, id=cid))
    remember(record.get('guest'))
    for slot, spec in record.get('fields', {}).get('actors', {}).items():
        if isinstance(spec, dict):
            card = spec.get('card')
            if isinstance(card, dict) and not card.get('id') and spec.get('text_name'):
                card = slot_card(slot, spec)
            remember(card)
    return result


def find(record, name, proposal=None):
    requested = key(name)
    query = {requested}
    canonical, native = name_parts(text(name))
    if native:
        query.add(key(canonical))
    if isinstance(proposal, dict):
        identity = visual_language.role_identity(text(proposal.get('identity')),
                                                 international_name=proposal.get('international_name'))
        query.update(key(part) for part in name_parts(identity))
    exact = []
    found = []
    for actor in cards(record).values():
        labels = {key(actor.get(k)) for k in ('name', 'prompt_name', 'text_name')}
        if requested and requested in labels:
            exact.append(actor)
            continue
        if actor['prompt_identity'] != UNNAMED:
            labels.update(key(part) for part in name_parts(actor['prompt_identity']))
        labels.update(key(x) for x in actor.get('aliases') or ())
        if query & (labels - {''}):
            found.append(actor)
    found = exact or found
    if len(found) > 1:
        from . import cast
        raise cast.CommandError('ambiguous_actor', name=name)
    return deepcopy(found[0]) if found else None


def resolve(record, name, proposal=None, *, subject='character'):
    """Prefer stable session data. A partial proposal may fill gaps but never replace known traits."""
    role = proposal if isinstance(proposal, dict) else {}
    if role.get('target') == 'saved':
        saved = cards(record).get(text(role.get('id')))
        if saved:
            return deepcopy(saved)
    name = text(name) or text(role.get('name'))
    saved = find(record, name, role)
    if saved and (not refresh_fields(saved) or not role):
        return saved
    if saved and text(role.get('name')) and key(role['name']) != key(name):
        # A contradictory proposal must not rewrite the literal selection.
        proposed_names = {key(part) for part in name_parts(text(role.get('identity')))}
        if key(name) not in proposed_names and key(role['name']) != key(saved['name']):
            return saved
    if not name and not text(role.get('identity')) and not text(role.get('international_name')):
        from . import cast, director
        if record.get('guest') or record.get('preset') in director.active_catalog():
            return cast.lead(record)
    fresh = profile(dict(role, name=name), subject=subject)
    return merge(saved, fresh) if saved else fresh


def merge(saved, fresh):
    """Upgrade a copy of a stored card without changing its durable key or user edits."""
    needed = refresh_fields(saved)
    if not needed:
        return saved
    saved = deepcopy(saved)
    gaps = set(saved.get('metadata_gaps', ()))
    supplied = needed.difference(fresh.get('metadata_gaps', ()))
    old_primary, old_native = name_parts(saved['prompt_identity'])
    if old_native and not name_parts(text(fresh.get('prompt_identity')))[1]:
        supplied.discard('identity')
    if key(fresh.get('visual')) == key(old_primary):
        supplied.discard('visual')
    for field in supplied.intersection(('identity', 'visual', 'persona')):
        k = 'prompt_identity' if field == 'identity' else field
        if text(fresh.get(k)):
            saved[k] = fresh[k]
            gaps.discard(field)
    if 'identity' in supplied and 'visual' in needed and 'visual' not in supplied:
        # Do not turn the old name into "real" traits when the primary changes.
        saved['visual'] = NEUTRAL
        gaps.add('visual')
    if 'visual' in supplied and 'identity' in needed and 'identity' not in supplied and not old_native:
        gaps.add('identity')
    if supplied.intersection(('identity', 'visual')):
        saved['identity_version'] = IDENTITY_VERSION
        if saved.get('h3_subject') not in ('man', 'woman') and fresh.get('h3_subject') in ('man', 'woman'):
            saved['h3_subject'] = fresh['h3_subject']
    if gaps:
        saved['metadata_gaps'] = sorted(gaps)
    else:
        saved.pop('metadata_gaps', None)
    return saved


def wire(actor):
    """Limit only the schema projection. Keep the entire stored profile for generation."""
    actor = renderable(actor)
    subject = actor.get('h3_subject')
    identity = actor['prompt_identity']
    if len(identity.partition(',')[0]) > 160:
        # Never split a name annotation at the schema limit.
        identity = name_parts(identity)[0]
    return dict(target='guest', name=actor['name'][:120], identity=identity[:160],
                visual=actor['visual'][:240], persona=actor['persona'][:180],
                subject=subject if subject in ('man','woman','character') else 'character')


def unresolved(fields):
    return {slot: spec['text_name'] for slot, spec in fields.get('actors', {}).items()
            if 'text_name' in spec and not complete(spec.get('card'))}


def slot_card(slot, spec):
    """A stored slot supplies its subject even if the planner omitted the card."""
    from . import cast
    kind = cast.SUBJECT[slot[0]]
    card = spec.get('card')
    if not complete(card):
        role = dict(card) if isinstance(card, dict) else {}
        role['name'] = text(spec.get('text_name')) or text(role.get('name')) or 'Actor ' + slot
        role.setdefault('identity', role.get('prompt_identity'))
        actor = profile(role, subject=kind)
        if guest_id(role.get('id')):
            actor['id'] = role['id']
    else:
        actor = renderable(card)
    if actor.get('h3_subject') not in ('man', 'woman'):
        actor = dict(actor, h3_subject=kind)
    return actor


def repair_cast(record, proposals):
    """Resolve each missing slot independently, retaining the existing set and complete cards."""
    from . import cast
    missing = unresolved(record['fields'])
    if not missing:
        return record
    supplied = {}
    for item in proposals if isinstance(proposals, list) else ():
        if (isinstance(item, dict) and isinstance(item.get('slot'), str)
                and item['slot'] in missing and isinstance(item.get('role'), dict)):
            supplied.setdefault(item['slot'], item['role'])
    fields = deepcopy(record['fields'])
    for slot, name in missing.items():
        spec = fields['actors'][slot]
        kind = cast.SUBJECT[slot[0]]
        actor = resolve(record, name, supplied.get(slot), subject=kind)
        if actor.get('h3_subject') not in ('man', 'woman'):
            actor = dict(actor, h3_subject=kind)
        if cast.subject(actor) != kind:
            actor = slot_card(slot, spec)
        spec['card'] = actor
    cast.members(cast.lead(record), fields)
    return dict(record, fields=fields)
