"""Local H3 conversation server. A single GPU queue, configurable private storage."""
import asyncio
import hashlib
import json
import os
import re
import time
import uuid
from collections import deque
from . import media,idle,latent,engine,loras,handoff,lifecycle,postprocess,dialogue
from . import character_pack, photo_characters, game_accel
from . import accounts, account_gate, cast, lead_switch, switch_plan, system_commands, command_continuation
from .profiling import InputTiming, Trace
from .gpu_guard import guard
from . import director, language, refresh, performance, state_reset, scene_snapshot, recordings, visuals, temp_character
from .playout import Playout
from .native_worker import worker
from .libraries import TEXT_LEAD, libraries
from .version import VERSION
from typing import Literal
from .utterance import bounded_text,sentences
from pathlib import Path

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / 'runtime'
RUN.mkdir(exist_ok=True)
TELA = os.getenv('H3_TELA_URL', 'http://127.0.0.1:8766')
LLM = os.getenv('H3_LLM_URL', 'http://127.0.0.1:8871/v1')
FRAMES = latent.head_frames()
FPS = 24
DURATION = FRAMES / FPS

app = FastAPI(title='H3 Live Chat')
gpu_lock = asyncio.Lock()
photo_lock = asyncio.Lock()
sessions = {}

@app.on_event('startup')
async def warm_independent_asr():
    await asyncio.to_thread(libraries.scan, RUN)
    await asyncio.to_thread(studio.restore)
    preload_ref = engine.REF2VA and os.getenv('H3_WEB_ONLY') != '1'
    if preload_ref:
        engine.check_assets()
    if os.getenv('H3_CPU_PARTITION','1')=='1':
        from . import cpu_partition
        app.state.cpu_partition=cpu_partition.activate()
    director.initialize()
    postprocess.start()
    from . import native_asr
    import numpy as np
    try:
        await asyncio.to_thread(native_asr.recognize,np.zeros(16000,dtype=np.float32))
        app.state.asr_error=None
    except Exception as e:
        app.state.asr_error=str(e)
    if preload_ref:
        cfg = engine.load()
        lifecycle.logger.info('Ref2VA checkpoint=%s lora=%s identity_voice=%s', engine.CHECKPOINT,
                              (engine.ref_adapter(cfg) or {}).get('path'), [k for k, c in director.CATALOG.items()
                              if c.get('ref') and not c.get('photo') and character_pack.has_voice(c)])
        async with lifecycle.lock:
            await lifecycle.start_locked(cfg)
    if lifecycle.LOCAL and (lifecycle.ready or lifecycle.launch_pid) and lifecycle.keep_seconds():
        lifecycle.release_at = time.monotonic() + lifecycle.KEEP_S
    app.state.gpu_guard_task=asyncio.create_task(guard.watch(
        lambda: not lifecycle.switching and (lifecycle.ready or not lifecycle.LOCAL)))
    app.state.watchdog=asyncio.create_task(lifecycle.watch(sessions,close_session))

@app.on_event('shutdown')
async def stop_gpu_guard():
    await renditions.shutdown()
    await studio.shutdown()
    await asyncio.to_thread(postprocess.stop)
    app.state.watchdog.cancel()
    await asyncio.gather(app.state.watchdog, return_exceptions=True)
    if libraries.task:
        await asyncio.shield(libraries.task)
    if lifecycle.LOCAL and (lifecycle.child or lifecycle.ready or lifecycle.launch_pid):
        async with lifecycle.lock:
            await lifecycle.stop_locked()
    from . import providers
    await providers.close()
    await director.close()
    task=getattr(app.state,'gpu_guard_task',None)
    if task:
        task.cancel()
        try:await task
        except asyncio.CancelledError:pass
    partition=getattr(app.state,'cpu_partition',None)
    if partition:
        from . import cpu_partition
        cpu_partition.restore(partition)
    from . import timeline
    await asyncio.to_thread(timeline.flush)

def catalog_entry(c):
    if c.get('base_text'):
        return dict(id=c['id'], name=c['name'], prompt_name=c['prompt_name'], aliases=c.get('aliases', []),
                    default_language=c.get('default_language'), reference_mode='text', has_image=False,
                    has_voice=False, has_knowledge=False)
    if not c.get('ref'):
        return c
    item = dict(id=c['id'], name=c['name'], prompt_name=c['prompt_name'], aliases=c['aliases'],
                default_language=c['default_language'], reference_mode=c['reference_mode'],
                has_image=True, has_voice=character_pack.has_voice(c), has_knowledge=bool(c['knowledge']))
    if c.get('photo'):
        item.update(photo=True, portrait_hash=c['portrait_hash'], created=c['created'])
    elif c.get('temporary'):
        item.update(temporary=True, portrait_hash=c['portrait_hash'])
    else:
        item['expression_tier'] = c.get('expression_tier', 'natural')
    return item


def characters():
    if accounts.guest():
        return list(account_gate.PUBLIC.values())
    return [catalog_entry(c) for c in director.active_catalog().values() if libraries.visible(c)]

def character(cid):
    return director.active_catalog().get(cid)

