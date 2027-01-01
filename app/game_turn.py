"""Game-only serial planning and a latest-wins target mailbox for the native worker."""

import asyncio
import time
from collections import deque
from copy import copy, deepcopy
from dataclasses import dataclass

from . import conversation, director, language
from .libraries import libraries
from .profiling import Trace


@dataclass
class Target:
    number: int
    text: str
    result: dict
    trace: Trace
    requested_at: float


class Turns:
    """One producer owns predicted state; only the native worker submits media."""

    def __init__(self, s):
        self.session = s
        self.queue = deque()
        self.mailbox = self.target = self.view = None
        self.task = None
        self.number = 0
        self.transition = None
        self.stopped = False
        self.revision = s.revision
        self.attachment = s.attachment
        self.running = False
        self.time_s = 0.0
        self.clock_sequence = 0

    def current(self):
        s = self.session
        return (not self.stopped and not s.closed and s.performance_mode == 'game'
                and s.revision == self.revision
                and s.attachment == self.attachment)

    async def put(self, text, *, receipt=False):
        if not self.current():
            return dict(superseded=True)
        future = asyncio.get_running_loop().create_future()
        self.queue.append((text, future, time.time()))
        if self.task is None or self.task.done():
            self.task = self.session.track(self.produce())
        # The HTTP client also consumes the ordered event stream. Acknowledge
        # admission only. The same producer still owns planning and errors.
        # Voice and callers needing the final target keep their completion fence.
        if receipt:
            return dict(revision=self.revision, game_queued=True)
        return await asyncio.shield(future)

    def stop(self, reason):
        if self.stopped:
            return
        self.stopped = True
        self.mailbox = self.target = self.view = None
        while self.queue:
            _, future, _ = self.queue.popleft()
            if not future.done():
                future.set_result(dict(superseded=True))
        if self.task and self.task is not asyncio.current_task():
            self.task.cancel()
        self.session.pipeline_signal.set()
        self.session.emit('game_stopped', reason=reason)

    def snapshot(self):
        s = self.session
        view = copy(s)
        # prepare() may mutate local language/decision flags. No live mutable
        # planner state or media ownership crosses into this private view.
        view.history = deepcopy((self.view or s).history)
        view.debug = deepcopy(s.debug)
        view.events = []
        view.anchor_refs = {}
        view.refresh_roots = {}
        view.emit = lambda *args, **kwargs: None
        record = deepcopy(self.target or director.load(s))
        record.pop('identity_refresh', None)
        record.pop('take_seconds', None)
        record['tail'] = None
        view._game_planning_record = record
        view.cid = record['preset']
        view.history_version = record['version']
        if self.transition and s.mode_version != self.transition[2]:
            self.transition = None
        if self.transition:
            view.performance_mode, view.home_mode, _ = self.transition
        if self.view:
            view.language = self.view.language
            view.ui_language = self.view.ui_language
            view.preference = self.view.preference
        return view

    async def produce(self):
        from . import server
        while self.current() and self.queue:
            text, future, requested_at = self.queue.popleft()
            try:
                libraries.check(self.session.library)
                self.number += 1
                number = self.number
                view = self.snapshot()
                trace = Trace(session=view.id, revision=self.revision)
                start = time.perf_counter()
                self.session.emit('game_planning', target=number)
                # One planner pass, without a render lease, playback reservation,
                # speculative preview, retry or second provider request.
                result = await conversation.prepare(view, text, server.LLM, trace)
                if not self.current():
                    return
                result = await control_plan(view, result, text)
                if not self.current():
                    return
                replaced = None
                if result['parts']:
                    # Durable fields include preceding shots and turns. Only the
                    # final visual target and latest spoken line enter the mailbox.
                    part = deepcopy(result['parts'][-1])
                    transition = next((p['shot']['mode_change'] for p in reversed(result['parts'])
                                       if 'mode_change' in p['shot']), self.transition)
                    if transition:
                        self.transition = transition
                        part['shot']['mode_change'] = transition
                    if any(p['shot'].get('world_exit') for p in result['parts']):
                        part['shot']['world_exit'] = True
                    part['text'] = next((p['text'] for p in reversed(result['parts']) if p['text']), '')
                    timing = dict(result['timing'], segment_count=1)
                    if 'estimated_s' in part:
                        timing.update(estimated_s=part['estimated_s'], window_estimates_s=[part['estimated_s']])
                    result = dict(result, parts=[part], text=part['text'], timing=timing)
                    parent = result['record']
                    fields = deepcopy(part['shot']['fields'])
                    version = parent['version'] + 1
                    self.target = dict(parent, fields=fields, version=version, tail=None,
                                       field_versions=director.next_versions(
                                           parent.get('field_versions', {}), parent['fields'], fields, version))
                    if self.mailbox:
                        replaced = self.mailbox.number
                    self.mailbox = Target(number, text, result, trace, requested_at)
                    self.session.pipeline_signal.set()
                else:
                    self.target = deepcopy(result['record'])
                    if result.get('language'):
                        self.session.apply_language(result['language'])
                        if self.mailbox:
                            self.mailbox.result['language'] = result['language']
                    self.session.emit('generation_done')
                if result.get('language'):
                    view.apply_language(result['language'])
                view.history = (view.history + [dict(role='user', content=text),
                                               dict(role='assistant', content=result['text'])])[-12:]
                self.view = view
                trace.add('llm_total', start, time.perf_counter(), game_target=number)
                self.session.emit('game_target', target=number, supersedes=replaced,
                                  queued=bool(result['parts']),
                                  planning_ms=round((time.perf_counter()-start)*1000))
                if not future.done():
                    future.set_result(dict(revision=self.revision, game_target=number,
                                           **self.session.language_state()))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # A failed plan keeps the last accepted target. Never replan.
                self.session.emit('error', stage='game_planning', message=str(exc), automatic_retry=False)
                if not future.done():
                    future.set_result(dict(revision=self.revision, error='game_planning'))
            finally:
                if not future.done():
                    future.set_result(dict(superseded=True))
                if not self.current():
                    self.stop('stale')

    def reserve_window(self):
        from .playback_clock import ledger
        s = self.session
        clock = ledger(s)
        # A second successor is insurance against delivery jitter. On a
        # healthy link commit its controls near the end of the visible window,
        # leaving a full queued clip plus a short download margin. Never
        # derive playback progress from server wall time.
        # When a full queue finally drains one slot, don't impose a second
        # window of waiting on a control already blocked for a whole clip.
        recovering = (self.mailbox and clock.paused
                      and time.time() - self.mailbox.requested_at >= 4)
        if clock.pending == 1 and not recovering and not clock.slow_link and clock.remaining > .45:
            return False
        return clock.reserve('segment:'+str(s.sequence+1))

    def dispatch(self):
        """Called by the single render owner after publication and enhancement."""
        s = self.session
        if (not self.current() or not self.mailbox or s.active_render or s.texts
                or (s.reply_task and not s.reply_task.done())):
            return False
        if not self.reserve_window():
            return False
        target, self.mailbox = self.mailbox, None
        s.emit('game_dispatched', target=target.number)
        self.start()
        self.update_clock()
        result = deepcopy(target.result)
        actual = director.load(s)
        shot = result['parts'][0]['shot']
        edits = {key: shot['fields'].get(key, '') for key in actual['fields'].keys() | shot['fields'].keys()
                 if actual['fields'].get(key) != shot['fields'].get(key)}
        shot['edits'] = edits
        shot['changed'] = shot.get('reset', False) or bool(edits.keys() - {'pose', 'camera', 'identity'})
        if actual['fields'].get('world') and not shot['fields'].get('world'):
            shot['world_exit'] = True
        record = dict(result['record'], version=actual['version'], tail=actual.get('tail'),
                      fields=actual['fields'], field_versions=actual.get('field_versions', {}),
                      game_target=target.number, game_time_s=self.time_s)
        if (record['preset'] != actual['preset'] or result['record'].get('identity_refresh')
                or record.get('guest') != actual.get('guest')):
            record['tail'] = None
            record['identity_refresh'] = True
            record['pending_language'] = result['language']
        # Rebase complete desired fields on the last successful media parent.
        # Failed renders cannot roll back later commands or lend an uncommitted tail.
        s.reply_parent = s.idle_anchor = None
        s.turn_refresh = False
        s.command_hold = s.deciding = False
        s.trace = target.trace
        s.request_at = target.requested_at
        s.last_user = target.text
        s.seed = None
        s.take_seconds = None
        s.directed_parts, s.shot_record = result['parts'], record
        s.texts.append((s.revision, result['text']))
        s.done = True
        s.emit('user', text=target.text, verbatim=False, game_target=target.number)
        s.emit('direction', intent=director.intent(result['parts'][0]['shot'], record['preset'] != s.cid),
               target_role=record['preset'], **result['timing'])
        s.apply_language(result['language'])
        s.emit('generation_done')
        return True

    def start(self, parent_sequence=None):
        if not self.running:
            self.clock_sequence = self.session.sequence if parent_sequence is None else parent_sequence - 1
        self.running = True

    def update_clock(self):
        """Generated media time, not a claim of deterministic physics simulation."""
        latest = self.clock_sequence
        for event in reversed(self.session.events):
            if event['event'] != 'segment' or event['revision'] != self.revision:
                continue
            if event['sequence'] <= self.clock_sequence:
                break
            self.time_s += event['duration']
            latest = max(latest, event['sequence'])
        self.clock_sequence = latest

    def advance(self):
        """Continue committed game dynamics without waiting for input or planning.

        This is another native H3 window, conditioned on the last committed tail.
        It never replays a transient action or line and never borrows predicted
        state from a planner that has not finished. The native worker remains
        the sole render owner, including required serial enhancement.
        """
        from . import lifecycle, camera_panel
        s = self.session
        if (not self.current() or not self.running or self.mailbox or s.active_render or s.texts
                or s.command_hold or s.root_pending or s.mode_cut_pending or s.control_pending
                or s.recording or s.display_redraw or s.refreshing_idle
                or (s.reply_task and not s.reply_task.done())
                or time.monotonic() - s.last_seen >= lifecycle.TIMEOUT):
            return False
        actual = director.load(s)
        if not actual.get('tail'):
            return False
        previous = next((e for e in reversed(s.events) if e['event'] == 'segment'
                         and e['revision'] == s.revision), None)
        if not previous:
            return False
        if not self.reserve_window():
            return False
        self.update_clock()
        shot = director.plan(actual['fields'], dict(action_mode='keep', action='', action_name='',
                             conflicts_active=False, changes=[], reset=False))
        shot.update(quiet_transition=True, language=s.language,
                    action=('Continue the current physical motion and environmental dynamics from the incoming '
                            'state, obeying the established world rules and current player controls. '
                            'Preserve a directed stationary pose. Do not repeat a completed one-time action.'))
        if rules := actual['fields'].get('world_rules'):
            shot['action'] += ' World rules: ' + rules
        camera_panel.apply(shot)
        s.trace = Trace(session=s.id, revision=s.revision)
        s.request_at = time.time()
        s.reply_parent = s.idle_anchor = None
        s.turn_refresh = False
        s.seed = s.take_seconds = None
        self.number = max(1, self.number)
        s.shot_record = dict(actual, game_target=previous.get('game_target') or self.number, game_continuation=True,
                             game_time_s=self.time_s)
        s.directed_parts = [dict(text='', shot=shot)]
        s.texts.append((s.revision, ''))
        s.done = True
        s.emit('game_advance', parent_sequence=previous['sequence'], game_time_s=self.time_s,
               model_calls=0, planning=bool(self.task and not self.task.done()))
        return True


