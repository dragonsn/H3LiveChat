"""Exact local controls for the durable shot. Render without director planning."""
from pathlib import Path
import re
import unicodedata

from fastapi import HTTPException

from . import dialogue, director, game_player, language, performance, recordings


# STATE_FIELDS is the persistence schema. Only attributes and ownership metadata
# are partitioned by their contents. A camera edit belongs to the character,
# while the base rig is supplied by the world and expires with it. A pose
# diagram also overrides that rig, so both domain resets retire it.
# The record envelope is managed by director.commit, outside mutable fields.
RECORD_METADATA = frozenset(('version', 'preset', 'guest', 'role_cards', 'field_versions', 'tail', 'portrait_hash'))
MOTION = frozenset(('pose', 'active_action', 'active_action_silent'))
VIEW = frozenset(('camera', 'framing', 'user_framing'))
DOMAINS = {
    'character': frozenset({'identity', 'appearance', *director.WARDROBE, *MOTION, *VIEW, 'pose_view', 'actors', 'cast_focus'}),
    'world': frozenset({*director.WORLD_FIELDS, *director.ENVIRONMENT, *director.AMBIENCE, 'prop_refs'}),
}
PARTITIONED = frozenset(('attributes', 'user_fields'))
ATTRIBUTE_OWNER = {'character': 'character', 'scene_prop': 'world', 'persistent': 'world'}
SCOPES = {
    'all': director.STATE_FIELDS, 'fresh': director.STATE_FIELDS,
    'character': DOMAINS['character'], 'world': DOMAINS['world'] | VIEW | {'pose_view'},
    'style': frozenset(director.STYLE_FIELDS), 'clothes': frozenset(director.WARDROBE),
    'action': MOTION, 'camera': VIEW, 'mode': VIEW,
}


_TARGETS = {'\u98ce\u683c': 'style', '\u6e32\u67d3\u98ce\u683c': 'style',
            '\u706f\u5149': 'style', '\u5149\u7167': 'style', '\u8c03\u8272': 'style',
            '动作': 'action', '衣服': 'clothes', '服装': 'clothes', '服饰': 'clothes',
            '相机': 'camera', '镜头': 'camera', '角色': 'character', '状态': 'all'}
_ENGLISH = {'style': 'style', 'rendering style': 'style', 'lighting': 'style', 'color grade': 'style',
            'all': 'all', 'action': 'action', 'clothes': 'clothes', 'outfit': 'clothes',
            'camera': 'camera', 'character': 'character', 'everything': 'all'}


# Only an entire instruction can bypass planning. Mentions remain available for diagnostics.
_EXIT = re.compile(
    r'(?:\u4f60)?(?:'
    r'(?:\u56de\u5230|\u8fd4\u56de|\u56de\u5f52|\u6062\u590d\u5230?)\u4e86?\u73b0\u5b9e(?:\u4e16\u754c|\u751f\u6d3b)?|'
    r'(?:\u79bb\u5f00|\u9000\u51fa)\u4e86?(?:\u8fd9\u4e2a|\u5f53\u524d)?(?:\u4e16\u754c|\u6e38\u620f|\u7535\u5f71|\u7247\u573a|\u6e38\u620f\u4e16\u754c|\u7535\u5f71\u4e16\u754c)|'
    r'\u56de\u5230\u539f\u6765\u7684(?:\u4e16\u754c|\u573a\u666f)|\u91cd\u7f6e\u4e16\u754c)(?:\u5427|\u4e00\u4e0b)?'
    r'|(?:exit|leave) (?:the |this )?(?:world|game|film|movie|film set)'
    r'|reset (?:the )?world|(?:return|go back) to (?:reality|the real world)', re.I)
_EXIT_HINT = re.compile(
    r'(?:\u56de\u5230|\u8fd4\u56de|\u6062\u590d|\u56de\u5f52).{0,8}(?:\u73b0\u5b9e|\u539f\u6765)|'
    r'(?:\u9000\u51fa|\u79bb\u5f00|\u91cd\u7f6e).{0,8}(?:\u4e16\u754c|\u6e38\u620f|\u7535\u5f71|\u7247\u573a)|'
    r'\b(?:exit|leave|reset|return to|go back to)\b.{0,18}\b(?:world|reality|game|film)\b', re.I)


def exit_hint(text):
    return _EXIT_HINT.search(text)


