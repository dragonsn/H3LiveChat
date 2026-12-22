"""Local H3 conversation server. A single GPU queue, no writes outside this checkout."""
import asyncio
import hashlib
import json
import os
import re
import time
import uuid
from collections import deque
from . import media,idle,latent,engine,loras,handoff,lifecycle,postprocess
from .profiling import Trace
from .gpu_guard import guard
from . import director, language, refresh
from .playout import Playout
from .native_worker import worker
from .utterance import bounded_text,sentences
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / 'runtime'
RUN.mkdir(exist_ok=True)
TELA = engine.URL
LLM = os.getenv('H3_LLM_URL', 'http://127.0.0.1:8871/v1')
FRAMES = latent.head_frames()
FPS = 24
DURATION = FRAMES / FPS

app = FastAPI(title='H3 Live Chat')
gpu_lock = asyncio.Lock()
sessions = {}

@app.on_event('startup')
async def warm_independent_asr():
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
    app.state.gpu_guard_task=asyncio.create_task(guard.watch(lambda: lifecycle.ready or not lifecycle.LOCAL))
    app.state.watchdog=asyncio.create_task(lifecycle.watch(sessions,close_session))

@app.on_event('shutdown')
async def stop_gpu_guard():
    await asyncio.to_thread(postprocess.stop)
    app.state.watchdog.cancel()
    await asyncio.gather(app.state.watchdog, return_exceptions=True)
    try:
        await lifecycle.release(sessions, flush=True)
    except Exception:
        lifecycle.logger.exception('Failed to release idle Tela on shutdown')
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

def characters():
    return list(director.CATALOG.values())

def character(cid):
    return director.CATALOG.get(cid)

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
    history = []
    question = None
    for event in events:
        kind = event['event']
        if kind == 'user':
            question = event
        elif kind == 'role_changed':
            history.clear()
        elif kind == 'reply_delta' and question and event['revision'] == question['revision']:
            if not history or history[-1]['revision'] != event['revision']:
                history.append(dict(revision=event['revision'], user=question['text'], reply=''))
            history[-1]['reply'] += event['text']
    return history[-6:]


class Session:
    def __init__(self, cid, prompt, restored_id=None, restored_events=None):
        self.id = restored_id or uuid.uuid4().hex[:12]
        self.directory = RUN / self.id
        self.directory.mkdir(exist_ok=True)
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
        self.background_tasks=set()
        self.directed_parts=None
        self.shot_record=None
        self.prepared = deque()
        self.preparing = False
        self.active_render = False
        self.producer = None
        self.last_seen = time.monotonic()
        self.sockets = set()
        self.verbatim = False
        self.seed = None
        preferences = engine.public_config(engine.load())
        self.debug = preferences['debug']
        self.anchor = preferences['anchor']
        self.reanchor = refresh.DEFAULT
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
        self.attachment = None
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
            refresh.restore(self)
            self.revision=max(e.get('revision',0) for e in self.events)
            self.sequence=max((e.get('sequence',0) for e in self.events),default=0)
            for e in self.events:
                if (e['event']=='reanchor_settings' and isinstance(e.get('reanchor'), str)
                        and e['reanchor'] in refresh.SCHEMES):
                    self.reanchor=e['reanchor']
                if e['event']=='language' and e.get('code') in language.TAGS:
                    self.language=e['code']
                    self.ui_language=e.get('ui_language',language.LOCALES[self.language])
                    self.preference=self.language if e.get('pinned') else None
                    self.language_revision=e.get('revision',0)
                if e['event']=='segment':self.history_version=e.get('shot_version')
            for turn in published_history(self.events):
                self.last_user=turn['user']
                self.history.extend([dict(role='user',content=turn['user']),
                                     dict(role='assistant',content=turn['reply'])])
            self.emit('session_resumed',id=self.id,interrupted_work_not_requeued=True)
        else:self.emit('session', id=self.id, character=cid, prompt=prompt, cast_version=2)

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

    def emit(self, kind, **data):
        if self.closed and kind!='session_closed':return
        event = {'event':kind, 'at':stamp(), 'revision':self.revision, **data}
        self.events.append(event)
        from . import timeline
        timeline.append(self.directory/'events.jsonl',event)
        self.signal.set()

    def new_revision(self, cid, prompt, *, keep_playout=False):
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
        self.emit('settings', before=before, after={'character':cid,'prompt':prompt})

