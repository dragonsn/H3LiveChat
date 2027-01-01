"""Coalesce visual controls into one silent window on the session's native worker."""
import time

from . import camera, camera_panel, cast, director, recordings, state_reset, worldcam
from .profiling import Trace

COALESCE_SECONDS = .12


def busy(s):
    # A published segment awaiting a played ACK is not a writer.
    return bool(recordings.busy(s) or s.refreshing_idle or s.display_redraw)


def projected(s, record):
    pending = s.control_pending or {}
    if pending.get('reframe'):
        record = dict(record, fields=state_reset.reset_fields(record, 'mode', mode=s.performance_mode), camera_reset=True)
    if state := pending.get('panel'):
        fields = record['fields']
        return dict(record, fields=dict(fields, camera=dict(camera.read(fields), panel=state)))
    return record


def camera_event(s, record, action, source):
    """Stage changes made during speech without invalidating its in-flight commit."""
    pending = s.control_pending or {}
    deferred = busy(s) or bool(pending.get('panel') or pending.get('reframe'))
    before = record
    view = projected(s, record)
    action, panel = camera_panel.preview(s, view, action, source)
    if panel and not deferred:
        record = camera_panel.save(s, record, panel)
    event = dict(ok=True, op='camera', action=action, shot_version=record['version'],
                 offline=action in camera_panel.EFFECTS, model_calls=0)
    if panel:
        schedule(s, event, panel if deferred else None, before=before)
    event['render_pending'] = bool(s.control_pending)
    event['cast'] = cast.public(projected(s, record))
    s.emit('system_command', **event)
    return event


def schedule(s, event, panel=None, *, before=None):
    if not event.get('ok') or s.cid == cast.VACANT:
        return
    op = event['op']
    action = event.get('action') or event.get('view') or op
    if op == 'camera':
        if action == 'keep':
            # Cancel only a pending move. Focus and pose edits still need their window.
            pending = s.control_pending
            if not pending:
                return
            pending['panel'] = panel
            if pending.get('other'):
                pending['control'] = pending['other']
            else:
                s.control_pending = None
                s.command_hold = False
            return
        if event.get('offline') or action == 'off':
            return
    elif op in ('add_actor', 'replace_actor', 'remove_actor'):
        actors = director.load(s)['fields'].get('actors', {})
        if actors.get(event.get('slot'), {}).get('offstage'):
            return
    elif op not in ('add_prop', 'remove_prop', 'pose_view', 'performance_mode'):
        return
    previous = s.control_pending or {}
    control = dict(trigger='system_command', op=op, action=action)
    move = op == 'camera' and action in camera_panel.PRESETS
    # Panel bookkeeping changes the scope hash before the picture changes.
    # Validate the parent against the actual displayed world, never the new lens.
    source = previous.get('source')
    if not previous and before and not panel:
        source = worldcam.scope(before['preset'], before['fields'])
    s.control_pending = dict(control=control, panel=panel, source=source,
                             reframe=op == 'performance_mode' or previous.get('reframe'),
                             other=previous.get('other') if move else control,
                             due=time.monotonic() + COALESCE_SECONDS)
    s.command_hold = True
    s.playout.yield_pending()
    s.pipeline_signal.set()
    if not previous:
        s.emit('control_render_queued', **control)


def dispatch(s):
    """Called only by the worker, between complete jobs. Never wait for playback."""
    pending = s.control_pending
    if not pending or busy(s) or len(s.pipeline_outstanding) >= 2:
        return .2
    remaining = pending['due'] - time.monotonic()
    if remaining > 0:
        return remaining
    s.command_hold = False
    try:
        record = director.load(s)
        panel = pending['panel']
        if panel:
            if not camera_panel.available(s) or record['fields'].get('pose_view'):
                return .2
            pending['source'] = worldcam.scope(record['preset'], record['fields'])
        # Apply the draft on top of the last published endpoint. Do not create a
        # hidden intermediate version that would stale the next panel click.
        record = projected(s, record)
        if panel and panel['queued']:
            record.pop('camera_reset', None)
    finally:
        s.control_pending = None
    s.trace = Trace(session=s.id, revision=s.revision)
    s.turn_refresh = False
    s.seed = None
    recordings.queue_root(s, dict(record, control_source=pending['source']),
                          control=pending['control'], continuation=True)
    return .2
