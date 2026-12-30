"""Revision-fenced director review. Media and audit events remain immutable."""

import json
import secrets

from fastapi import HTTPException

from . import director, storage


def timeline(events):
    """One visible entry per completed instruction, even for multi-window takes."""
    rows = []
    current = None
    for e in events:
        if e['event'] == 'state_reset' and e.get('kind') == 'fresh':
            current = None
            rows.clear()
        elif e['event'] == 'user':
            current = dict(revision=e['revision'], text=e['text'], verbatim=e.get('verbatim', False),
                           replaces=e.get('replaces_revision'), sequences=[], captions=[])
        elif (current and e['event'] == 'segment' and e.get('take_seconds')
              and current['revision'] == e['revision']):
            current['sequences'].append(e['sequence'])
            current['captions'].append(dict(text=e.get('text', '') if e.get('audio')=='generate' else '',
                                            duration=e.get('duration') or e['take_seconds']/max(1, e.get('segment_count', 1))))
            if e.get('final_segment'):
                if len(current['sequences']) == e.get('segment_count'):
                    current.update(seconds=e['take_seconds'], version=e.get('shot_version'), character=e.get('character'))
                    if rows and current['replaces'] == rows[-1]['revision']:
                        rows.pop()
                    rows.append(current)
                current = None
    return rows


def saved_take(s, row, record):
    version = row['version']
    edits = []
    if version != record['version']:
        # Cross only an unbroken chain of server-confirmed, frame-preserving edits.
        for event in s.events:
            if (event['event'] == 'system_command' and event.get('ok')
                    and event.get('op') in ('add_actor', 'replace_actor')
                    and event.get('continuity_from') == version and version is not None
                    and event.get('shot_version') == version + 1):
                edits.append(event['slot'])
                version += 1
    if (s.performance_mode != 'director' or record['version'] != version
            or record['preset'] != row['character']):
        return None
    try:
        saved = json.loads((s.directory / ('take-%d.json' % row['revision'])).read_bytes())
        if not isinstance(saved, dict) or saved.get('revision') != row['revision']:
            return None
        source, seeds = saved.get('source'), saved.get('seeds')
        if (not isinstance(source, dict) or source.get('preset') != record['preset']
                or not isinstance(source.get('fields'), dict)
                or not isinstance(seeds, list) or len(seeds) < len(row['sequences'])
                or any(type(seed) is not int for seed in seeds)):
            return None
        if source.get('tail') is not None and (
                not isinstance(source['tail'], str) or not director.tail(source)):
            return None
    except (OSError, ValueError):
        return None
    if edits:
        # Carry the new assignments through regeneration without copying the end pose.
        roster = dict(source['fields'].get('actors', {}))
        for slot in edits:
            if slot not in record['fields'].get('actors', {}):
                return None
            roster[slot] = record['fields']['actors'][slot]
        source['fields']['actors'] = roster
    return saved


def latest(s):
    if s.performance_mode != 'director':
        return {'count': 0, 'take': None}
    rows = timeline(s.events)
    if not rows:
        return {'count': 0, 'take': None}
    row = rows[-1]
    return {'count': len(rows), 'take': row,
            'editable': saved_take(s, row, director.load(s)) is not None}


def replacement(s, body, record):
    if body.replace_revision is None:
        return None
    rows = timeline(s.events)
    item = rows[-1] if rows else None
    if (not item or item['revision'] != body.replace_revision
            or body.base_revision != s.revision or body.attachment != s.attachment
            or s.active_render or s.texts or (s.reply_task and not s.reply_task.done())):
        raise HTTPException(409, '上一段已变化或尚未完成，请重新选择。')
    saved = saved_take(s, item, record)
    if not saved:
        raise HTTPException(409, '原镜头的演员或起始画面已不可用。')
    # A new version must pass the normal commit fence. Never restore shot.json in advance.
    previous = set(saved['seeds'])
    seed = secrets.randbelow(2147483647)
    while seed in previous:
        seed = (seed + 1) % 2147483647
    return dict(source=saved['source'], seed=seed, seconds=item['seconds'], seeds=list(previous))


def begin(s, record, redo=None):
    s.take_review = dict(revision=s.revision, source=redo['source'] if redo else record,
                         seeds=redo['seeds'] if redo else [])


def source(s, current):
    if getattr(s, 'performance_mode', None) != 'director':
        return current
    draft = getattr(s, 'take_review', None)
    if draft and draft['revision'] == s.revision and draft.get('replace') is not None:
        return dict(draft['source'], version=current['version'])
    return current


def publish(s, event, seed):
    draft = getattr(s, 'take_review', None)
    if not draft or draft['revision'] != event['revision']:
        return
    if draft.get('replace') is not None:
        event['replaces_revision'] = draft['replace']
    draft['seeds'].append(seed)
    if event['final_segment']:
        storage.atomic_json(s.directory / ('take-%d.json' % event['revision']), draft)