class NewSession(BaseModel):
    character: str = director.PRESET
    prompt: str = Field(default='',max_length=2000)

class Settings(NewSession):
    character: str | None = None

class Message(BaseModel):
    idle_anchor: str | None = None
    screen: str | None = None
    idle_fallback: str | None = None
    text: str = Field(min_length=1,max_length=5000)
    verbatim: bool = False
    seed: int | None = Field(default=None,ge=0,le=2147483647)

async def warm_engine(s):
    if os.getenv('H3_WEB_ONLY') == '1':
        return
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
        latest=next((e['after'] for e in reversed(saved) if e['event']=='settings'),{})
        s=Session(director.PRESET,latest.get('prompt',first.get('prompt','')),sid,saved)
        if reopen:(s.directory/'closed').unlink(missing_ok=True)
        sessions[sid]=s;s.task=asyncio.create_task(worker(s))
    if sessions[sid].closed:raise HTTPException(410,'通话已结束')
    if activity:sessions[sid].last_seen=time.monotonic()
    return sessions[sid]

def split_text(text, limit=18):
    result=[];buf=''
    for part in sentences(text):
        if buf and len(buf)+len(part)>limit:result.append(buf);buf=''
        buf+=part
    if buf:result.append(buf)
    return result

async def reply(s, message, verbatim=False):
    try:
        await lifecycle.ensure(s)
        if s.closed:return
        with s.trace.span('gpu_guard_reply'):snapshot=await guard.ensure()
        s.emit('gpu_guard',**snapshot)
        async with guard.lease:
            await _reply(s,message,verbatim)
    except asyncio.CancelledError:raise
    except Exception as e:
        s.done=True;s.emit('error',stage='gpu_guard',message=str(e))

async def _reply(s, message, verbatim=False):
    from .conversation import prepare
    revision=s.revision;s.done=False;trace=s.trace;start=time.perf_counter()
    trace.mark('reply_start',verbatim=verbatim)
    final=reservation=None

    async def enqueue(result, gate=None):
        if s.closed or s.revision!=revision:return
        s.playout.planning=None
        if not s.reply_parent:
            anchor=await s.playout.reserve(s,result)
            if anchor:await idle.set_anchor(s,anchor,None)
        if s.closed or s.revision!=revision:return
        s.directed_parts=result['parts'];s.shot_record=result['record']
        if gate is not None:
            s.shot_record=dict(s.shot_record, first_segment_final=gate)
        s.texts.append((revision,result['text']))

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
        result=await prepare(s,message,LLM,trace,verbatim,**options)
        if reservation:
            await reservation
            if not s.closed and revision==s.revision and director.load(s)['version']!=result['record']['version']:
                raise ValueError('Stale first segment after playout reservation')
        if s.closed or s.revision!=revision:
            s.emit('direction_discarded',reason='superseded_revision',discarded_revision=revision);return
        changing=result['record']['preset']!=s.cid
        if changing:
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
        s.emit('direction_or_reply_failed',reason=repr(e),instructions_not_rendered=True,automatic_retry=False)
        s.emit('error',stage='reply',message='本轮回复或导演指令未能生成，请再说一次。')
    finally:
        await discard_first()
        trace.add('llm_total',start,time.perf_counter(),verbatim=verbatim)
        if revision==s.revision:s.done=True;s.emit('generation_done')

@app.get('/api/director')
async def current_shot(sid:str|None=None):
    state=director.load(get_session(sid) if sid else None)
    from . import worldcam
    scope=worldcam.scope(state['preset'],state['fields'])
    preview=director.tail(state)
    if scope and not worldcam.trusted(preview,scope,engine.size()):
        preview=None
    return dict(preset=state['preset'],role_name=(state.get('guest') or {}).get('prompt_name'),version=state['version'],fields=state['fields'],
                shot_version=state['version'] if state['tail'] or scope else None,
                continuous_idle=handoff.mode()=='latent', scene_shot=director.staged(state['fields'],state['preset']),
                preview='/media/'+state['tail'] if preview else None)

@app.get('/api/characters')
def list_characters():return characters()