async def command(args):
    proc = await asyncio.create_subprocess_exec(*map(str,args), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await proc.communicate()
    if proc.returncode:
        raise RuntimeError(err.decode(errors='replace')[-2000:])
    return out

def stamp():
    return time.time()

def published_history(events):
    """Only published answers count. A role switch is committed after its user event."""
    # Only Director retakes carry this marker. Keep their deltas private until
    # the last window publishes, just as the timeline and recording archive do.
    hidden = set()
    for e in events:
        target = e.get('replaces_revision')
        if target is None:
            continue
        if e['event']=='user':
            hidden.add(e['revision'])
        elif e['event']=='segment' and e.get('final_segment'):
            hidden.discard(e['revision'])
            hidden.add(target)
    history = []
    question = None
    for event in events:
        kind = event['event']
        if kind == 'state_reset' and event.get('kind') in ('all','fresh'):
            history.clear()
            question = None
        elif kind == 'user' and not event.get('local_control'):
            question = event
        elif kind == 'role_changed' or (kind == 'system_command' and event.get('ok')
                                         and event.get('op') in ('add_actor', 'remove_actor', 'replace_actor')):
            history.clear()
            if event.get('direct') or kind == 'system_command':question=None
        elif kind == 'reply_delta' and question and event['revision'] == question['revision'] and event['revision'] not in hidden:
            if not history or history[-1]['revision'] != event['revision']:
                history.append(dict(revision=event['revision'], user=question['text'], reply=''))
            history[-1]['reply'] += event['text']
    return history[-6:]


def apply_anchor(session, cfg):
    session.anchor_auto = cfg.get('anchor_auto', False)
    session.anchor = engine.default_anchor(*engine.resolution) if session.anchor_auto else cfg['anchor']


class Session:
    def __init__(self, cid, prompt, restored_id=None, restored_events=None):
        self.account = accounts.current.get()
        self.auth_hash = self.account and self.account['auth_hash']
        self.id = restored_id or uuid.uuid4().hex[:12]
        self.directory = RUN / self.id
        self.directory.mkdir(exist_ok=True)
        self.library = libraries.mode
        self.cid, self.prompt = cid, prompt
        self.role_name=None
        self.revision = 0
        self.events = []
        self.signal = asyncio.Event()
        self.texts = deque()
        self.pending = {}
        self.pipeline_outstanding=set()
        self.pipeline_signal=asyncio.Event()
        self.pipeline_error=None
        self.api_waiting=False
        self.command_hold=False
        self.control_pending = None
        self.deciding=False
        self.background_tasks=set()
        self.warm_task=None
        self.directed_parts=None
        self.shot_record=None
        self.performance_mode = self.home_mode = 'dialogue'
        self.take_seconds = None
        self.preferred_take = None
        self.mode_version = 0
        self.game_input = self.game_plan = self.game_end = None
        self.game_tail = None
        self.game_turns = None
        self.prepared = deque()
        self.preparing = False
        self.active_render = False
        self.entering_world = None
        self.root_pending = self.mode_cut_pending = False
        self.render_attachment = None
        self.turn_refresh = False
        self.lineage_start = time.monotonic()
        self.producer = None
        self.last_seen = time.monotonic()
        self.sockets = set()
        self.verbatim = False
        self.seed = None
        self.display_redraw = None
        self.refreshing_idle = False
        self.retired_idle = self.refresh_retry = None
        self.last_refresh_seed = self.last_segment_seed = None
        preferences = engine.public_config(engine.load())
        self.dialog_refresh = preferences['dialog_refresh']
        self.debug = preferences['debug']
        apply_anchor(self, preferences)
        self.reanchor = refresh.TWO if engine.REF2VA else refresh.PLAIN
        self.talk_photo_anchor = os.getenv('H3_TALK_PHOTO_ANCHOR', '0') == '1'
        self.dialogue_balance = False
        self.anchor_refs = {}
        self.refresh_roots = {}
        self.redraw_pending = None
        self.redraw_count = 0
        self.language, self.ui_language, self.preference = 'en', 'en', 'en'
        self.language_revision = 0
        self.history = []
        self.history_version = None
        self.idle_anchor = None
        self.displayed = self.reply_parent = self.pinned_scene = None
        self.playout = Playout()
        self.tail = None
        self.tail_cid = None
        self.task = None
        self.reply_task = None
        self.done = True
        self.closed = False
        self.rendition_watchers = 0
        self.rendition_disconnected = False
        self.attachment = None
        # SSE and idle requests can restore a call before any explicit /resume.
        # Scope playback grants to this instance without granting control rights.
        self.restored_playback = uuid.uuid4().hex if restored_events else None
        self.rendition_results = deque(maxlen=8)
        self.single_enabled = True
        self.single_nr = None
        self.single_relay = None
        self.pick_order = self.switch_revision = 0
        self.recording = None
        self.visual_floor = self.visual_version = 0
        self.sequence = 0
        self.last_user = ''
        self.visual_once = ''
        self.remaining_frames = 360
        self.reply_audio_text = ''
        self.finalized_revision=-1
        self.visual_persistent = ''
        self.request_at = 0
        self.trace = Trace(session=self.id,revision=self.revision)
        self.diagnostic_tasks=set()
        if restored_events:
            restored=director.load(self)
            self.cid=restored['preset']
            self.role_name=(restored.get('guest') or {}).get('prompt_name')
            self.events=restored_events
            self.redraw_count=sum(e['event']=='reanchor' for e in self.events)
            self.revision=max(e.get('revision',0) for e in self.events)
            self.sequence=max((e.get('sequence') or 0 for e in self.events),default=0)
            history_start = 0
            for index, e in enumerate(self.events):
                if e['event'] in ('user', 'segment', 'system_command', 'settings'):
                    self.command_hold = e['event'] == 'system_command'
                if e['event']=='system_command' and e.get('ok') and e.get('op') in (
                        'add_actor','remove_actor','replace_actor','switch_lead'):
                    if e['op']=='switch_lead' and e.get('character')==self.cid:
                        self.role_name = e['role_name']
                    history_start = index + 1
                    self.history_version = None
                    self.prompt = e.get('prompt', self.prompt)
                if e['event']=='settings':
                    self.prompt = e.get('after', {}).get('prompt', self.prompt)
                if e['event']=='state_reset' and e.get('kind') in ('all','fresh'):
                    history_start = index + 1
                    self.history_version = None
                if e['event']=='performance_mode' and e.get('mode') in performance.MODES:
                    self.performance_mode=e['mode']
                    if e.get('home') in performance.MODES:
                        self.home_mode=e['home']
                if e['event'] in ('session', 'visual_reset', 'clip_reset', 'role_changed'):
                    self.lineage_start = time.monotonic() - max(0, time.time() - e.get('at', time.time()))
                if e['event'] in ('visual_reset','clip_reset'):
                    if e['event']=='clip_reset':self.history_version=e['shot_version']
                    self.visual_floor=e['after_sequence']
                    self.visual_version=e.get('retired_version',e['shot_version'])
                if (e['event']=='reanchor_settings' and isinstance(e.get('reanchor'), str)
                        and e['reanchor'] in refresh.MODES):
                    self.reanchor=e['reanchor']
                if e['event']=='talk_photo_anchor_settings' and isinstance(e.get('enabled'), bool):
                    self.talk_photo_anchor=e['enabled']
                if e['event']=='dialogue_balance_settings' and isinstance(e.get('enabled'), bool):
                    self.dialogue_balance=e['enabled']
                if e['event']=='language' and e.get('code') in language.TAGS:
                    self.language=e['code']
                    self.ui_language=e.get('ui_language',language.LOCALES[self.language])
                    self.preference=self.language if e.get('pinned') else None
                    self.language_revision=e.get('revision',0)
                if e['event']=='idle_refreshed':
                    self.history_version=e['version']
                if e['event']=='segment':
                    self.history_version=e.get('shot_version')
            if restored.get('portrait_changed'):
                self.visual_floor = self.sequence
                self.visual_version = restored['version']
                history_start = len(self.events)
                self.history_version = None
            elif not self.visual_version or restored['version'] > self.visual_version:
                refresh.restore(self)
                if self.visual_version:
                    tail = director.tail(restored)
                    parent = str(handoff.context_path(tail, 'latent')) if tail else None
                    if parent not in self.refresh_roots:
                        self.refresh_roots.clear()
                        self.anchor_refs.clear()
            for turn in published_history(self.events[history_start:]):
                self.last_user=turn['user']
                self.history.extend([dict(role='user',content=turn['user']),
                                     dict(role='assistant',content=turn['reply'])])
            self.emit('session_resumed',id=self.id,interrupted_work_not_requeued=True)
        else:self.emit('session', id=self.id, character=cid, prompt=prompt, cast_version=2, library=self.library)

    def language_state(self):
        return dict(language=self.language, ui_language=self.ui_language,
                    language_revision=self.language_revision)

    def apply_language(self, decision):
        if decision['switch_language']:
            self.language=decision['target']
        self.preference=self.language if decision['pinned'] else None
        self.ui_language=decision['ui_language']
        self.language_revision=self.revision
        self.emit('language', code=self.language, **decision)

    def track(self, coro):
        task=asyncio.create_task(coro)
        self.background_tasks.add(task)
        task.add_done_callback(self.background_tasks.discard)
        return task

    def emit(self, event_type, **data):
        if self.closed and event_type!='session_closed':return
        event = {'event':event_type, 'at':stamp(), 'revision':self.revision, **data}
        if event_type == 'segment':
            from .playback_clock import ledger
            ledger(self).publish('segment:'+str(event['sequence']),event)
            if event['sequence'] in self.pending:
                self.pending[event['sequence']].update({k:event[k] for k in
                    ('playback_epoch','playback_key','playback_buffer_s')})
        self.events.append(event)
        from . import timeline
        timeline.append(self.directory/'events.jsonl',event)
        self.signal.set()
        if event_type == 'segment' and single_stream.enabled():
            renditions.offer(self, event)
        if event_type == 'error' and (draft := getattr(self, 'take_review', None)):
            if draft.get('replace') is not None and draft['revision'] == event['revision']:
                self.emit('retake_failed', trigger='retake')

    def interrupt_work(self):
        game_turn.stop(self, 'interrupt')
        renditions.cancel_pending(self)
        # The permanent native worker uses the revision to retire its own job.
        # Keep the owner of any ongoing engine launch alive until it unlocks.
        for task in (self.reply_task, self.producer, *self.background_tasks, *self.diagnostic_tasks):
            if task and task is not self.warm_task and task is not asyncio.current_task() and not task.done():
                task.cancel()
        self.api_waiting = self.root_pending = self.mode_cut_pending = False
        self.done = True
        self.displayed = self.pinned_scene = self.idle_anchor = self.anchor_version = None
        self.idle_hold_until = 0
        self.switch_revision = self.revision
        self.emit('cancelled', reason='switch')

    def new_revision(self, cid, prompt, *, keep_playout=False, game=False, game_tail=None):
        game_turn.stop(self, 'revision')
        renditions.cancel_pending(self)
        self.deciding = self.command_hold = False
        self.control_pending = None
        if self.game_input and not game:
            self.game_input.invalidate('revision')
        self.game_plan = self.game_end = None
        self.game_tail = game_tail if game else None
        self.refresh_retry = None
        self.turn_refresh = visuals.dialogue_refresh(self)
        if self.recording:
            self.recording.end_work(self.revision)
        if not keep_playout or cid != self.cid:
            self.playout = Playout()
        before = {'character':self.cid,'prompt':self.prompt}
        self.revision += 1
        self.reply_parent=None
        self.trace = Trace(session=self.id,revision=self.revision)
        self.remaining_frames=360
        self.reply_audio_text=''
        self.cid, self.prompt = cid, prompt
        self.pending.clear()
        self.pipeline_outstanding.clear();self.pipeline_signal.set()
        self.pipeline_error=None;self.directed_parts=None;self.shot_record=None
        self.texts.clear()
        self.prepared.clear()
        if before['character'] != cid:
            self.history=[]
            self.idle_anchor=None
            self.tail = None
            self.tail_cid = None
        self.emit('settings', before=before, after={'character':cid,'prompt':prompt},
                  **({'game_tail': self.game_tail} if self.game_tail else {}))

class NewSession(BaseModel):
    library: Literal['public', 'private'] | None = None
    character: str | None = None
    prompt: str = Field(default='',max_length=2000)
    nr_enabled: bool | None = None

class Settings(NewSession):
    character_name: str | None = Field(default=None, min_length=1, max_length=120)
    base_revision: int | None = None
    character: str | None = None
    portrait_hash: str | None = Field(default=None, pattern='^[a-f0-9]{64}$')
    order: int | None = Field(default=None, ge=1)

class TakePreference(BaseModel):
    take_seconds: Literal[5, 10, 15, 20, 25, 30] | None


class CastChange(BaseModel):
    op: Literal['add_actor', 'replace_actor', 'remove_actor']
    slot: Literal['M1', 'M2', 'F1', 'F2']
    name: str = Field(default='', max_length=80)
    version: int = Field(ge=0)


class Message(BaseModel):
    _voice_truncated: bool = False
    game_receipt: bool = False
    replace_revision: int | None = Field(default=None,ge=0)
    take_seconds: Literal[5, 10, 15, 20, 25, 30] | None = None
    base_revision: int | None = None
    attachment: str | None = None
    idle_anchor: str | None = None
    screen: str | None = None
    idle_fallback: str | None = None
    text: str = Field(min_length=1,max_length=5000)
    verbatim: bool = False
    seed: int | None = Field(default=None,ge=0,le=2147483647)

async def warm_engine(s):
    try:await lifecycle.ensure(s)
    except Exception:lifecycle.logger.exception('Tela startup failed for %s',s.id)


def get_session(sid,activity=False,*,reopen=False):
    if sid not in sessions:
        if not re.fullmatch(r'[a-f0-9]{12}',sid):raise HTTPException(404,'会话不存在')
        if not reopen and (RUN/sid/'closed').exists():raise HTTPException(410,'通话已结束')
        path=RUN/sid/'events.jsonl'
        if not path.exists():
            if path.parent.exists():raise HTTPException(404,'会话记录缺失')
            raise HTTPException(404,'会话不存在')
        if sum(not s.closed for s in sessions.values())>=64:raise HTTPException(429,'会话数量暂时较多')
        saved=[]
        for line in path.read_text('utf-8').splitlines():
            try:saved.append(json.loads(line))
            except json.JSONDecodeError:continue
        first=next((e for e in saved if e['event']=='session'),None)
        # Do not replay old mixed-cast events, even if their initial preset matches.
        if not first:raise HTTPException(404,'会话记录缺失')
        if first.get('cast_version')!=2:raise HTTPException(404,'会话无法恢复')
        if first.get('library', 'public') != libraries.mode:
            raise HTTPException(409, 'Session belongs to a different library')
        libraries.check()
        latest=next((e['after'] for e in reversed(saved) if e['event']=='settings'),{})
        try:
            initial = first.get('character', director.PRESET)
            s=Session(initial if initial in director.active_catalog() else director.PRESET,latest.get('prompt',first.get('prompt','')),sid,saved)
        except ValueError as exc:
            raise HTTPException(404, 'Saved role or shot is no longer available') from exc
        if reopen:(s.directory/'closed').unlink(missing_ok=True)
        sessions[sid]=s;s.task=asyncio.create_task(worker(s))
    if sessions[sid].closed:raise HTTPException(410,'通话已结束')
    if activity:
        libraries.check(sessions[sid].library)
        sessions[sid].last_seen=time.monotonic()
    return sessions[sid]

def split_text(text, limit=18):
    result=[];buf=''
    for part in sentences(text):
        if buf and len(buf)+len(part)>limit:result.append(buf);buf=''
        buf+=part
    if buf:result.append(buf)
    return result

async def reply(s, message, verbatim=False):
    revision = s.revision

    async def ready():
        take=getattr(s,'recording',None)
        if take and take.status=='armed':
            await take.boundary.wait()
            if s.closed or revision != s.revision:return
        await lifecycle.ensure(s)
        if s.closed or revision != s.revision:return
        with s.trace.span('gpu_guard_reply'):snapshot=await guard.ensure()
        s.emit('gpu_guard',**snapshot)

    try:
        # A remote director can decide a control while local Tela is still
        # cold. Hold the GPU preflight until a real shot needs the queue.
        # Local LLMs still require the shared GPU lease before planning.
        from . import camera_panel
        if os.getenv('H3_EXTERNAL_LLM') == '1' or camera_panel.match(s, message, verbatim):
            return await _reply(s, message, verbatim, before_render=ready)
        await ready()
        async with guard.lease:
            if s.closed or revision != s.revision:return
            await _reply(s,message,verbatim)
    except asyncio.CancelledError:raise
    except Exception as e:
        if s.revision == revision:
            s.deciding=False
            s.done=True;s.emit('error',stage='gpu_guard',message=str(e))

async def _reply(s, message, verbatim=False, *, before_render=None):
    from .conversation import prepare
    from .staging import PlanError
    revision=s.revision;s.done=False;trace=s.trace;start=time.perf_counter()
    trace.mark('reply_start',verbatim=verbatim)
    final=reservation=None

    async def enqueue(result, gate=None):
        if s.closed or s.revision!=revision:return
        if before_render:
            await before_render()
            if s.closed or s.revision!=revision:return
        s.deciding=False
        s.playout.planning=None
        if idle.enabled(s) and not s.reply_parent and not getattr(s, 'recording', None):
            anchor=await s.playout.reserve(s,result)
            if anchor:await idle.set_anchor(s,anchor,None)
        if s.closed or s.revision!=revision:return
        s.directed_parts=result['parts'];s.shot_record=result['record']
        if gate is not None:
            s.shot_record=dict(s.shot_record, first_segment_final=gate)
        s.texts.append((revision,result['text']))
        if gate is not None:s.pipeline_signal.set()

    def on_first(part,record):
        nonlocal final,reservation
        s.api_waiting=False
        final=asyncio.get_running_loop().create_future()
        head=dict(record=record,parts=[part],text=part['text'],multi_shot=True)
        reservation=asyncio.create_task(enqueue(head,final))

    async def discard_first():
        nonlocal final,reservation
        if final is not None and not final.done():
            final.set_result(None)
            if (s.shot_record or {}).get('first_segment_final') is final:
                s.directed_parts=s.shot_record=None
                if s.texts and s.texts[-1][0]==revision:
                    s.texts.pop()
            now=time.perf_counter()
            trace.add('first_segment_discarded',now,now,interrupted=s.closed or revision!=s.revision)
            reservation.cancel()
            await asyncio.gather(reservation,return_exceptions=True)
            final=reservation=None

    try:
        options={'on_first':on_first,'on_reject':discard_first} if os.getenv('H3_FIRST_SEGMENT')=='1' else {}
        planned=getattr(s,'game_plan',None)
        s.game_plan=None
        if planned and planned.matches(s):
            result=planned.result
            visual_warning = getattr(planned, 'visual_warning', False)
            trace.mark('game_plan_reused',planning_s=result['timing']['parse_s'])
        else:
            result=await prepare(s,message,LLM,trace,verbatim,**options)
            visual_warning = any(m['name'] == 'non_english_visual_warning' for m in trace.marks)
        if reservation:
            await reservation
            if not s.closed and revision==s.revision and director.load(s)['version']!=result['record']['version']:
                raise ValueError('Stale first segment after playout reservation')
        if s.closed or s.revision!=revision:
            s.emit('direction_discarded',reason='superseded_revision',discarded_revision=revision);return
        if result.get('switch'):
            s.emit('switch_classified', **result['switch'])
        if visual_warning:
            s.emit('non_english_visual_warning')
        if 'system_command' in result:
            await system_commands.execute(s, result, message)
            return
        changing=result['record']['preset']!=s.cid
        if result.get('world_exit'):
            s.turn_refresh = False
        elif changing:
            # Commit both decisions only when the first new frame is publishable.
            idle.interrupt('role_change')
            s.playout=Playout()
            result['record']['pending_language']=result['language']
        else:
            s.apply_language(result['language'])
        s.playout.planning=None
        shot=result['parts'][0]['shot']
        intent=director.intent(shot, changing)
        # Only the complete plan supplies public direction and segment counts.
        s.emit('direction',intent=intent,target_role=result['record']['preset'],**result['timing'])
        if final is not None:
            final.set_result(result['parts'])
        else:
            await enqueue(result)
    except asyncio.CancelledError:raise
    except Exception as e:
        if revision != s.revision:return
        s.emit('direction_or_reply_failed', reason=repr(e), instructions_not_rendered=True,
               automatic_retry=False)
        if isinstance(e, PlanError) and s.performance_mode == 'director':
            if str(e).startswith('Director plan rejected: world.scene length '):
                code = 'director_scene_length'
                zh = '场景描述过长，请精简布景或环境细节后重试。'
                en = f'{e}. Shorten the scene description and retry.'
            elif str(e).startswith('Director plan rejected:'):
                code = 'director_plan_rejected'
                zh = '镜头计划未通过校验，请简化动作或拆分镜头后重试。'
                en = 'Shot plan failed validation. Simplify the action or split the shot and retry.'
            else:
                code = 'director_duration'
                zh, en = '台词或动作超出镜头时长，请延长时长或拆分为多段（每段最多 30 秒）。', str(e)
            s.emit('error', stage='reply', code=code, message=zh if s.ui_language == 'zh' else en)
        else:
            s.emit('error',stage='reply',message=str(e) if isinstance(e, PlanError) else '本轮回复或导演指令未能生成，请再说一次。')
    finally:
        await discard_first()
        trace.add('llm_total',start,time.perf_counter(),verbatim=verbatim)
        if revision==s.revision:
            s.deciding=False
            s.done=True
            if s.texts:s.pipeline_signal.set()
            s.emit('generation_done')

@app.get('/api/director')
async def current_shot(sid:str|None=None):
    session = get_session(sid) if sid else None
    if session:
        libraries.check(session.library)
    state=director.load(session)
    from . import worldcam
    scope=worldcam.scope(state['preset'],state['fields'])
    preview=director.tail(state)
    # Photo idle tails are conditioning data, not public preview URLs.
    if preview and preview.parent == idle.cache_dir(state['preset']) and (
            state['preset']==temp_character.ID or photo_characters.ID.fullmatch(state['preset'])):
        preview=None
    if scope and not worldcam.trusted(preview,scope,engine.size()):
        preview=None
    portrait = portrait_url(state['preset'])
    return dict(preset=state['preset'],role_name=cast.lead(state).get('prompt_name'),version=state['version'],fields=state['fields'],
                cast=cast.public(state),
                shot_version=state['version'] if state['tail'] or scope or portrait else None,
                dialogue_idle=idle.dialogue_idle(state),
                continuous_idle=handoff.mode()=='latent', scene_shot=director.staged(state['fields'],state['preset']),
                preview='/media/'+state['tail'] if preview else portrait)


def portrait_url(cid):
    actor = character(cid)
    if actor and actor.get('ref') and libraries.visible(actor):
        return f"/api/characters/{cid}/portrait?preview=1&v={actor['portrait_hash']}"
    return None


def standby_portrait(actor):
    """Keep a large reference PNG off the connection carrying the opening clip."""
    ref = actor['ref']
    image = ref.preview if actor.get('temporary') else ref.portrait
    if len(image) <= 128 * 1024:
        return image, 'image/png'
    from io import BytesIO
    from PIL import Image
    with Image.open(BytesIO(image)) as picture:
        picture.thumbnail((512, 512))
        out = BytesIO()
        picture.convert('RGB').save(out, 'JPEG', quality=85)
        return out.getvalue(), 'image/jpeg'


@app.get('/api/characters/{cid}/portrait')
async def portrait(cid: str, v: str | None = None, preview: bool = False, thumb: bool = False):
    actor = character(cid)
    if not actor or not actor.get('ref') or not libraries.visible(actor):
        raise HTTPException(404)
    private = actor.get('photo') or actor.get('temporary')
    if private and (libraries.mode != 'private' or libraries.target or v != actor['portrait_hash']):
        raise HTTPException(404)
    try:
        if thumb and actor.get('photo'):
            image, mime = await asyncio.to_thread(actor['ref'].thumbnail), 'image/jpeg'
        elif preview:
            image, mime = await asyncio.to_thread(standby_portrait, actor)
        else:
            image, mime = await asyncio.to_thread(lambda: actor['ref'].portrait), 'image/png'
    except (ValueError, OSError):
        raise HTTPException(404) from None
    if character(cid) is not actor or libraries.target:
        raise HTTPException(404)
    cache = 'private, no-store' if private else 'private, max-age=3600'
    return Response(image, media_type=mime, headers={'Cache-Control': cache})


class LibraryChoice(BaseModel):
    mode: Literal['public', 'private']


@app.get('/api/library')
async def library_status():
    return libraries.status()


@app.post('/api/library')
async def select_library(body: LibraryChoice):
    if accounts.guest():
        if body.mode != 'public':
            raise HTTPException(403, 'Public library only')
        return account_gate.library_view()
    return libraries.request(body.mode, sessions, gpu_lock)


@app.get('/api/characters')
def list_characters(response: Response = None):
    if response is not None:
        response.headers['Cache-Control'] = 'private, no-store'
    return characters()


class ExpressionChoice(BaseModel):
    expression_tier: dialogue.ExpressionTier


@app.post('/api/characters/{cid}/expression')
async def set_expression_tier(cid: str, body: ExpressionChoice):
    await libraries.set_expression_tier(RUN, cid, body.expression_tier)
    return body


def temp_status(s, actor, version):
    return dict(character=s.cid, role_name=actor['prompt_name'], revision=s.revision,
                shot_version=version, preview=portrait_url(s.cid),
                portrait_hash=actor['portrait_hash'], entry=catalog_entry(actor))


async def resolve_picker(s, name, record):
    """Resolve a picker selection once. Missing descriptions fall back to the literal name."""
    from . import conversation, role_cards
    from contextlib import nullcontext
    active = record.get('guest')
    if (active and active.get('name') == name and active.get('metadata_gaps')
            and active.get('identity_version') == role_cards.IDENTITY_VERSION):
        # Re-clicking the currently selected fallback is idempotent. A switch
        # away and back or an explicit assignment can still supply its gaps.
        return active
    message = 'Switch to ' + name
    revision, attachment = s.revision, s.attachment
    request = conversation.director_request(s, message, record)
    lease = nullcontext() if os.getenv('H3_EXTERNAL_LLM') == '1' else guard.lease
    try:
        async with lease:
            raw, _ = await request.generate(LLM, s.trace)
    except (httpx.HTTPError, TimeoutError, RuntimeError) as exc:
        if not role_cards.find(record, name):
            raise HTTPException(503, 'Planner unavailable') from exc
        raw = '{}'
    if (s.closed or s.revision != revision or s.attachment != attachment
            or s.performance_mode != 'director' or director.load(s)['version'] != record['version']):
        raise HTTPException(409, 'Superseded selection')
    try:
        data, _ = conversation.parse_plan(raw, unique=True)
    except ValueError:
        # The picker itself supplies an unambiguous name, even without a usable plan.
        data = {}
    decision = switch_plan.classify(data, message, revision)
    role = data.get('role') if isinstance(data, dict) else None
    role = role if isinstance(role, dict) else {}
    # A contradictory selection is distinct from absent descriptive fields.
    if (decision['kind'] not in ('none', 'other') and (decision['kind'] != 'person' or decision['target_name'] != name)
            or role_cards.text(role.get('name')) not in ('', name)):
        raise HTTPException(409, 'Conflicting selection')
    if role.get('target') not in ('guest', None):
        role = {}
    return role_cards.resolve(record, name, role)


def switching_to(s, actor, prompt):
    """Match the picker while its opening is queued or owned by the worker."""
    return (s.cid == actor['id'] and prompt in (None, s.prompt) and s.revision > 0
            and s.switch_revision == s.revision and bool(s.texts or s.active_render))


def use_temp(s, actor, *, replace=False, fresh=False, direct=False, prompt=None, command=None):
    """A local recast with a clean opening, independent of dialogue planning."""
    previous = s.cid
    record = director.load(s)
    stale = bool(fresh and record['fields'] != director.initial_fields(actor))
    reuse = (fresh and not command and switching_to(s, actor, prompt) and not record.get('tail')
             and (not actor.get('text_name') or actor == record.get('guest')))
    changed = bool(((direct or stale) and not reuse) or replace or previous != actor['id'] or not record['version']
                   or record.get('portrait_changed'))
    if changed:
        from . import game_player
        had_world = bool(record['fields'].get('world'))
        in_vehicle = s.performance_mode == 'game' and game_player.occupied(record['fields'])
        # A command replaces the performer in the active scene, including game and dialogue.
        guest = actor if (command or s.performance_mode == 'director') and actor.get('text_name') else None
        if guest and previous == actor['id'] and guest != record.get('guest'):
            fields = dict(record['fields'], identity=director.cast_identity(actor))
        else:
            fields = director.recast_fields(record['fields'], actor) if guest or command or in_vehicle else director.initial_fields(actor)
        record = recordings.reset_visuals(s, dict(record, preset=actor['id'], guest=guest),
                                          fields=fields, prompt=prompt, reason='lead_recast')
        s.interrupt_work()
        s.history.clear()
        s.history_version = None
        s.last_user = ''
        s.api_waiting = False
        s.role_name = actor['prompt_name']
        if command:
            s.emit('user', text=command, verbatim=False)
            s.emit('switch_classified', kind='person', is_person_name=True, target_name=actor['name'])
        elif had_world and not guest and not in_vehicle:
            performance.set_performance_mode(s, s.home_mode, home=s.home_mode)
        s.emit('role_changed', previous=previous, character=s.cid, direct=True,
               **(dict(name=s.role_name, role_name=s.role_name) if command else {}))
    photo = actor.get('temporary') or actor.get('photo')
    result = (temp_status(s, actor, record['version']) if photo else
              dict(character=s.cid, role_name=s.role_name, revision=s.revision,
                   shot_version=record['version'], preview=portrait_url(s.cid)))
    result['queued'] = changed
    result['cast'] = cast.public(record)
    if direct:result.update(prompt=s.prompt, performance_mode=s.performance_mode)
    if command:
        # Acknowledge immediately through the same SSE path as actor edits.
        # A silent opening must never become an extra recorded clip.
        result['queued'] = not bool(s.recording)
        s.emit('system_command', op='switch_lead', ok=True, character=s.cid, name=s.role_name,
               role_name=s.role_name, cast=result['cast'], shot_version=record['version'], model_calls=0)
        if s.recording:
            s.command_hold = True
            s.emit('generation_done')
    if result['queued']:
        if photo:s.emit('temp_selected', **result)
        line = ''
        if command and lead_switch.self_assignment(command):
            from .speaker import introduction
            line = introduction(actor['name'], language.LOCALES[s.language])
        control = dict(trigger='system_command', op='switch_lead', action='switch_lead') if command else None
        recordings.queue_root(s, dict(record, switch_opening=True), acknowledgement=line, control=control)
        # The switch owns this attachment's opening, even if the initial
        # render-next request arrives after its segment has already published.
        s.render_attachment = s.attachment
    return result


@app.post('/api/characters/temp')
async def upload_temp(request: Request):
    libraries.check()
    data, mime = await temp_character.upload(request)
    async with photo_lock:
        actor = await asyncio.to_thread(temp_character.normalize, data, mime)

        def check_slot():
            libraries.check()
            if not libraries.temp_slot_available():
                raise HTTPException(409, 'character_id_in_use')

        check_slot()
        try:
            await temp_character.save(RUN, actor, before_replace=check_slot)
        except (OSError, ValueError):
            raise HTTPException(503, 'photo_save_failed') from None
        # No yield between the final check, rename, catalog and session resets.
        previous = libraries.private.get(temp_character.ID)
        libraries.install_temp(actor)
        item = catalog_entry(actor)
        for s in list(sessions.values()):
            if s.closed or s.library != 'private':
                continue
            s.emit('catalog_changed', character=item)
            if s.cid == temp_character.ID and libraries.mode == 'private':
                try:
                    use_temp(s, actor, replace=True, fresh=True)
                except (OSError, ValueError, KeyError) as exc:
                    s.emit('error', stage='temp_character', message=str(exc))
        if previous:
            await asyncio.to_thread(idle.retire_temp, previous['portrait_hash'])
        return item


@app.post('/api/characters/photos')
async def create_photo(request: Request):
    libraries.check('private')
    if not engine.REF2VA:
        raise HTTPException(409, 'private_required')
    fields = await photo_characters.upload(request)
    async with photo_lock:
        with libraries.admission('private'):
            photo_characters.check_name(fields['name'], libraries.private)
            try:
                actor = await photo_characters.save(RUN, fields, lambda: libraries.check('private'))
            except (OSError, ValueError):
                raise HTTPException(503, 'photo_save_failed') from None
            libraries.install_photo(actor)
            item = catalog_entry(actor)
            for s in list(sessions.values()):
                if not s.closed and s.library == 'private':
                    s.emit('catalog_changed', character=item)
            return item


class TempSelection(BaseModel):
    character: str = temp_character.ID
    portrait_hash: str = Field(pattern='^[a-f0-9]{64}$')
    order: int | None = Field(default=None, ge=1)


def pick(s, actor, order, attachment, prompt=None):
    if (attachment is not None or order is not None) and (not attachment or attachment != s.attachment):
        raise HTTPException(409, 'Attachment changed')
    if order is not None:
        if order <= s.pick_order:
            raise HTTPException(409, 'Superseded selection')
        s.pick_order = order
    return use_temp(s, actor, fresh=True,
                    direct=not (actor.get('temporary') or actor.get('photo')), prompt=prompt)


@app.post('/api/sessions/{sid}/select-temp')
async def select_temp(sid: str, body: TempSelection, attachment: str):
    s = get_session(sid, activity=True)
    if not attachment or attachment != s.attachment:
        raise HTTPException(409, 'Attachment changed')
    with libraries.admission('private'):
        actor = character(body.character)
        if not engine.REF2VA or not actor or not (actor.get('temporary') or actor.get('photo')):
            raise HTTPException(404, 'Temporary character unavailable')
        if actor.get('photo') and (s.library != 'private' or s.performance_mode != 'dialogue'):
            raise HTTPException(409, 'dialogue_required')
        if body.portrait_hash != actor['portrait_hash']:
            raise HTTPException(409, 'Portrait changed')
        if body.order is None:return use_temp(s, actor, fresh=True)
        return pick(s, actor, body.order, attachment, '')


@app.get('/api/version')
async def app_version(response: Response):
    response.headers['Cache-Control'] = 'no-store'
    return {'version': VERSION}


@app.get('/health')
@app.get('/api/health')
async def health():
    async with httpx.AsyncClient(timeout=3,trust_env=False) as c:
        result={'resolution':engine.size(),'frames':FRAMES,'duration':DURATION,'audio':'generate','tts_enabled':False,'continuity':os.getenv('H3_WINDOW_MODE','chain124'),'cross_chunk_continuity':'raw_tail_anchor','microphone_enabled':os.getenv('H3_MIC_ENABLED','0')=='1','asr_error':getattr(app.state,'asr_error',None),'gpu_guard':dict(guard.state)}
        mode=handoff.mode()
        if mode=='latent':
            if postprocess.enabled():result['postprocess']=postprocess.VERSION.decode()
            native, published, fps = handoff.IDLE_WINDOW
            result['silent_idle'] = dict(render_frames=native, publish_frames=published, fps=fps,
                                         duration=published/fps)
            native, published, fps = handoff.CONTINUOUS_WINDOW
            result['continuous_idle'] = dict(render_frames=native, publish_frames=published, fps=fps,
                                             duration=published/fps)
            native, published, fps = handoff.FIRST_WINDOW
            result['after_speech_idle'] = dict(render_frames=native, publish_frames=published, fps=fps,
                                               duration=published/fps)
            result['latent_handoff'] = dict(prefix_steps=handoff.PREFIX_STEPS, skip_frames=handoff.OVERLAP,
                render_frames=handoff.WINDOWS[124][0], publish_frames=handoff.WINDOWS[124][1],
                head_render_frames=handoff.WINDOWS[FRAMES][0], head_publish_frames=handoff.WINDOWS[FRAMES][1])
        result['long_dialogue'] = dict(auto_split=True, window_frames=latent.WINDOW,
                                       single_plan=True,fragmented_mp4=True)
        result['reanchor'] = dict(enabled=refresh.enabled(), mode=os.getenv('H3_PREFIX_REFRESH','off'),
                                   split=os.getenv('H3_SPLIT_HISTORY')=='1', binary=engine.TELA.name,
                                  policy='all-scenes', world_camera=refresh.WORLD_CAMERA,
                                  default_history=refresh.TWO if engine.REF2VA else refresh.PLAIN)
        result.update(library=libraries.status(),session_timeout_s=lifecycle.TIMEOUT,
                      engine_keep_s=lifecycle.keep_seconds(),
                      active_sessions=sum(not s.closed for s in sessions.values()))
        result.update(release='latent-20261214-live',handoff=mode,selftest=director.SELFTEST,
                      cross_chunk_continuity='raw_tail_anchor' if mode=='off' else mode)
        from . import providers
        provider_url,provider_model=providers.configuration(LLM)
        result['conversation']={'provider_url':provider_url,'model':provider_model,'mode':'structured_direction_with_identity_check',
            'language_mode':'director','language_targets':list(language.PROFILES),
            'ui_languages':sorted(set(language.LOCALES.values())),
            'first_timeout_s':35,'max_json_repairs':1,'failure_policy':'error_without_false_ack','render_retries':0}
        hdr={}
        if os.getenv('H3_LLM_KEY'):hdr['Authorization']='Bearer '+os.environ['H3_LLM_KEY']
        result['gpu_owner'] = studio.priority.owner
        if hasattr(app.state, 'pose_busy'):
            result['pose_admission'] = app.state.pose_busy()
        for name,url in [('tela',TELA+'/health'),('llm',LLM+'/models')]:
            try:
                client=providers.client(provider_url) if name=='llm' else c
                timeout = 3
                if (name == 'tela' and lifecycle.LOCAL and (not result['active_sessions'] or result['gpu_owner'])
                        and not lifecycle.ready and not lifecycle.child and not lifecycle.launch_pid
                        and os.getenv('H3_FAST_IDLE_HEALTH', '1') == '1'):
                    # A stopped loopback listener can cost two seconds on Windows.
                    # Bound only the connect phase. A listening engine still gets
                    # the full reply budget, including profile verification.
                    timeout = httpx.Timeout(3, connect=.1)
                r=await client.get(url,headers=hdr if name=='llm' else None,timeout=timeout)
                r.raise_for_status();result[name]={'ok':True,'model':provider_model if name=='llm' else 'H3','base':LLM if name=='llm' else TELA}
                if name=='tela':
                    status=r.json()
                    engine.check_profile(status)
                    result[name].update(ok=bool(status.get('ready')) and not status.get('residency',{}).get('degraded_reason'),
                                        version=status.get('version'))
            except Exception as e:
                if name=='tela' and lifecycle.LOCAL and (not result['active_sessions'] or result['gpu_owner']) and not lifecycle.ready:
                    result[name]={'ok':False,'sleeping':True,'base':TELA}
                else:result[name]={'error':str(e)}
        if accounts.guest():
            result['library'] = account_gate.library_view()
            for key in ('conversation', 'gpu_guard', 'gpu_owner', 'asr_error', 'pose_admission'):
                result.pop(key, None)
            for key in ('tela', 'llm'):
                if isinstance(result.get(key), dict):
                    result[key] = {k: result[key].get(k) for k in ('ok', 'sleeping')}
        return result

@app.post('/api/sessions', dependencies=[Depends(account_gate.admission)])
async def create_session(body:NewSession, request:Request=None):
    await account_gate.check_preferences(request, NewSession)
    await account_gate.join()
    preset = director.PRESET
    if accounts.guest():
        preset = body.character or next(iter(account_gate.PUBLIC))
        if preset not in account_gate.PUBLIC:
            raise HTTPException(403, 'Choose a public preset')
    libraries.check(body.library)
    if body.character not in (None, preset):
        raise HTTPException(400, 'Start with the selected library preset')
    if len([s for s in sessions.values() if not s.closed])>=64:raise HTTPException(429,'会话数量暂时较多，请稍后再试；已有通话不受影响')
    s=Session(preset,body.prompt)
    # Apply the browser's selection before the opening render. A resume
    # retains the running session, and other delivery profiles are unchanged.
    if body.nr_enabled is not None and getattr(single_stream.current_profile(), 'name', None) == 'nr2x':
        s.single_enabled = body.nr_enabled
    if s.account:
        account_gate.store().bind(s.id, s.account)
    sessions[s.id]=s
    s.task=asyncio.create_task(worker(s))
    s.warm_task=s.track(warm_engine(s))
    return await attach(s)


async def attach(s):
    # One snapshot boundary for both the transcript and SSE. Old close events
    # and already published video must never play on a newly attached page.
    if s.cid == temp_character.ID and s.library == libraries.mode == 'private':
        if director.load(s).get('portrait_changed'):
            use_temp(s, character(s.cid))
    shot=await current_shot(s.id)
    game_turn.stop(s, 'reattach')
    if s.game_input:s.game_input.close('reattach')
    s.displayed=s.pinned_scene=None
    s.rendition_disconnected = False
    s.attachment=uuid.uuid4().hex
    s.restored_playback=None
    renditions.cancel_pending(s)
    s.pick_order = 0
    lifecycle.log('attached',sid=s.id,status=200,cursor=len(s.events))
    # An acknowledged head is no longer pending. Its continuation may still
    # be rendering, so the worker's assigned sequence would be too new.
    published = next((e['sequence'] for e in reversed(s.events)
                      if e['event'] == 'segment' and e.get('revision') == s.revision), 0)
    return dict(id=s.id,library=s.library,performance_mode=s.performance_mode,revision=s.revision,attachment=s.attachment,cursor=len(s.events),engine_loading=lifecycle.loading_status(),
                command_hold=s.command_hold, preferred_take=s.preferred_take,
                published_sequence=published,
                reanchor=s.reanchor,redraw_pending=bool(s.redraw_pending),prompt=s.prompt,talk_photo_anchor=s.talk_photo_anchor,
                dialogue_balance=s.dialogue_balance,
                turns=published_history(s.events)[-2:],**shot,**s.language_state())


@app.post('/api/sessions/{sid}/resume', dependencies=[Depends(account_gate.admission)])
async def resume_session(sid:str, library:str|None=None):
    await account_gate.join()
    libraries.check(library)
    # Only an explicit attach may reopen a closed call. A late poll, beacon
    # or media request must not keep the GPU awake after timeout.
    if sid in sessions and sessions[sid].closed:
        lifecycle.log('resume_pending',sid=sid,status=409)
        raise HTTPException(409,'正在结束上次通话')
    cold=sid not in sessions
    try:s=get_session(sid,activity=True,reopen=True)
    except HTTPException as exc:
        if re.fullmatch(r'[a-f0-9]{12}',sid):
            lifecycle.log('resume_failed',sid=sid,status=exc.status_code)
        raise
    if accounts.current.get() and s.account:
        s.auth_hash = accounts.current.get()['auth_hash']
    if cold or not lifecycle.ready:s.warm_task=s.track(warm_engine(s))
    return await attach(s)

@app.post('/api/sessions/{sid}/render-next')
async def render_next(sid:str, attachment:str|None=None):
    s = get_session(sid, activity=True)
    if attachment and attachment != s.attachment:
        raise HTTPException(409, '通话连接已更换')
    with libraries.admission(s.library):
        if attachment and attachment == s.render_attachment:
            status = 'duplicate'
        else:
            status = recordings.request_root(s)
            if attachment and status != 'unavailable':
                s.render_attachment = attachment
        return dict(status=status, queued=status in ('started', 'queued'), revision=s.revision)


@app.get('/api/sessions/{sid}/game-accel')
async def game_acceleration(sid:str):
    return await game_accel.status(get_session(sid), TELA)


@app.patch('/api/sessions/{sid}/settings')
async def patch_settings(sid:str, body:dict, attachment:str|None=None):
    # Session-only generation preferences must not cancel speech or restart the engine.
    keys = set(body)
    if accounts.guest() and keys - {'game_accel', 'dialogue_balance', 'talk_photo_anchor', 'reanchor'}:
        raise HTTPException(403, 'Public preset settings only')
    if keys == {'game_accel'}:
        s = get_session(sid)
        if not attachment or attachment != s.attachment or s.performance_mode != 'game':
            raise HTTPException(409, 'Active game attachment required')
        libraries.check(s.library)
        try:
            game_accel.save(body['game_accel'])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        except OSError as exc:
            raise HTTPException(500, 'Could not save game preferences') from exc
        s.last_seen = time.monotonic()
        return await game_accel.status(s, TELA)
    if keys == {'dialogue_balance'}:
        s = get_session(sid)
        if not attachment or attachment != s.attachment:
            raise HTTPException(409, 'Attachment changed')
        enabled = body['dialogue_balance']
        if not isinstance(enabled, bool):
            raise HTTPException(422, 'Invalid dialogue balance setting')
        libraries.check(s.library)
        s.last_seen = time.monotonic()
        if enabled != s.dialogue_balance:
            s.dialogue_balance = enabled
            s.emit('dialogue_balance_settings', enabled=enabled)
        return {'dialogue_balance': s.dialogue_balance}
    s = get_session(sid, activity=True)
    if attachment and attachment != s.attachment:
        raise HTTPException(409, '通话连接已更换')
    if keys == {'reanchor'}:
        mode = body.get('reanchor')
        if not isinstance(mode, str) or mode not in refresh.MODES:
            raise HTTPException(422, 'Invalid reanchor setting')
        if mode != s.reanchor:
            s.reanchor = mode
            s.emit('reanchor_settings', reanchor=mode)
            recordings.request_root(s, settings=True)
        return {'reanchor': s.reanchor}
    if keys == {'talk_photo_anchor'}:
        enabled = body.get('talk_photo_anchor')
        if not isinstance(enabled, bool):
            raise HTTPException(422, 'Invalid talk photo anchor setting')
        if enabled != s.talk_photo_anchor:
            s.talk_photo_anchor = enabled
            s.emit('talk_photo_anchor_settings', enabled=enabled)
        return {'talk_photo_anchor': s.talk_photo_anchor}
    raise HTTPException(422, 'Invalid session setting')


@app.post('/api/sessions/{sid}/settings')
async def settings(sid:str,body:Settings,attachment:str|None=None,request:Request=None):
    await account_gate.check_preferences(request, Settings)
    if accounts.guest():
        if body.character_name:
            actor = account_gate.public_actor(body.character_name)
            if not actor or body.character:
                raise HTTPException(403, 'Choose a public preset')
            body.character, body.character_name = actor['id'], None
        if body.character is not None and body.character not in account_gate.PUBLIC:
            raise HTTPException(403, 'Choose a public preset')
    s=get_session(sid,activity=True)
    if attachment is not None and attachment != s.attachment:
        raise HTTPException(409, 'Attachment changed')
    if body.base_revision is not None and body.base_revision < s.switch_revision:
        raise HTTPException(409, 'Superseded settings')
    if body.character_name is not None:
        libraries.check(body.library)
        if body.character is not None:
            raise HTTPException(400, 'Choose one character selector')
        try:
            if s.performance_mode == 'director':
                record = director.load(s)
                selected = switch_plan.known_lead(record, body.character_name)
                if not selected or selected.get('text_name'):
                    if body.portrait_hash:
                        raise HTTPException(409, 'Portrait changed')
                    if not selected:
                        if body.order is not None and (not attachment or body.order <= s.pick_order):
                            raise HTTPException(409, 'Superseded selection')
                        selected = await resolve_picker(s, body.character_name, record)
                        libraries.check(body.library)
                    return pick(s, selected, body.order, attachment, body.prompt)
            else:
                selected = cast.lookup(body.character_name)
        except cast.CommandError as exc:
            if s.performance_mode == 'director':
                raise HTTPException(422 if exc.code == 'invalid_actor' else 409, exc.code) from None
            raise HTTPException(409 if exc.code == 'ambiguous_actor' else 404, exc.code) from None
        if selected['id'] not in libraries.public and not libraries.visible(selected):
            raise HTTPException(404, 'Unknown text character')
        body.character = selected['id']
    if body.character is not None:
        libraries.check(body.library)
        actor = character(body.character)
        if not actor or (actor.get('ref') and not libraries.visible(actor)):
            raise HTTPException(404, 'Unknown character')
        if actor.get('temporary') or actor.get('photo'):
            if not attachment or not body.portrait_hash:
                raise HTTPException(409, 'Portrait confirmation required')
            return await select_temp(sid, TempSelection(character=body.character,
                portrait_hash=body.portrait_hash, order=body.order), attachment)
        if body.portrait_hash and body.portrait_hash != actor.get('portrait_hash'):
            raise HTTPException(409, 'Portrait changed')
        if body.character != s.cid or body.order is not None or switching_to(s, actor, body.prompt):
            return pick(s, actor, body.order, attachment, body.prompt)
    saved = recordings.reset_visuals(s, director.load(s), prompt=body.prompt, reason='manual_redraw')
    recordings.queue_root(s, saved)
    return {'revision':s.revision}

@app.get('/api/engine')
async def engine_status(library:str|None=None):
    async with lifecycle.lock:
        libraries.check(library)
        return dict(await asyncio.to_thread(engine.status), engine_keep_s=lifecycle.KEEP_S if lifecycle.LOCAL else 0)

def restart_blocked():
    return any(not s.closed and (s.active_render or s.texts or getattr(s, 'preparing', False)
               or getattr(s, 'prepared', None) or (s.reply_task and not s.reply_task.done()))
               for s in sessions.values())


@app.get('/api/engine/generation')
async def generation_status():
    return dict(engine.generation_status(lifecycle.ready), restart_blocked=restart_blocked())


@app.get('/api/engine/bases')
async def engine_bases(refresh:bool=False, library:str|None=None):
    async with lifecycle.lock:
        libraries.check(library)
        return await asyncio.to_thread(engine.discover_bases, refresh)


@app.get('/api/engine/loras')
async def engine_loras(q:str='', offset:int=0, limit:int=40, library:str|None=None,
                       accelerator:bool|None=None):
    async with lifecycle.lock:
        libraries.check(library)
        mode = libraries.mode
        path = engine.load()['comfyui_path']
    try:
        result = await asyncio.to_thread(loras.search, q, max(0,offset), max(1,min(80,limit)), path,
                                         reference=mode == 'private', ref_path=engine.REF_LORA,
                                         accelerator=accelerator)
        libraries.check(mode)
        return result
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc


# Per-request overrides, output options and adapter edits. Other startup
# parameters take effect only after a successful engine restart.
RENDER_OPTIONS = {'debug', 'loras', 'steps', 'sampler', 'step_cache', 'ref_cache', 'encode_cache'}


def render_active_sessions():
    for session in sessions.values():
        if session.library != libraries.mode or session.closed:
            continue
        who = accounts.current.set(getattr(session, 'account', None))
        try:
            recordings.request_root(session, settings=True)
        except (OSError, ValueError, KeyError) as exc:
            # A bad saved shot must not prevent other sessions using a saved profile.
            session.emit('error', stage='visual_reset', message=str(exc))
        finally:
            accounts.current.reset(who)


async def save_options(body, *, render=True):
    libraries.check()
    try:
        before = engine.public_config(engine.load())
        cfg=engine.public_config(await asyncio.to_thread(engine.save,body))
    except (TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(422,str(exc)) from exc
    if 'startup_preset' in body or (
            'base_model' in body and (engine.standalone(before) or engine.standalone(cfg))):
        # Do not render with a new recipe on the still-running checkpoint.
        return cfg
    # Merely saving a startup resolution must not reset the running shot.
    update_anchor = 'anchor' in body or 'anchor_auto' in body
    changed = any(before.get(key) != cfg.get(key) for key in RENDER_OPTIONS)
    for session in sessions.values():
        if session.library != libraries.mode or session.closed: continue
        if 'dialog_refresh' in body: session.dialog_refresh=cfg['dialog_refresh']
        if 'debug' in body: session.debug=cfg['debug']
        if update_anchor:
            previous = session.anchor
            apply_anchor(session, cfg)
            changed |= previous != session.anchor
    if render and changed:
        render_active_sessions()
    if 'debug' in body and not cfg['debug'].get('rtx_upscale'):
        from . import upscale
        upscale.release()
    return cfg


@app.post('/api/engine/config', dependencies=[Depends(account_gate.profile_write)])
async def engine_config(body:dict, library:str|None=None):
    library = library or libraries.mode
    libraries.check(library)
    async with lifecycle.lock:
        libraries.check(library)
        cfg=await save_options(body)
    if body.get('keep_warm_enabled') is False:
        try:
            await lifecycle.release(sessions, flush=True)
        except (RuntimeError, TimeoutError, OSError) as exc:
            raise HTTPException(503, str(exc)) from exc
    async with lifecycle.lock:
        libraries.check(library)
        return {'config':cfg,'status':await asyncio.to_thread(engine.status)}

@app.post('/api/engine/restart', dependencies=[Depends(account_gate.profile_write)])
async def engine_restart(body:dict|None=None, library:str|None=None):
    library = library or libraries.mode
    libraries.check(library)
    async with lifecycle.lock:
        libraries.check(library)
        # Restart terminates the current Tela process. Check before saving
        # or stopping it. New replies wait for this same lifecycle lock.
        if restart_blocked():
            raise HTTPException(409,'回复正在生成，请等生成结束或停止回复后再重启引擎。')
        cfg=await save_options(body, render=False) if body else engine.load()
        try:
            engine.check_decoder(cfg)
            engine.args(cfg)  # Validate all layers before stopping a working listener.
            if engine.local_preset(cfg):
                await asyncio.to_thread(engine.render_profiles.verify_local, cfg)
                libraries.check(library)
                if restart_blocked():
                    raise HTTPException(409, 'Engine became busy during weight verification')
        except (RuntimeError,OSError,ValueError) as exc:
            raise HTTPException(503,str(exc)) from exc
        try:
            await lifecycle.stop_locked()
            await lifecycle.start_locked(cfg)
            for session in sessions.values():
                if session.library == libraries.mode and not session.closed:
                    apply_anchor(session, cfg)
            if engine.local_preset(cfg) or (
                    engine.REF2VA and cfg.get('base_model', engine.default_base()) != engine.default_base()):
                # A saved startup preset can clear stale per-request step overrides.
                for session in sessions.values():
                    if session.library == libraries.mode and not session.closed:
                        session.debug = engine.public_config(cfg)['debug']
            render_active_sessions()
        except (RuntimeError,TimeoutError,OSError,ValueError) as exc:
            raise HTTPException(503,str(exc)) from exc
        return await asyncio.to_thread(engine.status)

@app.post('/api/engine/reset', dependencies=[Depends(account_gate.profile_write)])
async def engine_reset(library:str|None=None):
    return await engine_config(engine.DEFAULTS, library or libraries.mode)

@app.get('/api/sessions/{sid}/prompt')
def last_prompt(sid:str, sequence:int | None = None):
    s=get_session(sid)
    event = cast.latest_segment(s.events, sequence)
    if event == {}:
        return dict(sequence=None, prompt=None, size=None, steps=None, sampler=None, state=None)
    if event and 'director_prompt' in event:
        return event['director_prompt']
    # Legacy sessions did not record per-shot provenance.
    pattern = '*.attempt0.h3.request.json' if sequence is None else f'{sequence:04d}.attempt0.h3.request.json'
    files=sorted(s.directory.glob(pattern))
    out={'sequence':None,'prompt':None,'size':None,'steps':None,'sampler':None}
    if files:
        try:
            d=json.loads(files[-1].read_text(encoding='utf-8'))
            out={'sequence':files[-1].name.split('.')[0],'prompt':d.get('prompt'),'size':d.get('size'),
                 'steps':d.get('steps'),'sampler':d.get('sampler'),'frames':d.get('frames')}
        except Exception as exc:
            out['error']=str(exc)
    # A later global snapshot cannot be attributed to this legacy request.
    out['state']=None
    return out

@app.get('/api/sessions/{sid}/debug')
async def read_debug(sid:str):
    s=get_session(sid)
    return {'applied':s.debug,'anchor':s.anchor,'anchor_auto':s.anchor_auto,'reanchor':s.reanchor}

@app.post('/api/sessions/{sid}/debug')
async def debug_settings(sid:str,body:dict,request:Request):
    s=get_session(sid,activity=not request.headers.get('X-H3-Background'))
    if not request.headers.get('X-H3-Background'):
        options={}
        for key in ('anchor', 'anchor_auto'):
            if key in body:
                options[key] = body[key]
        if not body or body.get('replace_debug') or engine.DEBUG_KEYS.intersection(body):
            options['debug']={k:v for k,v in body.items() if k in engine.DEBUG_KEYS}
        async with lifecycle.lock:
            libraries.check(s.library)
            await save_options(options)
        s.emit('debug_settings',anchor=s.anchor,debug=s.debug)
    return {'applied':s.debug,'anchor':s.anchor,'anchor_auto':s.anchor_auto}

@app.get('/api/sessions/{sid}/scene-snapshot')
async def get_scene_snapshot(sid: str):
    s = get_session(sid, activity=True)
    return scene_snapshot.export(s)


@app.post('/api/sessions/{sid}/scene-snapshot')
async def load_scene_snapshot(sid: str, request: Request, attachment: str | None = None):
    data = await scene_snapshot.read(request)
    s = get_session(sid, activity=True)
    if attachment and attachment != s.attachment:
        raise HTTPException(409, '通话连接已更换')
    with libraries.admission(s.library):
        return scene_snapshot.restore(s, data)


@app.get('/api/sessions/{sid}/pose-view')
async def pose_preview(sid: str, attachment: str):
    from . import pose_view
    s = get_session(sid, activity=True)
    if not attachment or attachment != s.attachment:
        raise HTTPException(409, 'stale_cast')
    with libraries.admission(s.library):
        row = director.load(s)['fields'].get('pose_view')
        if not row or not pose_view.enabled():
            raise HTTPException(404, 'pose_missing')
        return Response(pose_view.guide(row), media_type='image/png', headers={'Cache-Control':'no-store'})


@app.api_route('/api/sessions/{sid}/camera', methods=['GET', 'POST'])
async def camera_control(sid: str, request: Request, attachment: str, action: str = '', version: int = -1):
    from . import camera_panel
    if not camera_panel.enabled():
        raise HTTPException(404, 'camera_disabled')
    s = get_session(sid, activity=True)
    with libraries.admission(s.library):
        if not attachment or attachment != s.attachment or s.closed:
            raise HTTPException(409, 'stale_cast')
        if not camera_panel.available(s):
            raise HTTPException(409, 'camera_mode')
        record = director.load(s)
        if request.method == 'GET':
            return dict(cast=cast.public(command_continuation.projected(s, record)))
        if version != record['version']:
            raise HTTPException(409, 'stale_cast')
        try:
            return command_continuation.camera_event(s, record, action, 'panel')
        except cast.CommandError as exc:
            raise HTTPException(422, exc.code) from None


@app.post('/api/sessions/{sid}/pose-view')
async def pose_control(sid: str, request: Request, attachment: str,
                       view: Literal['upload','freeze','clear','match','wide','close','side','high','low']):
    from . import pose_view, prop_assets
    s = get_session(sid, activity=True)
    if not attachment or attachment != s.attachment:
        raise HTTPException(409, 'stale_cast')
    version = director.load(s)['version']
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > prop_assets.MAX_BYTES:
            raise HTTPException(413, 'invalid_image')
        raw.extend(chunk)
    with libraries.admission(s.library):
        record = director.load(s)
        if s.closed or attachment != s.attachment or version != record['version']:
            raise HTTPException(409, 'stale_cast')
        if (s.active_render or s.prepared or s.preparing or s.texts or s.pending
                or (s.reply_task and not s.reply_task.done())):
            raise HTTPException(409, 'prop_busy')
        try:
            change = await pose_view.change(s, record, view, bytes(raw) if view == 'upload' else None, interactive=True)
        except cast.CommandError as exc:
            raise HTTPException(422, exc.code) from None
        s.command_hold = True
        event = dict(ok=True, op='pose_view', **change, cast=cast.public(director.load(s)), model_calls=0)
        command_continuation.schedule(s, event)
        event['render_pending'] = bool(s.control_pending)
        s.emit('system_command', **event)
        return event


@app.post('/api/sessions/{sid}/props')
async def prop_control(sid: str, request: Request, name: str, attachment: str,
                       op: Literal['upload','frame','remove'], description: str = ''):
    from . import prop_assets
    if accounts.guest() and op == 'upload':
        raise HTTPException(403, 'Guest uploads disabled')
    s = get_session(sid, activity=True)
    if not attachment or attachment != s.attachment:
        raise HTTPException(409, 'stale_cast')
    version = director.load(s)['version']
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > prop_assets.MAX_BYTES:
            raise HTTPException(413, 'invalid_image')
        raw.extend(chunk)
    with libraries.admission(s.library):
        record = director.load(s)
        if s.closed or attachment != s.attachment or record['version'] != version:
            raise HTTPException(409, 'stale_cast')
        if s.performance_mode != 'director':
            raise HTTPException(409, 'prop_mode')
        if (s.active_render or s.prepared or s.preparing or s.texts or s.pending
                or (s.reply_task and not s.reply_task.done())):
            raise HTTPException(409, 'prop_busy')
        cmd = dict(op='remove_prop' if op == 'remove' else 'add_prop', name=name, description=description)
        try:
            change = prop_assets.change(s, record, cmd, bytes(raw) if op == 'upload' else None)
        except cast.CommandError as exc:
            raise HTTPException(422, exc.code) from None
        s.command_hold = True
        event = dict(ok=True, op=cmd['op'], **change, cast=cast.public(director.load(s)), model_calls=0)
        command_continuation.schedule(s, event)
        event['render_pending'] = bool(s.control_pending)
        s.emit('system_command', **event)
        return event


@app.get('/api/sessions/{sid}/props/{digest}')
async def prop_image(sid: str, digest: str, attachment: str):
    from . import prop_assets
    s = get_session(sid)
    libraries.check(s.library)
    if not attachment or attachment != s.attachment:
        raise HTTPException(409, 'stale_cast')
    for row in director.load(s)['fields'].get('prop_refs', []):
        if row['sha256'] == digest:
            try:
                return Response(prop_assets.read(row), media_type='image/png', headers={'Cache-Control':'no-store'})
            except (OSError, ValueError):
                break
    raise HTTPException(404, 'prop_missing')


@app.get('/api/director-tools')
async def director_tools():
    from . import selflift
    return dict(selflift=bool(await asyncio.to_thread(selflift.configuration)), actor_slots=4,
                take_seconds=[5, 10, 15, 20, 25, 30], director_idle=False)


@app.api_route('/api/sessions/{sid}/director-cast', methods=['GET', 'POST'])
async def director_cast(sid: str, attachment: str, request: Request, body: CastChange | None = None):
    from .libraries import EXAMPLES
    if accounts.guest() and body and body.op != 'remove_actor' and not account_gate.public_actor(body.name):
        raise HTTPException(403, 'Choose a public preset')
    s = get_session(sid, activity=True)
    with libraries.admission(s.library):
        if not attachment or s.attachment != attachment or s.closed or s.performance_mode != 'director':
            raise HTTPException(409, 'stale_cast')
        record = director.load(s)
        if request.method == 'GET':
            catalog = cast.library()
            examples = [dict(id=cid, name=a['name'], aliases=a.get('aliases', []))
                        for cid in EXAMPLES if (a := catalog.get(cid)) and (not engine.REF2VA or a.get('ref'))]
            return dict(cast=cast.public(record), examples=examples)
        if body is None or body.version != record['version']:
            raise HTTPException(409, 'stale_cast')
        if (s.active_render or s.prepared or s.preparing or s.texts or s.pending
                or (s.reply_task and not s.reply_task.done())):
            raise HTTPException(409, 'cast_busy')
        name = body.name.strip()
        control = dict(op=body.op, slot=body.slot, name=name)
        result = system_commands.result(record, control, time.perf_counter(), [])
        return await system_commands.execute(s, result, name, panel=True)


@app.api_route('/api/sessions/{sid}/director-duration', methods=['GET', 'POST'])
async def director_duration(sid: str, attachment: str, request: Request, body: TakePreference | None = None):
    s = get_session(sid, activity=True)
    if not attachment or s.attachment != attachment or s.closed or s.performance_mode != 'director':
        raise HTTPException(409, 'stale_cast')
    if request.method == 'POST' and body is not None:
        s.preferred_take = body.take_seconds
    return dict(take_seconds=s.preferred_take)


@app.get('/api/sessions/{sid}/director-takes')
async def director_takes(sid:str):
    from . import director_review
    s = get_session(sid)
    data = director_review.latest(s)
    if single_stream.enabled() and (take := data['take']):
        # Manual replay is a new selection, independent of the live player's clock.
        take['single_profile'] = single_stream.current_profile(s).name
        take['renditions'] = {}
        take['rendition_profiles'] = {}
        take['rendition_status'] = {}
        windows = {}
        for event in reversed(s.events):
            if event['event'] != 'segment' or event.get('revision') != take['revision']:
                continue
            seq = event['sequence']
            if seq in take['sequences']:
                windows[seq] = event
                if seq == take['sequences'][0]:
                    break
        # Give the earliest replay windows first use of the bounded worker queue.
        for seq in take['sequences']:
            if seq not in windows:
                continue
            item = playable_segment(sid, windows[seq])
            if item.get('rendition'):
                take['renditions'][seq] = item['url']
                take['rendition_profiles'][seq] = item['rendition']
            status = {k: item[k] for k in ('single_status', 'single_job', 'single_options') if k in item}
            if status:
                take['rendition_status'][seq] = status
    # A connected page may have displayed a partial line before a retake
    # failed. Restore the same published turns it would get on reattach.
    draft = getattr(s, 'take_review', None)
    if (s.performance_mode == 'director' and data['take'] and draft
            and draft.get('revision') == s.revision and draft.get('replace') == data['take']['revision']
            and any(e['event']=='error' and e['revision']==s.revision for e in reversed(s.events))):
        data['recovery'] = dict(revision=s.revision, turns=published_history(s.events)[-2:])
    return data


@app.post('/api/sessions/{sid}/full-reset')
async def full_reset(sid: str, attachment: str):
    s = get_session(sid, activity=True)
    if s.closed or not attachment or attachment != s.attachment:
        raise HTTPException(409, 'stale_attachment')
    with libraries.admission(s.library):
        return state_reset.apply(s, 'fresh')


@app.post('/api/sessions/{sid}/messages')
async def message(sid:str,body:Message,request:Request=None):
    timing = request.scope.get('h3_timing') if request is not None else None
    started = time.perf_counter()
    s=get_session(sid,activity=True)
    if ((body.attachment is not None and body.attachment != s.attachment)
            or (body.base_revision is not None and body.base_revision < s.switch_revision)):
        return dict(revision=s.revision, superseded=True)
    checked = time.perf_counter()
    with libraries.admission(s.library):
        accepted = time.perf_counter()
        result = await accept_message(sid, s, body, timing=timing)
        if timing is not None:
            timing.update(lookup=checked-started, admission=accepted-checked,
                          accept=time.perf_counter()-accepted)
        return result


async def accept_message(sid, s, body, *, game=False, planned=None, game_tail=None, timing=None):
    from . import camera_panel
    from . import director_review
    whole = not (body.verbatim or getattr(body, '_voice_truncated', False) or getattr(body, 'replace_revision', None))
    reset = state_reset.command(body.text) if whole else None
    exiting = reset == 'world'
    if exiting and not director.load(s)['fields'].get('world'):
        # Styling, local scenery and camera controls also exist outside a world.
        # A new revision supersedes any uncommitted world entry.
        return state_reset.apply(s, 'world')
    if not exiting and accounts.guest() and not body.verbatim:
        account_gate.check_identity(body.text)
    redo = director_review.replacement(s, body, director.load(s)) if getattr(body, 'replace_revision', None) is not None else None
    # Do not advance the revision under a live writer or discard unplayed speech.
    if (whole and not game and s.performance_mode != 'game' and not exiting and (s.pending or command_continuation.busy(s))
            and (action := camera_panel.match(s, body.text))):
        # Keep the active speaker's question paired with its reply on recovery.
        s.emit('user', text=body.text, verbatim=False, local_control=True)
        try:
            command_continuation.camera_event(s, director.load(s), action, camera_panel.origin.get())
        except cast.CommandError as exc:
            s.emit('system_command', op='camera', ok=False, error=exc.code, model_calls=0,
                   cast=cast.public(director.load(s)))
        return dict(revision=s.revision, control='camera', **s.language_state())
    # A game command already went through whole-utterance control matching.
    if not game and not exiting and reset and not (reset == 'camera' and camera_panel.match(s, body.text, body.verbatim)):
        return state_reset.apply(s, reset)
    from .voice import performance_command
    mode = performance_command(body.text) if whole and not game and not exiting else None
    if mode:
        return dict(performance.set_performance_mode(s, mode), revision=s.revision)
    if s.performance_mode == 'game' and (not reset or reset == 'camera'):
        control = language.intent(body.text)
        if control not in ('hangup', 'playback', 'stop') or (
                control == 'stop' and game_turn.state(s)['fields'].get('active_action')):
            before = time.perf_counter()
            result = await game_turn.get(s).put(body.text, receipt=getattr(body, 'game_receipt', False))
            if timing is not None:
                timing['game'] = time.perf_counter() - before
            return result
    if (whole and not exiting and not game and s.performance_mode != 'game' and not redo
            and (name := lead_switch.known_assignment(body.text) or lead_switch.match(body.text))):
        try:
            # Only an already resolved lead is a local control. New names need the joint plan below.
            if actor := switch_plan.known_lead(director.load(s), name):
                result = use_temp(s, actor, direct=True, command=body.text)
                return dict(revision=s.revision, control='switch_lead', character=s.cid,
                            role_name=s.role_name, cast=result['cast'], **s.language_state())
        except cast.CommandError as exc:
            # A conflicting slot or ambiguous alias needs a visible acknowledgement too.
            if s.reply_task and not s.reply_task.done():
                s.reply_task.cancel()
            s.new_revision(s.cid, s.prompt)
            s.done = s.command_hold = True
            s.emit('user', text=body.text, verbatim=False)
            s.emit('system_command', op='switch_lead', ok=False, error=exc.code, model_calls=0,
                   cast=cast.public(director.load(s)), **exc.details)
            s.emit('generation_done')
            return dict(revision=s.revision, control='switch_lead', error=exc.code, **s.language_state())
    if s.mode_cut_pending:
        s.mode_cut_pending = False
        visuals.clear_tail(s, director.load(s), force=True, reason='mode_change')
    control=None if exiting or body.verbatim or game else language.intent(body.text)
    if control=='hangup':
        await close_session(sid,'command')
        return {'revision':s.revision,'control':'hangup'}
    if s.reply_task and not s.reply_task.done():s.reply_task.cancel()
    record=director.load(s)
    if control=='playback' or (control=='stop' and not record['fields'].get('active_action')):
        s.new_revision(s.cid,s.prompt)
        s.idle_hold_until=0
        s.done=True
        s.emit('cancelled',reason='playback')
        return {'revision':s.revision,'control':'playback',**s.language_state()}
    # Waiting visuals may advance. Keep the explicitly pinned speech parent.
    recording = getattr(s, 'recording', None)
    director_mode = s.performance_mode == 'director' and not exiting
    before = time.perf_counter()
    parent = (idle.screen_tail(s, record, body.screen)
              if not director_mode and not recording and body.screen and handoff.mode() == 'latent' else None)
    if timing is not None:
        timing['screen'] = time.perf_counter() - before
    previous_playout=s.playout
    rolling=previous_playout.matches(record['version'])
    carry=not director_mode and not recording and not parent and rolling
    before = time.perf_counter()
    s.new_revision(record['preset'] or s.cid,s.prompt,keep_playout=carry,game=game,game_tail=game_tail)
    if timing is not None:
        timing['revision'] = time.perf_counter() - before
    revision=s.revision
    s.deciding = not body.verbatim
    if director_mode:
        from . import staging
        director_review.begin(s, record, redo)
        if redo:
            s.take_review['replace'] = body.replace_revision
            record = director_review.source(s, record)
        s.take_seconds = body.take_seconds or (not body.verbatim and staging.explicit_duration(body.text)) or (redo['seconds'] if redo else s.preferred_take)
    else:
        s.take_seconds = None
    if exiting or director_mode or s.cid == cast.VACANT:
        s.idle_anchor = None
        s.reply_parent = director.tail(record)
    elif recording:
        # Idle display can keep moving. The movie branches only from the
        # previous committed shot, including when a client sends an old token.
        s.idle_anchor = None
        s.reply_parent = director.tail(record)
        idle.interrupt('recorded_input')
    elif parent:
        # Pin speech to the chosen screen. Only finished idle media can
        # cross this input revision, never the pending renderer.
        if rolling:
            s.playout.version=record['version']
            s.playout.ready.extend(previous_playout.ready)
        s.displayed=body.screen
        s.pinned_scene=(body.screen,refresh.scope(s.cid,record['fields'])) if director.staged(record['fields'],record['preset']) else None
        s.reply_parent=parent
        s.emit('playout',anchor=body.screen,decision='screen',wait_s=0.)
    else:
        if carry:s.playout.on_input(s.revision)
        else:idle.interrupt('text_or_recognized_utterance')
        before = time.perf_counter()
        await idle.set_anchor(s,body.idle_anchor,body.idle_fallback)
        if timing is not None:
            timing['anchor'] = time.perf_counter() - before
    if s.revision!=revision or s.closed:return {'revision':s.revision,'superseded':True}
    s.idle_hold_until=0
    s.last_user,s.verbatim,s.request_at=body.text,body.verbatim,stamp()
    s.seed=redo['seed'] if redo else body.seed
    s.game_plan=planned
    s.emit('user',text=body.text,verbatim=body.verbatim,**({'replaces_revision':body.replace_revision} if redo else {}))
    if redo:
        s.emit('retake_requested', trigger='retake')
    s.reply_task=asyncio.create_task(reply(s,body.text,body.verbatim))
    return {'revision':s.revision,**s.language_state(),**({'game_tail': game_tail} if game_tail else {})}

@app.post('/api/sessions/{sid}/played/{seq}')
async def played(sid:str,seq:int):
    # An outgoing reply can reach the screen while the next model loads.
    s=get_session(sid)
    if s.library == libraries.mode:
        s.last_seen=time.monotonic()
    segment = s.pending.pop(seq,None)
    if segment is None:
        segment = game_turn.published(s, seq)
    if segment is not None:
        s.displayed=f'speech:{seq}'
        if s.game_input:
            s.game_input.acknowledge(seq, segment)
    s.pipeline_outstanding.discard(seq);s.pipeline_signal.set()
    return {'ok':True}

@app.post('/api/sessions/{sid}/telemetry')
async def telemetry(sid:str,request:Request):
    data=await request.json();s=get_session(sid,activity=request.headers.get('X-H3-Background')!='1')
    s.emit('browser',**{k:v for k,v in data.items() if k not in ('event','at','revision')})
    return {'ok':True}

@app.post('/api/sessions/{sid}/playhead')
async def playback_progress(sid:str,request:Request):
    from .playback_clock import ledger
    s=get_session(sid)
    try:data=await request.json()
    except ValueError:return {'accepted':False}
    accepted=ledger(s).observe(data)
    return {'accepted':accepted}

SSE_HEARTBEAT_S = 8
CLIENT_EVENTS = {
    'clip_reset', 'idle_refresh_requested', 'idle_refresh_queued', 'idle_refresh_rejected',
    'idle_refresh_started', 'idle_refreshed', 'redraw_queued', 'redraw_started', 'redraw_ready',
    'redraw_continuation_scheduled', 'control_rendered',
    'retake_requested', 'retake_ready', 'retake_failed', 'camera_reframed',
    'library', 'catalog_changed', 'temp_selected', 'visual_reset', 'performance_mode', 'state_reset', 'world_exited', 'snapshot_loaded',
    'reanchor', 'talk_photo_anchor_settings', 'language', 'session_closed', 'session', 'settings', 'reply_delta',
    'transcript', 'segment', 'generating', 'generation_done', 'error', 'session_resumed',
    'cancelled', 'direction', 'system_command', 'switch_classified',
}
SEGMENT_KEYS = {
    'playback_epoch','playback_key','playback_buffer_s',
    'game_target',
    'game_accel',
    'at', 'revision', 'sequence', 'audio', 'character', 'role_name', 'text', 'duration',
    'frames', 'fps', 'role', 'quality_policy', 'hold_visual', 'final_segment', 'segment_index',
    'segment_count', 'estimated_s', 'quiet_lead_s', 'native_frames', 'outfit_only',
    'shot_version', 'world_shot', 'scene_shot', 'dialogue_idle', 'idle_parent', 'perf', 'take_seconds', 'cast',
}


def playable_segment(sid, event):
    # Pending entries are published approvals, without the event log envelope.
    item = {k: v for k, v in event.items() if k in SEGMENT_KEYS}
    if event.get('director_preview') is True:
        item['director_preview'] = True
    url = f'/api/sessions/{sid}/segments/{item["sequence"]}.mp4?revision={item["revision"]}'
    segment = dict(item, event='segment', url=url)
    return renditions.select(sessions.get(sid), segment) if single_stream.enabled() else segment


def client_event(sid, event):
    # Use exactly the same public projection for recovery and live events.
    kind = event['event']
    if kind in ('game_planning','game_target','game_dispatched'):
        return {k: event[k] for k in ('event','at','revision','target','supersedes','queued') if k in event}
    if kind in ('clip_reset', 'visual_reset') or kind.startswith(('idle_refresh', 'redraw_', 'retake_')):
        if kind not in CLIENT_EVENTS:
            return None
        keys = ('event', 'revision', 'at', 'reason', 'trigger', 'after_sequence', 'shot_version')
        if kind == 'redraw_started':
            keys += ('clip',)  # The active replacement player correlates this opaque clip ID.
        return {key: event[key] for key in keys if key in event}
    if kind in ('voice_error', 'non_english_visual_warning'):
        # Diagnostics can include ASR exceptions, planner text and local paths.
        return {key: event[key] for key in ('event', 'revision', 'at') if key in event}
    if kind == 'quality_diagnostic' and event.get('perf'):
        return {k: event[k] for k in ('event', 'revision', 'sequence', 'perf', 'idle', 'at') if k in event}
    if kind == 'direction':
        return {k: v for k, v in event.items() if k in ('event', 'at', 'revision', 'intent', 'requested_seconds')}
    if kind == 'segment':
        return playable_segment(sid, event)
    if kind == 'generating':
        session = sessions.get(sid)
        if (session and session.performance_mode == 'dialogue' and event.get('role') == 'head'
                and event.get('audio') == 'generate' and not event.get('cutscene')
                and not single_stream.enabled(session)):
            return dict(event, single_stream=single_stream.enabled(), raw_head=True)
        if single_stream.enabled():
            return dict(event, single_stream=True)
    if kind in CLIENT_EVENTS:
        return event


@app.get('/api/sessions/{sid}/events')
async def events(sid:str,request:Request,after:int=0):
    s=get_session(sid)
    try:after=max(0,after,int(request.headers.get('last-event-id','0')))
    except ValueError:raise HTTPException(400,'Invalid event cursor')
    async def stream():
        s.rendition_watchers += 1
        s.rendition_disconnected = False
        try:
            cursor=after
            last_result = object()
            heartbeat = time.monotonic() + SSE_HEARTBEAT_S
            # Flush headers through proxies before the client's 8s open deadline.
            yield ': connected\n\n'
            while not await request.is_disconnected():
                s.signal.clear()
                # Transient playback feedback never consumes a publication cursor.
                profile = single_stream.current_profile(s)
                latest = profile and (profile, s.single_enabled, s.restored_playback, s.revision,
                                      next(reversed(s.rendition_results), None))
                if profile and latest != last_result:
                    last_result = latest
                    update = dict(profile=profile.name, results=dict(s.rendition_results))
                    if s.restored_playback and single_stream.owner(accounts.current.get()) == single_stream.owner(s.account):
                        update['playback_token'] = s.restored_playback
                    if files := renditions.files(s):
                        update['files'] = files
                    if profile.serial:
                        update.update(options=profile.options(), enabled=s.single_enabled, revision=s.revision)
                    yield 'event: single_stream\ndata: '+json.dumps(update)+'\n\n'
                while cursor<len(s.events):
                    event=client_event(sid, s.events[cursor]);cursor+=1
                    if event is None:continue
                    yield 'id: '+str(cursor)+'\ndata: '+json.dumps(event,ensure_ascii=False,separators=(',',':'))+'\n\n'
                if s.closed:return
                # Browser telemetry also wakes signal. It must never postpone a pulse.
                remaining = heartbeat - time.monotonic()
                if remaining <= 0:
                    heartbeat = time.monotonic() + SSE_HEARTBEAT_S
                    # No id, no log entry and no extension of user activity.
                    yield 'event: heartbeat\ndata: {}\n\n'
                    continue
                try:await asyncio.wait_for(s.signal.wait(),remaining)
                except asyncio.TimeoutError:pass
        finally:
            s.rendition_watchers -= 1
            if not s.rendition_watchers:
                s.rendition_disconnected = True
                renditions.cancel_pending(s)
                s.signal.set()
    return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})

