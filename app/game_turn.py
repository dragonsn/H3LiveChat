"""Prepare one validated game turn while the current take is playing."""

import asyncio
import time
from copy import copy, deepcopy
from dataclasses import dataclass

from . import conversation, director, idle, lead_switch, lifecycle, providers
from .gpu_guard import guard
from .libraries import libraries
from .profiling import Trace


def context(s, record=None):
    """A cached direction is valid only for these inputs and this committed shot."""
    if record is None:
        record = director.load(s)
    return (record['version'], s.cid, s.prompt, s.language, s.ui_language, s.preference,
            s.performance_mode, s.home_mode, s.mode_version, s.history_version,
            deepcopy(s.history), deepcopy(s.debug))


@dataclass
class Plan:
    source: tuple
    result: dict
    parent: dict
    visual_warning: bool = False

    def matches(self, s):
        record = director.load(s)
        return self.parent == record and self.source == context(s, record)

    def overlap(self, mic):
        """Only one verified, silent control may render behind the last playing clip."""
        result = self.result
        if (result.get('game_gesture') and not result['text'] and len(result['parts']) == 1
                and result['record']['preset'] == mic.session.cid
                and (tail := mic.buffered_tail()) and self.matches(mic.session)):
            return tail


@dataclass
class EndState:
    """Private prediction from a complete, validated render queue. No media pointers."""
    revision: int
    mode_version: int
    record: dict
    history: list


def predict_end(s, record, chunks):
    if (not getattr(s, 'game_input', None) or s.performance_mode != 'game'
            or record['preset'] != s.cid or record.get('recording_opening')
            or any('mode_change' in chunk[0]['shot'] for chunk in chunks)):
        return None
    from . import language
    version, before = record['version'], record['fields']
    versions = record.get('field_versions', {})
    guest = record.get('guest')
    identity = director.cast_identity(guest or director.active_catalog()[s.cid])
    published = []
    for chunk in chunks:
        shot = chunk[0]['shot']
        after = dict(director.normalize_fields(shot['fields']), identity=identity)
        version += 1
        versions = director.next_versions(versions, before, after, version)
        before = after
        published.append(language.published_delta(shot, [p['text'] for p in chunk], published))
    expected = dict(version=version, fields=before, field_versions=versions, preset=s.cid, guest=guest)
    history = (s.history + [{'role':'user', 'content':s.last_user},
                            {'role':'assistant', 'content':''.join(published)}])[-12:]
    return EndState(s.revision, s.mode_version, expected, history)


@dataclass
class Draft:
    """An unvalidated model response. Only a fresh request against published state can use it."""
    end: EndState
    source: tuple
    messages: list
    schema: dict
    provider: tuple
    response: tuple
    reused: bool = False

    def matches(self, s, record, request, url):
        self.reused = (s.revision == self.end.revision and context(s, record) == self.source
                       and all(record.get(k) == v for k, v in self.end.record.items())
                       and request.messages == self.messages and request.schema == self.schema
                       and self.provider == providers.configuration(url))
        return self.reused


async def draft_during_render(mic, command, url, end):
    s = mic.session
    if lead_switch.identity_turn(command.text) is not None:
        return  # The foreground turn resolves the speaker before any dialogue call.
    libraries.check(s.library)
    if guard.mode() not in ('external', 'cpu'):
        return  # A speculative call must never trigger a GPU demotion.
    status = await guard.ensure()
    if status.get('mode') not in ('external', 'cpu'):
        return  # Never contend with a local GPU planner during a render.
    async with guard.lease:
        if not mic.current(command.generation) or s.game_end is not end or end.mode_version != s.mode_version:
            return
        snapshot = copy(s)
        snapshot.history, snapshot.history_version = deepcopy(end.history), end.record['version']
        from .cast import CommandError
        try:
            request = conversation.director_request(snapshot, command.text, end.record)
        except CommandError:
            return  # The foreground turn reports an ambiguous selection.
        source = context(snapshot, end.record)
        trace = Trace(session=s.id, revision=s.revision)
        provider = providers.configuration(url)
        start = time.perf_counter()
        response = await request.generate(url, trace)
        if (not mic.current(command.generation) or end.revision != s.revision
                or end.mode_version != s.mode_version):
            return
        s.emit('game_draft', number=command.number, state='generated', sequence=mic.playback.sequence,
               duration_s=round(time.perf_counter()-start, 3), version=end.record['version'])
        return Draft(end, source, request.messages, deepcopy(request.schema), provider, response)


def stable(s):
    # The worker writes history after publishing the last segment. Wait for
    # that commit even if the client has already acknowledged the segment.
    return (s.done and not s.api_waiting and not lifecycle.foreground(s)
            and not s.root_pending and not s.mode_cut_pending)


async def prepare_ahead(mic, command, url, draft=None):
    s = mic.session
    await lifecycle.ensure(s)
    await guard.ensure()
    async with guard.lease:
        if not mic.current(command.generation) or not stable(s):
            return
        snapshot = copy(s)
        snapshot.history = deepcopy(s.history)
        snapshot.debug = deepcopy(s.debug)
        parent = director.load(snapshot)
        source = context(snapshot, parent)
        trace = Trace(session=s.id, revision=s.revision)
        start = time.perf_counter()
        # No first-segment callback, public events, writes to live language,
        # GPU generation or renderer reservation before the handoff.
        try:
            options = {'draft': draft} if draft is not None else {}
            result = await conversation.prepare(snapshot, command.text, url, trace, **options)
        except ValueError:
            # A newly committed shot invalidates the old plan during
            # validation as well as between completion and handoff.
            if mic.current(command.generation) and context(s) != source:
                return
            raise
        if not mic.current(command.generation):
            return
        # Keep speculative notices private until this plan wins the handoff.
        plan = Plan(source, result, parent, any(m['name'] == 'non_english_visual_warning' for m in trace.marks))
        if stable(s) and plan.matches(s):
            s.emit('game_plan', number=command.number, sequence=mic.playback.sequence,
                   draft_reused=bool(draft and draft.reused and result['timing']['model_calls'] == 1),
                   duration_s=round(time.perf_counter()-start, 3), shots=len(result['parts']))
            await mic.report(command, 'ready')
            return plan


async def submit(mic, command):
    from . import server
    s = mic.session
    planned = draft = tried = None
    while mic.current(command.generation):
        end = getattr(s, 'game_end', None)
        if (end is not None and end is not tried and s.active_render and end.revision == s.revision
                and end.mode_version == s.mode_version):
            tried = end
            draft = None
            try:
                draft = await draft_during_render(mic, command, server.LLM, end)
            except Exception as exc:
                # A failed optimization leaves the original command in order.
                if mic.current(command.generation):
                    s.emit('game_draft', number=command.number, state='unavailable', reason=type(exc).__name__)
            continue
        if stable(s):
            libraries.check(s.library)
            tail = planned.overlap(mic) if planned else None
            if (tail or not mic.held()) and draft is None:
                # Use the actual endpoint at handoff. Earlier queued commands
                # may have moved the actor since the microphone heard this one.
                s.last_seen = time.monotonic()
                body = server.Message(text=command.text, attachment=mic.attachment, screen=s.displayed)
                with libraries.admission(s.library):
                    return await server.accept_message(s.id, s, body, game=True, planned=planned, game_tail=tail)
            if planned is None:
                idle.interrupt('game_input')
                planned = await prepare_ahead(mic, command, server.LLM, draft)
                draft = None
                if planned:
                    continue
        # Only a queued command waits here. Do not consume the worker's
        # pipeline signal or the SSE reader's notification.
        await asyncio.sleep(.025)
    return {'superseded': True}