@app.get('/health')
@app.get('/api/health')
async def health():
    async with httpx.AsyncClient(timeout=3,trust_env=False,verify=False) as c:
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
                                  policy='all-scenes', world_camera=refresh.WORLD_CAMERA)
        result.update(session_timeout_s=lifecycle.TIMEOUT,
                      engine_keep_s=lifecycle.keep_seconds(),
                      active_sessions=sum(not s.closed for s in sessions.values()))
        result.update(release=os.getenv('H3_PORTABLE_VERSION','0.6.1')+'-portable' if os.getenv('H3_PORTABLE') == '1' else 'latent-20261214-live',handoff=mode,selftest=director.SELFTEST,
                      cross_chunk_continuity='raw_tail_anchor' if mode=='off' else mode)
        if handoff.DWD:
            result.update(dwd=True, continuity='single_pass', release='experimental-dwd')
            result['long_dialogue']['segment_frames']=result['long_dialogue'].pop('window_frames')
            result['reanchor'].update(mode='off', split=False)
        from . import providers
        provider_url,provider_model=providers.configuration(LLM)
        result['conversation']={'provider_url':provider_url,'model':provider_model,'mode':'structured_direction_with_identity_check',
            'language_mode':'director','language_targets':list(language.PROFILES),
            'ui_languages':sorted(set(language.LOCALES.values())),
            'first_timeout_s':35,'max_json_repairs':1,'failure_policy':'error_without_false_ack','render_retries':0}
        hdr={}
        if os.getenv('H3_LLM_KEY'):hdr['Authorization']='Bearer '+os.environ['H3_LLM_KEY']
        for name,url in [('tela',TELA+'/health'),('llm',LLM+'/models')]:
            try:
                client=providers.client(provider_url) if name=='llm' else c
                r=await client.get(url,headers=hdr if name=='llm' else None,timeout=3)
                r.raise_for_status();result[name]={'ok':True,'model':provider_model if name=='llm' else 'H3','base':LLM if name=='llm' else TELA}
                if name=='tela':
                    status=r.json()
                    try:
                        engine.check_profile(status)
                    except RuntimeError as exc:
                        result[name].update(ok=False, error=str(exc))
                        continue
                    result[name].update(ok=bool(status.get('ready')) and not status.get('residency',{}).get('degraded_reason'),
                                        version=status.get('version'))
            except Exception as e:
                if name=='tela' and lifecycle.LOCAL and not result['active_sessions'] and not lifecycle.ready:
                    result[name]={'ok':False,'sleeping':True,'base':TELA}
                else:result[name]={'error':str(e)}
        return result

@app.post('/api/sessions')
async def create_session(body:NewSession):
    if body.character!=director.PRESET:raise HTTPException(400,'新通话从爱因斯坦开始')
    if len([s for s in sessions.values() if not s.closed])>=64:raise HTTPException(429,'会话数量暂时较多，请稍后再试；已有通话不受影响')
    s=Session(director.PRESET,body.prompt);sessions[s.id]=s
    s.task=asyncio.create_task(worker(s))
    s.track(warm_engine(s))
    return await attach(s)


async def attach(s):
    # One snapshot boundary for both the transcript and SSE. Old close events
    # and already published video must never play on a newly attached page.
    shot=await current_shot(s.id)
    s.displayed=s.pinned_scene=None
    s.attachment=uuid.uuid4().hex
    lifecycle.log('attached',sid=s.id,status=200,cursor=len(s.events))
    return dict(id=s.id,revision=s.revision,attachment=s.attachment,cursor=len(s.events),engine_loading=lifecycle.loading_status(),
                reanchor=s.reanchor,redraw_pending=bool(s.redraw_pending),prompt=s.prompt,
                turns=published_history(s.events)[-2:],**shot,**s.language_state())


@app.post('/api/sessions/{sid}/resume')
async def resume_session(sid:str):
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
    if cold:s.track(warm_engine(s))
    return await attach(s)

@app.patch('/api/sessions/{sid}/settings')
async def patch_settings(sid:str, body:dict, attachment:str|None=None):
    # Session-only generation preferences must not cancel speech or restart the engine.
    mode = body.get('reanchor')
    if set(body) != {'reanchor'} or not isinstance(mode, str) or mode not in refresh.SCHEMES:
        raise HTTPException(422, 'Invalid reanchor setting')
    s = get_session(sid, activity=True)
    if attachment and attachment != s.attachment:
        raise HTTPException(409, '通话连接已更换')
    if mode != s.reanchor:
        s.reanchor = mode
        s.emit('reanchor_settings', reanchor=mode)
    return {'reanchor': s.reanchor}