# Each response has its own deadline. A slow viewer cannot queue another
# session behind its media. The player orders live downloads by deadline.
async def relay_chunks(data):
    next_send = 0.
    for start in range(0, len(data), 5000):
        chunk = data[start:start+5000]
        now = time.perf_counter()
        slot = max(now - .005, next_send)
        next_send = slot + len(chunk) * .048 / 5000
        if slot > now:
            await asyncio.sleep(slot - now)
        yield chunk


async def measured_chunks(chunks, session, sequence, revision, entered):
    # Yield completion measures the ASGI send boundary, not receipt on the
    # phone. Compare it with edge body bytes and browser delivery telemetry.
    first = None
    sent = 0
    complete = False
    try:
        async for chunk in chunks:
            if first is None:
                first = time.perf_counter()
            yield chunk
            sent += len(chunk)
        complete = True
    finally:
        session.emit('media_transfer', sequence=sequence, media_revision=revision,
                     bytes_sent=sent, complete=complete,
                     first_ms=round(1000*(first-entered), 2) if first else None,
                     total_ms=round(1000*(time.perf_counter()-entered), 2))


class RelayVideo(FileResponse):
    """Leave room for input and SSE on the shared public SSH transport."""
    chunk_size = 8192

    async def __call__(self, scope, receive, send):
        # Keep Starlette's range, conditional, and disconnect handling. Send
        # the faststart prefix immediately, then spread the rest of a normal
        # window over at most three seconds. No GPU or session lock is held.
        burst = 48 * 1024
        rate = 112 * 1024
        due = 0.

        async def paced(event):
            nonlocal burst, rate, due
            if event['type'] == 'http.response.start':
                size = int(dict(event['headers']).get(b'content-length', 0))
                rate = max(rate, size / 3)
            elif event['type'] == 'http.response.body' and event.get('body'):
                size = len(event['body'])
                now = time.perf_counter()
                if burst <= 0 and due > now:
                    await asyncio.sleep(due - now)
                burst -= size
                if burst <= 0:
                    due = max(due, now) + size / rate
            await send(event)

        await super().__call__(scope, receive, paced)