def command(text):
    text = ' '.join(unicodedata.normalize('NFKC', text or '').casefold().split()).rstrip(' .!?,;:。、~')
    text = re.sub(r'^please[ ,]+', '', text)
    text = re.sub(r'^(?:(?:请|麻烦)\s*你?\s*(?:帮\s*我)?|帮\s*我)[, ]*', '', text)
    compact = text if text.isascii() else text.replace(' ', '')
    if _EXIT.fullmatch(compact):
        return 'world'
    verb, _, target = text.partition(' ')
    if verb in ('reset', 'default'):
        return _ENGLISH.get(target)
    text = text.replace(' ', '')
    if text in ('全部重置', '重置全部', '全部重置角色', '重置全部角色', '重置所有角色',
                '设成默认的', '设为默认的', '设成默认', '设为默认', '恢复默认', '恢复默认的'):
        return 'all'
    if text in ('恢复镜头', '恢复相机'):
        return 'camera'
    target = re.sub(r'^(?:重置|(?:设置?[成为]|恢复)?默认的?)', '', text)
    if target != text:
        return _TARGETS.get(target)


_GARMENT = re.compile(
    r'\b(?:clothes|clothing|wardrobe|outfits?|costumes?|garments?|hats?|caps?|headwear|helmets?|'
    r'eyewear|(?:sun|eye)?glasses|goggles|accessor(?:y|ies)|jewel(?:ry|lery)|necklaces?|earrings?|'
    r'bracelets?|rings?|scar(?:f|ves)|ties?|belts?|gloves?|shirts?|blouses?|tank tops?|sleeves?|dress(?:es)?|gowns?|'
    r'overcoats?|coats?|jackets?|waistcoats?|vests?|robes?|suits?|sweaters?|hoodies?|trousers|pants|'
    r'jeans|shorts|skirts?|shoes?|boots?|sneakers?|socks?|footwear|uniforms?|underwear)\b', re.I)


def clear_camera(fields):
    """Replace the entire camera with the base rig, including on legacy snapshots."""
    cam = fields.get('camera') or {}
    if fields.get('world'):
        base = (cam.get('reset_view') or fields.get('world_camera_default')
                or fields.get('camera_mode') or cam.get('default') or director.CHAT_CAMERA)
    else:
        base = director.CHAT_CAMERA
    for key in director.lens.LEGACY:
        fields.pop(key, None)
    fields['camera'] = dict(default=base)
    if 'user_fields' in fields:
        owners = [key for key in fields['user_fields']
                  if key not in ('camera', 'framing', 'user_framing')]
        if owners:
            fields['user_fields'] = owners
        else:
            fields.pop('user_fields', None)


def attribute_owner(item):
    # Preserve legacy behavior for unscoped character effects after prop migration.
    return ATTRIBUTE_OWNER[director.scoped_attribute(item).get('scope', 'character')]


def reset_fields(record, kind, *, mode=None):
    """Project the preserved domain onto a clean snapshot of the selected lead."""
    if kind not in SCOPES:
        raise ValueError('Unknown reset command')
    keys = SCOPES[kind]
    defaults = {}
    if kind not in ('camera', 'mode', 'action'):
        defaults = director.initial_fields(director.cast.lead(record))
    if kind in ('all', 'fresh'):
        return defaults

    before = director.normalize_fields(record['fields'])
    # Only named fields can survive. Do not copy an old world_return into a
    # world reset: it can contain a prior user style and locked camera.
    fields = {k: v for k, v in defaults.items() if k in keys}
    keep = (DOMAINS['character'] | DOMAINS['world']) - keys
    fields.update((k, v) for k, v in before.items() if k in keep)
    if kind in ('camera', 'mode') or (kind == 'character' and before.get('world')):
        fields['camera'] = before['camera']
        clear_camera(fields)

    if game_player.occupied(before) and (kind == 'world' or kind == 'mode' and mode in ('dialogue', 'director')):
        game_player.retire_motion(fields)
        game_player.clear(fields)
    attrs = before.get('attributes', ())
    if kind in DOMAINS:
        attrs = [a for a in attrs if attribute_owner(a) != kind]
        attrs.extend(a for a in defaults.get('attributes', ()) if attribute_owner(a) == kind)
    elif kind == 'action':
        attrs = director.without_body_pose(attrs)
    elif kind == 'clothes':
        attrs = [a for a in attrs if a.get('scope') == 'scene_prop' or not (
            _GARMENT.search(a['target']) or _GARMENT.search(a['property']) or a['property'].lower() == 'worn')]
    director.set_attributes(fields, attrs)
    owners = set(before.get('user_fields', ())) & keep & fields.keys()
    if owners:
        fields['user_fields'] = sorted(owners)
    return director.normalize_fields(fields)