@app.post('/api/sessions/{sid}/settings')
async def settings(sid:str,body:Settings):
    s=get_session(sid,activity=True)
    if body.character not in (None,s.cid):raise HTTPException(400,'请通过对话切换角色')
    if s.reply_task and not s.reply_task.done():s.reply_task.cancel()
    s.new_revision(s.cid,body.prompt)
    s.done=True
    return {'revision':s.revision}

@app.get('/api/engine')
def engine_status():
    return dict(engine.status(), engine_keep_s=lifecycle.KEEP_S if lifecycle.LOCAL else 0)

def restart_blocked():
    return any(not s.closed and (s.active_render or s.texts or getattr(s, 'preparing', False)
               or getattr(s, 'prepared', None) or (s.reply_task and not s.reply_task.done()))
               for s in sessions.values())


@app.get('/api/engine/generation')
async def generation_status():
    return dict(engine.generation_status(lifecycle.ready), restart_blocked=restart_blocked())


@app.get('/api/engine/loras')
def engine_loras(q:str='', offset:int=0, limit:int=40):
    try:
        return loras.search(q, max(0,offset), max(1,min(80,limit)), engine.load()['comfyui_path'])
    except ValueError as exc:
        raise HTTPException(422,str(exc)) from exc


async def save_options(body):
    try:
        cfg=engine.public_config(await asyncio.to_thread(engine.save,body))
    except (TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(422,str(exc)) from exc
    for session in sessions.values():
        if 'debug' in body: session.debug=cfg['debug']
        if 'anchor' in body: session.anchor=cfg['anchor']
    if 'debug' in body and not cfg['debug'].get('rtx_upscale'):
        from . import upscale
        upscale.release()
    return cfg


@app.post('/api/engine/config')
async def engine_config(body:dict):
    cfg=await save_options(body)
    if body.get('keep_warm_enabled') is False:
        try:
            await lifecycle.release(sessions, flush=True)
        except (RuntimeError, TimeoutError, OSError) as exc:
            raise HTTPException(503, str(exc)) from exc
    return {'config':cfg,'status':await asyncio.to_thread(engine.status)}

@app.post('/api/engine/restart')
async def engine_restart(body:dict|None=None):
    async with lifecycle.lock:
        # Restart terminates the current Tela process. Check before saving
        # or stopping it. New replies wait for this same lifecycle lock.
        if restart_blocked():
            raise HTTPException(409,'回复正在生成，请等生成结束或停止回复后再重启引擎。')
        cfg=await save_options(body) if body else engine.load()
        try:
            engine.check_decoder(cfg)
            if handoff.DWD:
                engine.args(cfg)  # Validate the adapter before stopping a working listener.
        except (RuntimeError,OSError,ValueError) as exc:
            raise HTTPException(503,str(exc)) from exc
        lifecycle.ready=False
        lifecycle.starting_at=time.monotonic()
        try:
            await asyncio.to_thread(lifecycle.stop_owned)
            lifecycle.child=None
            await asyncio.to_thread(engine.start,cfg)
        except (RuntimeError,TimeoutError,OSError,ValueError) as exc:
            raise HTTPException(503,str(exc)) from exc
        finally:
            lifecycle.starting_at=None
        lifecycle.ready=True
        return await asyncio.to_thread(engine.status)

@app.post('/api/engine/reset')
async def engine_reset():
    return await engine_config(engine.DEFAULTS)

@app.get('/api/sessions/{sid}/prompt')
def last_prompt(sid:str, sequence:int | None = None):
    s=get_session(sid)
    for event in reversed(s.events):
        if event['event']=='segment' and (sequence is None or event['sequence']==sequence):
            if 'director_prompt' in event:
                return event['director_prompt']
            break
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
    return {'applied':s.debug,'anchor':s.anchor,'reanchor':s.reanchor}

@app.post('/api/sessions/{sid}/debug')
async def debug_settings(sid:str,body:dict,request:Request):
    s=get_session(sid,activity=not request.headers.get('X-H3-Background'))
    if not request.headers.get('X-H3-Background'):
        options={}
        if 'anchor' in body:
            options['anchor']=body['anchor']
        if not body or body.get('replace_debug') or engine.DEBUG_KEYS.intersection(body):
            options['debug']={k:v for k,v in body.items() if k in engine.DEBUG_KEYS}
        await save_options(options)
        s.emit('debug_settings',anchor=s.anchor,debug=s.debug)
    return {'applied':s.debug,'anchor':s.anchor}

@app.post('/api/sessions/{sid}/redraw')
async def redraw(sid:str, attachment:str|None=None):
    s=get_session(sid,activity=True)
    if attachment and attachment!=s.attachment:
        raise HTTPException(409,'通话连接已更换')
    if not refresh.active(dict(_handoff=handoff.mode(),size=engine.size(),
                               steps=engine.generation_options(s.debug)['steps'])):
        return dict(queued=False)
    if not s.redraw_pending:
        s.redraw_pending=uuid.uuid4().hex
        # Invalidate only this call's idle lookahead, never its current speech.
        s.playout=Playout()
        s.emit('redraw_queued',after_sequence=s.sequence)
    return dict(queued=True)


@app.post('/api/sessions/{sid}/messages')
async def message(sid:str,body:Message):
    s=get_session(sid,activity=True)
    control=None if body.verbatim else language.intent(body.text)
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
    parent=idle.screen_tail(s,record,body.screen) if body.screen and handoff.mode()=='latent' else None
    previous_playout=s.playout
    rolling=previous_playout.matches(record['version'])
    carry=not parent and rolling
    s.new_revision(record['preset'] or s.cid,s.prompt,keep_playout=carry)
    revision=s.revision
    if parent:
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
        await idle.set_anchor(s,body.idle_anchor,body.idle_fallback)
    if s.revision!=revision or s.closed:return {'revision':s.revision,'superseded':True}
    s.idle_hold_until=0
    s.last_user,s.verbatim,s.request_at=body.text,body.verbatim,stamp()
    s.seed=body.seed
    s.emit('user',text=body.text,verbatim=body.verbatim)
    s.reply_task=asyncio.create_task(reply(s,body.text,body.verbatim))
    return {'revision':s.revision,**s.language_state()}

@app.post('/api/sessions/{sid}/played/{seq}')
async def played(sid:str,seq:int):
    s=get_session(sid,activity=True)
    if s.pending.pop(seq,None) is not None:
        s.displayed=f'speech:{seq}'
    s.pipeline_outstanding.discard(seq);s.pipeline_signal.set()
    return {'ok':True}

@app.post('/api/sessions/{sid}/telemetry')
async def telemetry(sid:str,request:Request):
    data=await request.json();s=get_session(sid,activity=request.headers.get('X-H3-Background')!='1')
    s.emit('browser',**{k:v for k,v in data.items() if k not in ('event','at','revision')})
    return {'ok':True}

@app.get('/api/sessions/{sid}/events')
async def events(sid:str,request:Request,after:int=0):
    s=get_session(sid)
    try:after=max(after,int(request.headers.get('last-event-id','0')))
    except ValueError:raise HTTPException(400,'Invalid event cursor')
    async def stream():
        cursor=after
        # Flush headers through proxies before the client's 8s open deadline.
        yield ': connected\n\n'
        while not await request.is_disconnected():
            s.signal.clear()
            while cursor<len(s.events):
                event=s.events[cursor];cursor+=1
                # Full diagnostics stay on disk. Do not saturate a mobile link with
                # frame arrays, profiling trees and repeated GPU health snapshots.
                allowed={'reanchor','language','session_closed','session','settings','reply_delta','transcript','segment','generating','generation_done','error','session_resumed','cancelled','direction'}
                if event['event']=='quality_diagnostic':
                    if not event.get('perf'):continue
                    event={k:event[k] for k in ('event','revision','sequence','perf')}
                elif event['event'] not in allowed:continue
                if event['event']=='direction':
                    # Only the UI category crosses SSE, never the model trace.
                    event={k:v for k,v in event.items() if k in ('event','at','revision','intent')}
                if event['event']=='segment':
                    keys={'event','at','revision','sequence','character','role_name','text','url','duration','frames','role','quality_policy','hold_visual','final_segment','segment_index','segment_count','estimated_s','quiet_lead_s','native_frames','outfit_only','shot_version','world_shot','scene_shot','idle_parent','perf'}
                    event={k:v for k,v in event.items() if k in keys}
                    event['url']=f'/api/sessions/{sid}/segments/{event["sequence"]}.mp4?revision={event["revision"]}'
                yield 'id: '+str(cursor)+'\ndata: '+json.dumps(event,ensure_ascii=False,separators=(',',':'))+'\n\n'
            if s.closed:return
            try:await asyncio.wait_for(s.signal.wait(),10)
            except asyncio.TimeoutError:yield ': keepalive\n\n'
    return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})