def fragment_response(data: bytes, request: Request, timing: str):
    """Byte ranges refer to the exact remuxed representation, never the input."""
    size=len(data)
    tag='"'+hashlib.sha256(data).hexdigest()+'"'
    headers={'Cache-Control':'private, max-age=3600', 'Accept-Ranges':'bytes',
             'ETag':tag, 'Server-Timing':timing}
    # Only one range is needed. Ignore multipart/invalid ranges and
    # return the complete representation if If-Range no longer matches.
    match=re.fullmatch(r'bytes=([0-9]{0,16})-([0-9]{0,16})',request.headers.get('range','').strip(),re.I)
    if match and any(match.groups()) and request.headers.get('if-range',tag)==tag:
        lo,hi=match.groups()
        start=int(lo) if lo else max(0,size-int(hi))
        end=min(size-1,int(hi)) if lo and hi else size-1
        if start>end:
            return Response(status_code=416,headers={'Content-Range':f'bytes */{size}', 'Cache-Control':'no-store'})
        headers['Content-Range']=f'bytes {start}-{end}/{size}'
        return Response(data[start:end+1],status_code=206,media_type='video/mp4',headers=headers)
    return Response(data,media_type='video/mp4',headers=headers)


@app.get('/api/sessions/{sid}/segments/{seq}.mp4')
async def early_segment(sid:str,seq:int,revision:int,request:Request,fragmented:bool=False,keyframes:bool=False):
    """Start the media request during inference. Publish only the checked final file.

    This saves a mobile round trip; it does not expose raw/empty/incomplete media.
    FileResponse retains ordinary MP4 byte-range support after the file is ready.
    """
    s=get_session(sid)
    if seq<1 or seq>s.sequence+1:raise HTTPException(404,'视频段不存在')
    path=s.directory/f'{seq:04d}.mp4'
    entered=time.perf_counter()
    deadline=time.monotonic()+125
    # Most requests are prefetches for the latest approval. Keep the same
    # sequence and revision fence without walking hours of older telemetry.
    while not (path.exists() and any(e['event']=='segment' and e.get('sequence')==seq
                                     and e.get('revision')==revision for e in reversed(s.events))):
        if s.closed or revision!=s.revision:raise HTTPException(409,'本段已被新的对话替代')
        if await request.is_disconnected():return
        if any(e['event']=='error' and e.get('revision')==revision for e in s.events[-12:]):raise HTTPException(503,'本段未能生成')
        if time.monotonic()>deadline:raise HTTPException(504,'视频仍在准备中')
        await asyncio.sleep(.01)
    approved=time.perf_counter()
    timing=f'publish;dur={(approved-entered)*1000:.1f}'
    if fragmented:
        try:
            data=await asyncio.to_thread(media.fragment_mp4,path,keyframes)
        except (ImportError,ValueError,OSError) as exc:
            raise HTTPException(415,'Use the ordinary MP4') from exc
        # A published tail may still be playing after the next question.
        # Use the same immutable approval as native Range, including retries.
        if s.closed or (revision!=s.revision and not (
                request.query_params.get('live')=='1' and any(
                    e['event']=='segment' and e.get('sequence')==seq and e.get('revision')==revision
                    for e in reversed(s.events)))):
            raise HTTPException(409,'本段已被新的对话替代')
        timing+=f', remux;dur={(time.perf_counter()-approved)*1000:.1f}'
        response=fragment_response(data,request,timing)
        if request.query_params.get('live')=='1':
            response.headers['X-Accel-Buffering']='no'
        if (request.query_params.get('pace')=='1' and response.status_code in (200,206)
                and request.headers.get('host','').endswith(':8444')
                and request.headers.get('x-forwarded-proto')=='https'):
            chunks=relay_chunks(response.body)
            if request.headers.get('x-h3-measure')=='1':
                chunks=measured_chunks(chunks,s,seq,revision,entered)
            return StreamingResponse(chunks,status_code=response.status_code,
                                     headers=dict(response.headers))
        return response
    headers = getattr(request, 'headers', {})
    relay = (headers.get('host', '').endswith(':8444') and headers.get('x-forwarded-proto') == 'https'
             and getattr(s, 'performance_mode', None) in ('dialogue', 'game') and not single_stream.enabled(s))
    response_type = RelayVideo if relay else FileResponse
    if relay:
        timing += ', relay'
    return response_type(path,media_type='video/mp4',headers={'Cache-Control':'private, max-age=3600','Server-Timing':timing})

