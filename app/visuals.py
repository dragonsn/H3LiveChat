"""Session-local visual lineage boundaries. All mutations run on the event loop."""
import re
import time

from . import director, refresh
from .playout import Playout


def dialogue_refresh(s):
    """Decide once at input, before planning or speculative rendering."""
    policy = s.dialog_refresh
    return (s.performance_mode == 'dialogue'
            and (policy['mode'] == 'every_turn'
                 or time.monotonic() - s.lineage_start >= policy['seconds']))


def style_change(before, shot):
    """Only effective look edits retire the image, not echoes or incidental set cleanup."""
    fields = shot['fields']
    edits = shot.get('edits', fields)
    return any(k in edits and before.get(k) != fields.get(k) for k in (*director.STYLE_FIELDS, 'appearance'))


def discontinuity(before, shot, *, directed=False):
    fields = shot['fields']
    return (style_change(before, shot) or shot.get('reset') or 'mode_change' in shot
            or shot.get('teleport') or shot.get('location_jump')
            or (not directed and bool(re.search(r'\b(?:teleports?|teleported|teleporting|instantly relocates?)\b',
                                                shot.get('action', ''), re.I)))
            or any(before.get(k) != fields.get(k) for k in ('scene', 'world'))
            or (not directed and any(before.get(k) != fields.get(k) for k in ('actors', 'cast_focus')))
            or director.lens.needs_cut(before, shot))


def take_boundary(before, shot):
    """Name the reason to discard a published frame. Roster edits alone never cut."""
    fields = shot['fields']
    if style_change(before, shot):
        return 'style_change'
    if shot.get('camera_cut') or director.lens.needs_cut(before, shot):
        return 'explicit_cut'
    if discontinuity(before, shot, directed=True):
        return 'scene_or_reset'
    if any(k in shot['edits'] for k in director.WARDROBE):
        return 'wardrobe'
    for key, spec in fields.get('actors', {}).items():
        old = before.get('actors', {}).get(key)
        if old and not spec.get('offstage') and spec.get('outfit') != old.get('outfit'):
            return 'wardrobe'

    def appearance(state):
        return [a for a in director.without_body_pose(state.get('attributes', ()))
                if director.scoped_attribute(a).get('scope') == 'character']

    if appearance(before) != appearance(fields):
        return 'appearance'
    return None


def take_cut(before, shot):
    return bool(take_boundary(before, shot))


def reset_reason(before, shot, changing=False, timed=False, mode=False):
    """Safe public trigger codes, independent of prompt or character text."""
    if changing:
        return 'lead_recast'
    if shot.get('world_exit'):
        return 'world_exit'
    if mode or 'mode_change' in shot:
        return 'mode_change'
    if style_change(before, shot):
        return 'style_change'
    if shot.get('camera_reset'):
        return 'camera_reset'
    if any(before.get(k) != shot['fields'].get(k) for k in ('scene', 'world')):
        return 'scene_or_reset'
    if director.lens.needs_cut(before, shot):
        return 'explicit_cut'
    if shot.get('reset'):
        return 'state_reset'
    return 'timed_refresh' if timed else 'continuity'


def clear_tail(s, record, *, fields=None, versions=None, force=False, notify=True, replacement=None, reason="continuity"):
    """Keep field ages and dialogue history across a visual-only boundary."""
    saved = record
    if force or record.get('tail'):
        saved = director.commit(s, record['version'], record['preset'],
                                record['fields'] if fields is None else fields,
                                replacement, record.get('guest'), versions=versions)
    if fields is None and s.history_version == record['version']:
        s.history_version = saved['version']
    # Retire this flow only. Pending idle children check flow identity and version.
    s.playout = Playout()
    s.displayed = s.pinned_scene = s.reply_parent = s.idle_anchor = s.anchor_version = None
    s.tail = s.tail_cid = s.redraw_pending = None
    s.anchor_refs.clear()
    s.refresh_roots.clear()
    try:
        refresh.snapshot(s).unlink(missing_ok=True)
    except OSError:
        # An open file cannot roll back the durable shot. Restore checks the parent.
        pass
    s.idle_hold_until = 0
    s.lineage_start = time.monotonic()
    s.visual_floor = s.sequence - int(replacement is not None)
    # A speech redraw already published its new parent in this commit.
    # Retire the old branch, not the children of the replacement version.
    replaced = replacement is not None and reason == 'manual_redraw'
    s.visual_version = record['version'] if replaced else saved['version']
    s.emit('visual_reset' if notify else 'clip_reset', after_sequence=s.visual_floor, shot_version=saved['version'],
           reason=reason, **({'retired_version': s.visual_version} if replaced else {}))
    return saved