# Pace only opted-in long speech on the bandwidth-limited public relay.
# The deadline is shared by media GETs in this single event loop. No lock
# is held across a yield and idle time cannot accumulate burst credits.
_relay_next = 0.0

async def relay_chunks(data):
    global _relay_next
    for start in range(0, len(data), 5000):
        chunk = data[start:start+5000]
        now = time.perf_counter()
        slot = max(now - .005, _relay_next)
        _relay_next = slot + len(chunk) * .048 / 5000
        if slot > now:
            await asyncio.sleep(slot - now)
        yield chunk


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
    while not (path.exists() and any(e['event']=='segment' and e.get('sequence')==seq and e.get('revision')==revision for e in s.events)):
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
        if s.closed or revision!=s.revision:raise HTTPException(409,'本段已被新的对话替代')
        timing+=f', remux;dur={(time.perf_counter()-approved)*1000:.1f}'
        response=fragment_response(data,request,timing)
        if (request.query_params.get('pace')=='1' and response.status_code in (200,206)
                and request.headers.get('host','').endswith(':8444')
                and request.headers.get('x-forwarded-proto')=='https'):
            return StreamingResponse(relay_chunks(response.body),status_code=response.status_code,
                                     headers=dict(response.headers))
        return response
    return FileResponse(path,media_type='video/mp4',headers={'Cache-Control':'private, max-age=3600','Server-Timing':timing})