@app.get('/api/sessions/{sid}')
async def snapshot(sid:str,lite:int=1,seen:int|None=None,after:int|None=None):
    s=get_session(sid)
    drained=s.done and not s.texts and not s.prepared and not s.preparing and not s.active_render and not s.control_pending and not game_turn.busy(s)
    if lite:
        recovery = {}
        if s.game_tail:
            recovery['game_tail'] = s.game_tail
        if seen is not None:
            # The shared photo can change one turn before the latest HTTP ack.
            # Its preview is durable state independent of replay cursors.
            if s.library == libraries.mode == 'private':
                actor = libraries.private.get(s.cid)
                if actor and (actor.get('temporary') or actor.get('photo')):
                    recovery['active_temp'] = dict(temp_status(s, actor, s.visual_version),
                                                   cast=cast.public(director.load(s)))
            recovery['ready'] = [playable_segment(sid, item) for seq, item in sorted(s.pending.items())
                                 if seq > seen and item['revision'] == s.revision]
        if after is not None:
            # Bounded catch-up for a broken stream. Preserve the original IDs
            # so a racing SSE replay cannot duplicate a delta or a segment.
            updates = recovery['updates'] = []
            for index in range(max(0, after), len(s.events)):
                raw = s.events[index]
                # A peer upload changes the library, independently of which
                # turn was active. Replay only entries still in the private catalog.
                if raw['event'] == 'catalog_changed':
                    actor = libraries.private.get(raw['character'].get('id'))
                    if (s.library != 'private' or libraries.mode != 'private' or not actor
                            or actor.get('portrait_hash') != raw['character'].get('portrait_hash')):
                        continue
                elif raw.get('revision') != s.revision:
                    continue
                event = client_event(sid, raw)
                if event is not None:
                    if len(updates) == 64:
                        recovery['more_updates'] = True
                        break
                    updates.append((index + 1, event))
        return {'library':account_gate.library_view() if accounts.guest() else libraries.status(), 'engine_loading':lifecycle.loading_status(), 'restart_blocked':restart_blocked(),
                'id':sid,'performance_mode':s.performance_mode,'character':s.cid,'role_name':s.role_name,'revision':s.revision,**s.language_state(),
                'drained':drained,'active_render':s.active_render,'pending':len(s.pending),
                'command_hold':s.command_hold, **recovery}
    return {'id':sid,'performance_mode':s.performance_mode,'character':s.cid,'role_name':s.role_name,'revision':s.revision,**s.language_state(),'events':s.events,'pending':list(s.pending.values()),'text_done':s.done,'text_queue':len(s.texts),'prepared':len(s.prepared),'rendering':s.active_render,'drained':drained}