def exit_plan(s, record):
    """Submit one spoken homecoming through ordinary atomic shot publication."""
    fields = reset_fields(record, 'world')
    current = language.current(s)
    line = {'zh': '\u6211\u56de\u5230\u73b0\u5b9e\u4e16\u754c\u4e86\u3002', 'en': "I'm back in reality.",
            'ja': '\u73fe\u5b9f\u306b\u623b\u308a\u307e\u3057\u305f\u3002',
            'ko': '\ud604\uc2e4\ub85c \ub3cc\uc544\uc654\uc5b4\uc694.'}[language.LOCALES[current['target']]]
    shot = dict(fields=fields, action_mode='keep', action='', action_name='', conflicts_active=False,
                explicit_fields=[], explicit_attributes=[], edits={}, changed=True, reset=True,
                world_exit=True, acknowledgement=True, language=current['target'])
    _, change = performance.transition(dict(op='exit'), record['fields'],
                                       (s.performance_mode, s.home_mode, s.mode_version))
    if change:
        shot['mode_change'] = change
    seconds = dialogue.estimate(line, code=current['target'])
    return dict(parts=[dict(text=line, shot=shot, estimated_s=seconds)], record=record, text=line, world_exit=True,
                language=dict(current, switch_language=False, switch_only=False),
                timing=dict(segment_count=1, model_calls=0, calls=[], parse_s=0., requested_seconds=0,
                            estimated_s=seconds, window_estimates_s=[seconds]))


def apply(s, kind, *, action=None):
    """Reset one scope and retire its visual lineage. Mode changes restage only the lens."""
    if kind == 'fresh':
        if (s.active_render or s.api_waiting or s.preparing or s.recording or s.refreshing_idle
                or getattr(s, 'display_redraw', None) or (s.reply_task and not s.reply_task.done())):
            raise HTTPException(409, 'reset_busy')
    try:
        # World controls also work before a call has rendered its first frame.
        first = kind in ('fresh', 'world', 'mode') and not (s.directory / 'shot.json').exists() and s.sequence == 0
        if s.closed or (not first and not (s.directory / 'shot.json').is_file()):
            raise ValueError('No active shot')
        record = director.load(s)
        version = record['version']
        if first:
            record['field_versions'] = {}
        minimum_version = 0 if first else 1
        if (type(version) is not int or version < minimum_version or record['preset'] != s.cid
                or not isinstance(record['field_versions'], dict)
                or any(type(age) is not int or not 0 <= age <= version for age in record['field_versions'].values())):
            raise ValueError('Invalid shot')
        fields = reset_fields(record, kind, mode=action)
        if not director.valid_fields(fields):
            raise ValueError('Invalid reset fields')
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise HTTPException(400, 'No valid active shot to reset') from exc
    reason = {'mode': 'mode_reframe', 'camera': 'camera_reset', 'world': 'world_exit'}.get(kind, kind)
    preserve = kind in ('camera', 'mode')
    parent = director.tail(record) if preserve else None
    if preserve and not parent and getattr(s, 'anchor_version', None) == version and s.idle_anchor:
        # An idle-only call may have a displayed frame but no published speech tail.
        anchor = Path(s.idle_anchor)
        if anchor.is_relative_to(director.ROOT / 'runtime') and anchor.is_file():
            parent = anchor
    saved = recordings.reset_visuals(s, record, fields=fields, reason=reason, parent=parent,
                                     prompt='' if kind in ('all', 'fresh') else None)
    if kind == 'camera' or parent:
        saved = dict(saved, camera_reset=True)
    if kind == 'world' and s.performance_mode != s.home_mode:
        performance.set_performance_mode(s, s.home_mode, home=s.home_mode)
    if kind in ('all', 'fresh'):
        if s.performance_mode != 'dialogue' or s.home_mode != 'dialogue':
            performance.set_performance_mode(s, 'dialogue', home='dialogue')
        s.history.clear()
        s.history_version = None
        s.last_user = ''
        s.take_review = None
        s.take_seconds = None
        s.switch_revision = s.revision
    if kind == 'fresh':
        s.game_plan = s.game_end = None
        s.last_segment_seed = s.last_refresh_seed = None
        s.retired_idle = None
        s.turn_refresh = False
        s.verbatim = False
    if kind == 'mode':
        s.history_version = saved['version']
    else:
        s.emit('state_reset', kind=kind)
    op = 'performance_mode' if kind == 'mode' else 'state_reset'
    recordings.queue_root(s, saved, control=dict(trigger='system_command', op=op, action=action or kind))
    return dict(control='state_reset', kind=kind, revision=s.revision)
