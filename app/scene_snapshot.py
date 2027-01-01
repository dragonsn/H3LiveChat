"""Portable scene state. Generated prompts are provenance only."""
import json

from fastapi import HTTPException

from . import director, language, performance, recordings

LIMIT = 256 * 1024
SCHEMA = 'h3.scene-snapshot'
REFERENCE = {'prompt', 'prompt_format', 'prompt_version'}
STATE_KEYS = {'preset', 'guest', 'fields', 'field_versions', 'shot_version',
              'performance_mode', 'home_mode', 'language', 'ui_language', 'pinned'}


async def read(request):
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > LIMIT:
            raise HTTPException(400, '快照不能超过 256 KiB')
        raw.extend(chunk)
    try:
        data = json.loads(raw.decode('utf-8-sig'))
        # Reject unpaired surrogates and non-finite numbers before writing anything.
        json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        return data
    except (ValueError, RecursionError) as exc:
        raise HTTPException(400, '快照 JSON 无效') from exc


def current(s):
    try:
        shot = director.load(s)
        if shot['preset'] != s.cid:
            raise ValueError
        return shot
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise HTTPException(400, '当前角色或场景无效，请重新选择角色') from exc


def export(s):
    shot = current(s)
    guest = shot.get('guest')
    segment = director.cast.latest_segment(s.events) or {}
    info = segment.get('director_prompt') or {}
    reference = None
    if (segment.get('character', s.cid) == s.cid and isinstance(info.get('prompt'), str)
            and info.get('state', {}).get('prop_refs') == shot['fields'].get('prop_refs')
            and info.get('state', {}).get('actors') == shot['fields'].get('actors')):
        reference = {k: info[k] for k in sorted(REFERENCE) if k in info}
    return dict(schema=SCHEMA, version=1,
                character=dict(library=s.library, cid=s.cid, preset=s.cid, guest=guest),
                state=dict(preset=s.cid, guest=guest, fields=shot['fields'],
                           field_versions=shot.get('field_versions', {}), shot_version=shot['version'],
                           performance_mode=s.performance_mode, home_mode=s.home_mode,
                           language=s.language, ui_language=s.ui_language, pinned=bool(s.preference)),
                prompt=s.prompt, director_prompt=reference)


def compatible_guest(candidate, current):
    """The session owns the identity and references. Allow absent descriptive fields only."""
    if candidate is None:
        return True
    if not isinstance(candidate, dict) or not isinstance(current, dict):
        return False
    descriptions = {'name', 'prompt_name', 'text_name', 'persona', 'prompt_identity', 'visual', 'metadata_gaps'}
    return all(k in current and (current[k] == v or (k in descriptions and not v))
               for k, v in candidate.items())