@app.post('/api/sessions/{sid}/cancel')
async def cancel(sid:str,request:Request):
    body=await request.json()
    s=get_session(sid,activity=True)
    if body.get('revision',s.revision)!=s.revision:return {'revision':s.revision,'superseded':True}
    if s.reply_task and not s.reply_task.done():s.reply_task.cancel()
    s.new_revision(s.cid,s.prompt);s.done=True
    s.root_pending = False
    s.emit('cancelled',reason='client stopped waiting; newer utterance may proceed')
    return {'revision':s.revision}

async def close_session(sid, reason):
    s=sessions.get(sid)
    if not s or s.closed:return {'ok':True}
    s.closed=True
    game_turn.stop(s, 'hangup')
    renditions.cancel_pending(s)
    if getattr(s, 'recording', None):
        s.recording.close()
    s.emit('session_closed',reason=reason)
    lifecycle.log('closed',sid=sid,reason=reason,inactive_s=round(time.monotonic()-s.last_seen,2))
    s.texts.clear();s.prepared.clear();s.pending.clear()
    s.pipeline_outstanding.clear();s.pipeline_signal.set()
    tasks={s.task,s.producer,s.reply_task,*s.background_tasks,*s.diagnostic_tasks}-{None,asyncio.current_task()}
    for task in tasks:task.cancel()
    try:(s.directory/'closed').touch()
    except OSError:lifecycle.logger.exception('Cannot persist hangup for %s',sid)
    await asyncio.gather(*tasks,*(ws.close(code=4000,reason=reason) for ws in list(s.sockets)),return_exceptions=True)
    # The next page can arrive immediately after pagehide. Finish queued
    # events before making this session eligible for disk recovery.
    from . import timeline
    try:await asyncio.to_thread(timeline.flush)
    except OSError:lifecycle.logger.exception('Cannot flush session log for %s',sid)
    sessions.pop(sid,None)
    if s.library == libraries.mode:
        await lifecycle.release(sessions, idle_since=s.last_seen if reason == 'timeout' else None)
    return {'ok':True}