@app.get('/api/sessions/{sid}')
async def snapshot(sid:str,lite:int=1):
    s=get_session(sid)
    drained=s.done and not s.texts and not s.prepared and not s.preparing and not s.active_render
    if lite:
        return {'engine_loading':lifecycle.loading_status(), 'restart_blocked':restart_blocked(),
                'id':sid,'character':s.cid,'role_name':s.role_name,'revision':s.revision,**s.language_state(),
                'drained':drained,'active_render':s.active_render,'pending':len(s.pending)}
    return {'id':sid,'character':s.cid,'role_name':s.role_name,'revision':s.revision,**s.language_state(),'events':s.events,'pending':list(s.pending.values()),'text_done':s.done,'text_queue':len(s.texts),'prepared':len(s.prepared),'rendering':s.active_render,'drained':drained}

@app.post('/api/sessions/{sid}/cancel')
async def cancel(sid:str,request:Request):
    body=await request.json()
    s=get_session(sid,activity=True)
    if body.get('revision',s.revision)!=s.revision:return {'revision':s.revision,'superseded':True}
    if s.reply_task and not s.reply_task.done():s.reply_task.cancel()
    s.new_revision(s.cid,s.prompt);s.done=True
    s.emit('cancelled',reason='client stopped waiting; newer utterance may proceed')
    return {'revision':s.revision}

async def close_session(sid, reason):
    s=sessions.get(sid)
    if not s or s.closed:return {'ok':True}
    s.closed=True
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
    await lifecycle.release(sessions)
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
    return {key:{k:v for k,v in value.items() if k in keys} for key,value in data.items() if value.get('character') in director.CATALOG and value.get('kind')!='ack' and not key.endswith('/ack')}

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
    if asset not in {'app.css', 'app.js', 'settings.js', 'perf-panel.js', 'perf-panel.css', 'connection.js', 'embedded-browser.js', 'i18n.js',
                     'media-unlock.mp4', 'pcm-worklet.js', 'player.js', 'speech-stream.js'}:
        raise HTTPException(404)
    return FileResponse(ROOT/'static'/asset)

@app.get('/characters/characters.json')
def public_catalog():
    return characters()

app.mount('/characters/motion', StaticFiles(directory=ROOT/'characters/motion'), name='motion')
app.mount('/media',StaticFiles(directory=RUN),name='media')

@app.get('/v2/')
def index_v2():
    return FileResponse(ROOT/'static/v2.html', headers={
        'Permissions-Policy': 'camera=()', 'Cache-Control': 'no-store, must-revalidate', 'Pragma': 'no-cache'})

@app.get('/')
def index():
    return FileResponse(ROOT/'static/index.html',headers={'Permissions-Policy':'camera=()', 'Cache-Control':'no-store, must-revalidate','Pragma':'no-cache'})


from .voice import install as install_voice
install_voice(app,get_session,message,Message)

idle.install(app,get_session,character,sessions,gpu_lock,TELA)