def validate(s, data, shot):
    try:
        if (data['schema'] != SCHEMA or type(data['version']) is not int or data['version'] != 1
                or data.keys() - {'schema', 'version', 'character', 'state', 'prompt', 'director_prompt'}):
            raise HTTPException(400, '快照格式或版本不支持')
        who, state = data['character'], data['state']
        if who.keys() | {'guest'} != {'library', 'cid', 'preset', 'guest'} or state.keys() | {'guest'} != STATE_KEYS:
            raise ValueError
        if who['library'] != s.library:
            raise HTTPException(400, '快照来自其他角色库，请先切换角色库')
        guest = shot.get('guest')
        if (who['cid'] != s.cid or who['preset'] != s.cid or state['preset'] != s.cid
                or not compatible_guest(who.get('guest'), guest) or not compatible_guest(state.get('guest'), guest)
                or not director.valid_cast(s.cid, guest)):
            raise HTTPException(400, '角色不匹配，请先切换到快照中的角色')
        ref = data.get('director_prompt')
        if (not isinstance(data['prompt'], str) or len(data['prompt']) > 2000
                or (ref is not None and (not isinstance(ref, dict) or 'prompt' not in ref or ref.keys() - REFERENCE
                                         or not all(isinstance(v, str) for v in ref.values())))
                or state['performance_mode'] not in performance.MODES or state['home_mode'] not in performance.MODES
                or state['language'] not in language.TAGS or state['ui_language'] not in language.LOCALES.values()
                or type(state['pinned']) is not bool):
            raise HTTPException(400, '快照提示词、模式或语言无效')
        fields, ages, version = state['fields'], state['field_versions'], state['shot_version']
        fields = director.metadata_fields(fields)
        if not fields.get('identity'):
            fields['identity'] = shot['fields']['identity']
        if isinstance(ages, dict):
            ages = {k:v for k,v in ages.items() if k in fields or k not in director.ENVIRONMENT}
        state = dict(state, fields=fields, field_versions=ages, guest=guest)
        structured = {'camera', 'attributes', 'user_fields', 'world_return', 'actors', 'prop_refs', 'pose_view'}
        flags = {'active_action_silent', 'active_full_body', 'user_framing'}
        if (not director.valid_fields(fields) or fields['identity'] != shot['fields']['identity']
                or any(type(fields[k]) is not bool for k in fields.keys() & flags)
                or any(not isinstance(fields[k], str) for k in fields.keys() - structured - flags)
                or director.normalize_fields(fields) != fields
                or type(version) is not int or version < 0 or not isinstance(ages, dict)
                or ages.keys() - fields.keys()
                or any(type(age) is not int or not 0 <= age <= version for age in ages.values())):
            raise ValueError
        director.cast.members(director.cast.lead(shot), fields)
        if fields.get('pose_view'):
            from . import pose_view
            if not pose_view.enabled() or pose_view.actor_ids(dict(shot, fields=fields)) != fields['pose_view']['scene']['actors']:
                raise ValueError('Incompatible pose guide')
        if fields.get('prop_refs'):
            from . import prop_assets
            if not director.engine.REF2VA:
                raise ValueError
            prop_assets.ensure_room(director.cast.lead(shot), fields, len(fields['prop_refs']))
            for row in fields['prop_refs']:
                try:
                    prop_assets.read(row)
                except OSError as exc:
                    raise ValueError('Unavailable local prop') from exc
        return state
    except (KeyError, ValueError, TypeError, AttributeError, IndexError, RecursionError) as exc:
        raise HTTPException(400, '快照字段或版本记录无效') from exc


def restore(s, data):
    shot = current(s)
    state = validate(s, data, shot)
    actor = director.CATALOG.get(s.cid, {})
    if actor.get('temporary'):
        from . import temp_character
        if not temp_character.matches_saved(s.directory.parent, actor):
            raise HTTPException(400, 'Temporary portrait unavailable')
    # A snapshot from a longer session must never outrank future local edits.
    ages = state['field_versions']
    ceiling = shot['version'] + 1
    if max(ages.values(), default=0) > ceiling:
        ranks = {v: max(0, ceiling-i) for i, v in enumerate(sorted(set(ages.values()), reverse=True))}
        ages = {k: ranks[v] if v else 0 for k, v in ages.items()}
    saved = recordings.reset_visuals(s, shot, fields=state['fields'], versions=ages, prompt=data['prompt'], reason='snapshot')
    s.role_name = (saved.get('guest') or director.CATALOG[s.cid]).get('prompt_name')
    performance.set_performance_mode(s, state['performance_mode'], home=state['home_mode'])
    s.apply_language(dict(switch_language=True, target=state['language'],
                          ui_language=state['ui_language'], pinned=state['pinned']))
    result = dict(prompt=s.prompt, revision=s.revision, performance_mode=s.performance_mode,
                  cast=director.cast.public(saved),
                  queued=True, shot_version=saved['version'], **s.language_state())
    s.emit('snapshot_loaded', **result)
    s.emit('redraw_queued', after_sequence=s.sequence)
    recordings.queue_root(s, saved)
    return dict(ok=True, message='已加载，正在重绘', **result)