@app.post('/api/sessions/{sid}/hangup')
@app.delete('/api/sessions/{sid}')
async def close(sid:str,attachment:str|None=None):
    s=sessions.get(sid)
    if attachment and s and s.attachment!=attachment:
        return {'ok':True,'superseded':True}
    return await close_session(sid,'client')

@app.get('/api/assets')
def assets():
    path=ROOT/'characters/motion/manifest.json'
    data=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
    keys={'url','character','kind','duration'}
    visible = {actor['id'] for actor in characters()}
    return {key:{k:v for k,v in value.items() if k in keys} for key,value in data.items() if value.get('character') in visible and value.get('kind')!='ack' and not key.endswith('/ack')}

@app.post('/api/evidence/{name}')
async def save_evidence(name:str,request:Request):
    if not re.fullmatch(r'[a-zA-Z0-9_-]+\.(webm|json|png)',name):raise HTTPException(400,'Invalid evidence filename')
    dest=ROOT/'evidence'/name
    count=0
    with dest.open('wb') as f:
        async for chunk in request.stream():
            count+=len(chunk)
            if count>400*1024*1024:raise HTTPException(413,'Recording too large')
            f.write(chunk)
    return {'saved':name,'bytes':count}

# Expose only the call client. Archived demos include their own camera UI.
@app.get('/static/{asset}')
def static_asset(asset: str):
    if asset not in {'activity-hud.css', 'activity-hud.js', 'accounts.css', 'accounts.js', 'app.css', 'app.js', 'performance.js', 'production.js', 'production.css', 'library.css', 'library.js', 'settings.js', 'perf-panel.js', 'perf-panel.css', 'connection.js', 'embedded-browser.js', 'i18n.js',
                     'fullscreen.js', 'fullscreen.css', 'media-unlock.mp4', 'pcm-worklet.js', 'player.js', 'speech-stream.js', 'live-dlss5.js', 'portrait-tone.js', 'playback-clock.js',
                     'director-cast.js', 'director-cast.css', 'director-camera.js', 'director-edit.js', 'director-edit.css',
                     'version.js', 'version.css', 'toolbar.js', 'toolbar.css'}:
        raise HTTPException(404)
    return FileResponse(ROOT/'static'/asset)