async def control_plan(view, result, text):
    """Apply visual operator decisions to the target, never to a live media parent."""
    if 'system_command' not in result:
        return result
    from . import camera, camera_panel, cast, system_commands, server
    command = result['system_command']
    record = deepcopy(result['record'])
    op = command['op']
    if op == 'camera':
        _, panel = camera_panel.preview(view, record, command['action'], camera_panel.origin.get())
        if panel:
            record['fields']['camera'] = dict(camera.read(record['fields']), panel=panel)
    elif op in ('add_actor', 'replace_actor', 'remove_actor'):
        command = dict(command)
        if op != 'remove_actor':
            command['name'] = system_commands._name(command, text)
        actor, fields, _ = cast.edit(record, command)
        record = dict(record, fields=fields, preset=actor['id'],
                      guest=actor if actor['id'].startswith('guest-') else None)
    elif op == 'language':
        system_commands._language(view, command)
        return dict(result, language=dict(language.current(view), switch_language=True, switch_only=True))
    elif op == 'volume':
        percent = command.get('percent')
        if type(percent) is not int or not 0 <= percent <= 100:
            raise cast.CommandError('invalid_volume')
        await server.save_options(dict(debug=dict(server.engine.load()['debug'], output_volume=percent)), render=False)
        return result
    else:
        raise cast.CommandError(op)
    decision = dict(language.current(view), switch_language=False, switch_only=False)
    shot = director.plan(record['fields'], dict(action_mode='keep', action='', action_name='', camera='',
                                              changes=[], reset=False, conflicts_active=False))
    shot.update(quiet_transition=True, language=view.language)
    camera_panel.apply(shot)
    parts = [dict(text='', shot=shot, estimated_s=4.167)]
    return dict(result, record=record, parts=parts, text='', language=decision)


def get(s):
    turns = getattr(s, 'game_turns', None)
    if turns is None or not turns.current():
        if turns:
            turns.stop('replaced')
        turns = s.game_turns = Turns(s)
    return turns


def stop(s, reason):
    if turns := getattr(s, 'game_turns', None):
        turns.stop(reason)
        s.game_turns = None


def busy(s):
    turns = getattr(s, 'game_turns', None)
    return bool(turns and turns.current() and (turns.mailbox or turns.queue
                                             or (turns.task and not turns.task.done())))


def published(s, sequence):
    """A delayed clip_start still identifies its audio after mailbox replacement."""
    if getattr(s, 'performance_mode', None) == 'game':
        return next((e for e in reversed(getattr(s, 'events', ())) if e['event'] == 'segment'
                     and e.get('game_target') and e.get('sequence') == sequence
                     and e['revision'] == s.revision), None)


def state(s):
    turns = getattr(s, 'game_turns', None)
    return deepcopy(turns.target) if turns and turns.current() and turns.target else director.load(s)


async def submit(mic, command):
    if not mic.current(command.generation):
        return dict(superseded=True)
    return await get(mic.session).put(command.text)