@app.get('/characters/characters.json')
def public_catalog():
    if accounts.guest():
        return characters()
    return [dict(TEXT_LEAD)]

@app.get('/characters/motion/manifest.json')
def public_motion_manifest():
    return assets()


@app.api_route('/characters/motion/{asset:path}', methods=['GET', 'HEAD'])
async def motion_file(asset: str, request: Request):
    if not any(item.get('url') == request.url.path for item in assets().values()):
        raise HTTPException(404)
    return await StaticFiles(directory=ROOT/'characters/motion').get_response(asset, request.scope)

@app.api_route('/media/einstein-idle/' + temp_character.ID + '/{token}.mp4', methods=['GET', 'HEAD'])
def temporary_idle_video(token: str):
    if libraries.mode != 'private' or not idle.cached(token, temp_character.ID):
        raise HTTPException(404)
    return FileResponse(idle.cache_dir(temp_character.ID) / (token + '.mp4'),
                        media_type='video/mp4', headers={'Cache-Control': 'private, no-store'})


class RuntimeMedia(StaticFiles):
    private = (RUN / 'private').resolve()

    def __init__(self, *, directory):
        super().__init__(directory=directory)
        self.media_root = Path(directory).resolve()

    def lookup_path(self, path):
        full, stat = super().lookup_path(path)
        if stat and Path(full).is_relative_to(self.private):
            return '', None
        if stat:
            parts = Path(full).relative_to(self.media_root).parts
            if (len(parts) >= 2 and parts[0].lower() == 'einstein-idle'
                    and photo_characters.ID.fullmatch(parts[1].lower())
                    and (libraries.mode != 'private' or libraries.target or parts[1] not in libraries.private
                         or len(parts) != 3 or not re.fullmatch(r'[0-9a-f]{24}\.mp4', parts[2]))):
                return '', None
        return full, stat


app.mount('/media',RuntimeMedia(directory=RUN),name='media')

@app.get('/v2/')
def index_v2():
    return account_gate.page(web_page, ROOT/'static/v2.html', headers={
        'Permissions-Policy': 'camera=()', 'Cache-Control': 'no-store, must-revalidate', 'Pragma': 'no-cache'})

@app.get('/')
def index():
    return account_gate.page(web_page, ROOT/'static/index.html',headers={'Permissions-Policy':'camera=()', 'Cache-Control':'no-store, must-revalidate','Pragma':'no-cache'})


from .voice import install as install_voice
from . import game_turn
install_voice(app,get_session,message,Message,game_message=game_turn.submit)

from . import single_stream

def rendition_busy():
    return (idle.active or studio.priority.waiting or studio.priority.reason()
            or studio.queue.gpu.locked() or studio.redraws.gpu.locked())

renditions = single_stream.Renditions(sessions, rendition_busy, TELA, gpu_lock)
if single_stream.enabled():
    renditions.install(app, fragment_response)
idle.install(app,get_session,character,sessions,gpu_lock,TELA,renditions=renditions if single_stream.enabled() else None)

from . import production, live_dlss5, portrait_tone
studio = production.install(app, ROOT / 'production', get_session, sessions, libraries, gpu_lock.locked, gpu_lock=gpu_lock)
live_dlss5.install(app, sessions, studio)
web_page = FileResponse
if os.getenv('H3_POSE_STUDIO') == '1':
    from . import pose_gateway
    pose_gateway.install(app, sessions, lifecycle, studio, libraries, gpu_lock)
    web_page = pose_gateway.page
portrait_tone.install(app, sessions)
account_gate.install(app, ROOT)
app.add_middleware(InputTiming)
