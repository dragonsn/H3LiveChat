"""Low priority, cancellable H3 beat cache. Cache identity includes its predecessor.

Never treat DELETE acknowledgement as proof that a GPU kernel has stopped:
the dialogue renderer still waits for Tela health to become idle.
"""
import asyncio,hashlib,json,time,os,tempfile
from pathlib import Path
import cv2,httpx
from fastapi import HTTPException,Request
from fastapi.responses import Response
from . import engine,latent,media,director,lifecycle,postprocess
from .gpu_guard import guard, nvml_sample
from . import worldcam,refresh,h3_prompt
from .orientation import orient_prompt

ROOT=Path(__file__).resolve().parents[1]
CACHE=ROOT/'runtime/einstein-idle';CACHE.mkdir(parents=True,exist_ok=True)
IDLE_POLICY = 'composition-v4'
epoch=0
active=False
api_idle_runner=render_ahead=None

async def wait_for_reply_plan(s, flow, parent, kind):
 # A new idle job cannot yield immediately after DELETE. When the selected
 # parent covers even the long reply budget in Playout.reserve, keep the
 # GPU free until the director returns or another idle clip is needed.
 if kind!='latent' or not postprocess.enabled() or not flow:return False
 waited=False
 while (not s.closed and s.playout is flow and flow.planning==s.revision
        and flow.ready and flow.ready[-1][0]==parent):
  surplus=flow.ready[-1][1]-time.monotonic()-5.68
  if surplus<=0:break
  if not waited:
   log('idle_wait_for_plan',parent=parent,lead_s=round(surplus+5.68,3))
   waited=True
  await asyncio.sleep(min(.05,surplus))
 return waited


def cache_policy(payload):
    # A v1 key stays compatible with existing plain requests.
    return IDLE_POLICY.encode() + (b':prompt-v2' if h3_prompt.structured(payload.get('prompt', '')) else b'')


def latent_key(version, source, payload):
    # The digest already identifies the native bytes. Keep the on-disk key
    # identical whether we read those bytes from memory or the saved sidecar.
    spec = {k: v for k, v in payload.items() if k != '_candidate'}
    key = hashlib.sha256(cache_policy(payload) + b'h3-context-v3' + json.dumps(
        [version, source, spec], sort_keys=True).encode()).hexdigest()[:24]
    if payload['_handoff'] == 'latent' and postprocess.enabled():
        key = hashlib.sha256(postprocess.VERSION + key.encode()).hexdigest()[:24]
    return key


class IdleAhead:
    """One private render. Only the published parent's playout may join it."""
    def __init__(self, s, record, source, first, payload, result, speech):
        self.s, self.flow = s, s.playout
        self.record, self.first = record, first
        self.source, self.speech = source, speech
        self.revision, self.ticket = s.revision, epoch
        self.owner = self.flow.pending
        self.data = result['tail_bytes']
        self.link = refresh.successor(payload, first, self.data)
        self.adopted = False
        self.stage = self.key = None
        self.start = time.perf_counter()
        self.task = s.track(self.render())

    def stale(self):
        s, flow = self.s, self.flow
        if (s.closed or epoch != self.ticket or s.revision != self.revision
                or s.playout is not flow or s.cid != self.record['preset']
                or flow.captures or flow.planning is not None or s.redraw_pending
                or s.texts or getattr(s, 'idle_hold_until', 0) > time.time()
                or flow.pending is not self.owner
                or (self.owner and not self.owner.done() and flow.preempt is self.owner)):
            return True
        version = self.record['version']
        record = director.load(s)
        if self.speech and not self.adopted and record['version'] == version - 1:
            return False
        return any(record.get(k) != self.record.get(k) for k in ('version', 'preset', 'tail', 'fields'))

    async def render(self):
        from . import handoff
        s = self.s
        try:
            _, _, p = idle_request(self.record, self.record.get('guest') or director.CATALOG[s.cid],
                                   self.first, 'breathe', debug=s.debug)
            handoff.candidate(p, self.first, self.data)
            if refresh.active(p):
                await asyncio.to_thread(refresh.plan, s, p, pending=self.link,
                                        scope=refresh.motion_scope(s.cid, self.record['fields']))
            window = handoff.FIRST_WINDOW if self.speech else handoff.CONTINUOUS_WINDOW
            p['frames'], p['_publish_frames'], p['_publish_fps'] = window
            self.key = latent_key(self.record['version'], self.source, p)
            self.payload = p
            return await render_ahead(self, p)
        except (media.Superseded, asyncio.CancelledError):
            log('idle_yielded', id=self.key, parent=self.source, prefetched=True,
                elapsed_s=time.perf_counter() - self.start)
            return None
        except Exception as exc:
            log('idle_failed', id=self.key, parent=self.source, prefetched=True, error=str(exc))
            return None

    def cleanup(self, task):
        if self.stage:
            self.stage.cleanup()
            self.stage = None

    def cancel(self):
        self.task.cancel()
        self.task.add_done_callback(self.cleanup)

    async def discard(self):
        if self.task.done():
            # No suspension between returning an idle item and playout adoption.
            self.cleanup(self.task)
            return
        self.cancel()
        await asyncio.gather(self.task, return_exceptions=True)

    def adopt(self, lead):
        async def consume(s, body, flow):
            try:
                if self.stale():
                    return Response(status_code=204)
                if self.stage:
                    flow.rendering(self.payload, self.source, started=self.start)
                result = await self.task
                if result is None or self.stale():
                    return Response(status_code=204)
                return await api_idle_runner(s, body, flow=flow, ahead=self)
            finally:
                await self.discard()
        body = dict(version=self.record['version'], parent=self.source, beat='breathe', lead=lead)
        self.adopted = True
        self.owner = self.flow.launch(self.s, body, consume)
        self.flow.warm = (self.source, body['version'], self.owner)
        # A hangup may cancel the consumer before its coroutine ever runs.
        self.owner.add_done_callback(lambda task: self.cancel() if task.cancelled() else None)


def prefetch(s, record, source, first, payload, result, duration, *, speech=False):
    flow = s.playout
    if (not flow.version or not render_ahead or os.getenv('H3_PUBLISH_OVERLAP','1') != '1'
            or payload.get('_handoff') != 'latent' or not result.get('tail_bytes')
            or flow.captures or flow.planning is not None or s.texts or s.closed
            or s.redraw_pending or s.anchor.get('enabled') or '_anchor' in payload
            or payload.get('_refresh', {}).get('n')
            or (not record['fields'].get('world') and director.lens.read(record['fields']).get('locked'))
            or getattr(s, 'idle_hold_until', 0) > time.time()):
        return
    now = time.monotonic()
    if speech:
        # The just rendered reply replaces the previous version's branch.
        if not flow.matches(record['version'] - 1) or (flow.pending and not flow.pending.done()):
            return
    else:
        if (flow.pending is not asyncio.current_task() or flow.preempt is flow.pending
                or flow.finish is flow.pending or not flow.matches(record['version'])
                or len(flow.ready) >= flow.ready.maxlen - 1
                or (flow.warm and not str(flow.parent).startswith('speech:'))):
            return
        # A client may still be playing an earlier confirmed clip.
        end = max(flow.deadline, flow.ready[-1][1] if flow.ready else now)
        duration += max(0., end - now)
    # Use the existing long-reply bridge budget. Never fill a covered queue.
    if duration >= 5.68:
        return
    return IdleAhead(s, record, source, first, payload, result, speech)


def after_speech(s, event):
 # Start as soon as the checked speech segment is published, overlapping
 # its network transfer and first decode. Only for opted-in visible clients.
 if not s.playout.version or not event['final_segment'] or not api_idle_runner:return
 parent='speech:'+str(event['sequence'])
 body=dict(version=event['shot_version'],parent=parent,beat='breathe',lead=event['duration'])
 task=s.playout.launch(s,body,api_idle_runner)
 s.playout.warm=(parent,body['version'],task)


def during_api(s):
 """Use only an actual API-wait window; never queue behind foreground work."""
 if api_idle_runner is None:return None
 return s.track(api_idle_runner(s,{'beat':'breathe','fallback':'breathe'},api_window=True))

def log(event,**data):
 from . import timeline
 timeline.append(CACHE/'events.jsonl',dict(event=event,at=time.time(),**data))

def interrupt(reason):
 global epoch
 epoch+=1
 log('idle_yield_requested',reason=reason,render_active=active,epoch=epoch)

def tail(video,dest):
 cap=cv2.VideoCapture(str(video));cap.set(cv2.CAP_PROP_POS_FRAMES,max(0,int(cap.get(cv2.CAP_PROP_FRAME_COUNT))-1))
 ok,frame=cap.read();cap.release()
 if not ok:raise ValueError('无法读取待机尾帧')
 frame=latent.fit_reference(frame,engine.resolution)
 media.write_png(dest,frame)

def cached(token, cid):
    if not isinstance(token, str) or len(token) != 24 or any(c not in '0123456789abcdef' for c in token):
        return None
    path = CACHE/cid/token
    try:
        item = json.loads(path.with_suffix('.json').read_bytes())
    except (OSError, ValueError):
        return None
    if (isinstance(item, dict) and item.get('idle_policy') == IDLE_POLICY
            and item.get('id') == token and item.get('character') == cid
            and item.get('url') == f'/media/einstein-idle/{cid}/{token}.mp4'
            and path.with_suffix('.mp4').is_file()):
        return item


def cached_parent(s, record, token):
    cid = record['preset'] or s.cid
    item = cached(token, cid)
    if (item and item.get('size') == engine.size() and item.get('version') == record['version']
            and item.get('shot_scope') == refresh.scope(cid, record['fields'])
            and item.get('session') == (s.id if record['version'] else None)
            and (CACHE/cid/(token+'.tail.png')).is_file()):
        return item


async def resolve_anchor(s,token=None,fallback=None):
 record=director.load(s)
 cid=record['preset'] or s.cid
 directory=CACHE/cid;directory.mkdir(exist_ok=True)
 version=record['version']
 parent=cached_parent(s,record,token)
 if parent:return directory/(token+'.tail.png'),parent,version
 first=director.tail(record)
 if first:return first,None,version
 if record.get('tail') or record['fields'].get('world'):return None,None,version
 kind=fallback if fallback in ('breathe','glance','settle','listen') else 'breathe'
 src=ROOT/'characters/motion'/cid/(kind+'.mp4')
 if not src.is_file():src=src.with_name('breathe.mp4')
 first=directory/('fallback-'+engine.size()+'-'+src.stem+'.png')
 if not first.exists():await asyncio.to_thread(tail,src,first)
 return first,None,version


def screen_tail(s, record, token):
 """Resolve only a displayed endpoint in this call, never an arbitrary path.
 The director may have committed more windows than the player has shown.
 This exception to the version check is for reply input only, never idle jobs.
 """
 scope=worldcam.scope(record['preset'],record['fields'])
 if not isinstance(token,str) or not token:return
 if not (scope or director.lens.read(record['fields']).get('locked') or director.staged(record['fields'],record['preset'])):return
 prior=None
 if token=='preview':
  path=director.tail(record)
  if not path:return
 elif token.startswith('speech:'):
  seq=token[7:]
  if not (seq.isascii() and seq.isdigit() and len(seq)<=10 and 0<int(seq)<=s.sequence):return
  path=s.directory/f'{int(seq):04d}.tail.png'
  if path!=director.tail(record) and token!=s.displayed:
   # A played ACK may be lost. Only a published segment in this call
   # can be picked explicitly, never a cancelled writer's leftover files.
   if not any(e['event']=='segment' and e.get('sequence')==int(seq) for e in reversed(s.events)):return
  if not scope and path!=director.tail(record):
   prior=next((e for e in reversed(s.events) if e['event']=='segment' and e.get('sequence')==int(seq)),{})
 else:
  item=cached(token,record['preset'])
  if (not item or item.get('id')!=token or item.get('session')!=s.id
      or item.get('character')!=record['preset'] or item.get('audible') is not False
      or not 0<item.get('version',0)<=record['version']):return
  if item.get('shot_scope')!=refresh.scope(record['preset'],record['fields']):return
  if item['version']!=record['version'] and token!=s.displayed:return
  path=CACHE/record['preset']/(token+'.tail.png')
  if not scope and item['version']!=record['version']:
   # The first input validated this idle before a newer reply committed.
   # A second input may still see it. Never use this to cross a set change.
   if s.pinned_scene!=(token,refresh.scope(record['preset'],record['fields'])):return
 if not path.is_file():return
 if scope:
  if worldcam.trusted(path,scope,engine.size()):return str(path)
  return
 # A prior non-world revision can lag publication, but may not cross a
 # cast, costume, set or world boundary. Never trust an old chat library loop.
 if prior is not None:
  old=prior.get('director_prompt',{}).get('state')
  if not old or prior.get('character')!=record['preset']:return
  if refresh.scope(record['preset'],old)!=refresh.scope(record['preset'],record['fields']):return
 try:
  marker=json.loads(path.with_suffix('.handoff').read_bytes())
 except (OSError,ValueError):return
 if (isinstance(marker,dict) and not marker.get('world_scope')
     and marker.get('kind')=='latent' and marker.get('size')==engine.size()):
  return str(path)


async def set_anchor(s,token,fallback):
 revision=s.revision
 first,parent,version=await resolve_anchor(s,token,fallback)
 if s.revision==revision and director.load(s)['version']==version:
  s.idle_anchor=str(first) if first else None
  s.anchor_version=version


def world_idle_prompt(fields, character):
    return director.screen_direction(dict(fields=fields), character, continuing=True, idle=True)


def idle_cue(record, character, requested_beat):
    """Construct the same visual instructions for rendering and cache validation."""
    fields = director.lens.settled(record['fields'])
    continuing = bool(record.get('tail'))
    if fields.get('world'):
        scene = director.screen_direction(dict(fields=fields), character, continuing=continuing, idle=True)
        return 'breathe', False, 'none', scene
    action = fields.get('active_action')
    subject = 'character' if character.get('h3_subject') == 'character' else 'person'
    if continuing or action:
        beat, audible, audio = 'breathe', False, 'none'
        if action:
            visual = ''
        elif subject == 'character':
            visual = 'Subtle natural movement. Maintain the same form and remain silent.'
        else:
            visual = 'Quiet breathing, soft natural blinks, relaxed closed lips.'
    else:
        beats = json.loads((ROOT/'characters/idle-beats.json').read_text('utf-8'))[character['id']]
        initial = next((b for b in beats if b['id'] == requested_beat), None)
        if not initial:
            raise HTTPException(400, '未知待机节拍')
        beat, audible, audio = initial['id'], initial['audible'], 'generate'
        visual = director.performance(initial['visual'])
        if not audible:
            visual += ' Listen silently with relaxed closed lips.'
    prompt = director.screen_direction(dict(fields=fields, action=visual), character, continuing=continuing,
                                       idle=True, subject=f'The {subject} in <Picture 1>.')
    return beat, audible, audio, prompt


def idle_request(record, character, first, requested_beat, *, debug=None):
    """Rebuild from the committed state, without one-shot actions or camera paths."""
    beat, audible, audio, prompt = idle_cue(record, character, requested_beat)
    payload = {
        'prompt': prompt,
        'refs': [str(first)], 'first_frame': str(first), 'audio': audio,
        'size': engine.size(),
        'frames': 124, 'seed': int.from_bytes(os.urandom(4),'big') % 2147483647,
        **engine.generation_options(debug),
    }
    if record['fields'].get('world'):
        payload.pop('refs')
        payload.pop('first_frame')
    payload['prompt'] = orient_prompt(payload['prompt'], payload['size'])
    h3_prompt.compose(payload, [{}], debug)
    return beat, audible, engine.resolve_spark(payload)


def speech_parent(record, token):
    if not isinstance(token, str) or not token.startswith('speech:') or not record.get('tail'):
        return False
    seq = Path(record['tail']).name.partition('.')[0]
    return seq.isascii() and seq.isdigit() and token == f'speech:{int(seq)}'


def published_child(s, record, parent):
 # A new render chooses a random seed. Look up the actual published IDs
 # in this session's bounded playout queue before building any new request.
 from . import handoff
 cid=record['preset']
 if not parent or not s.playout.matches(record['version']):return
 if s.closed or cid!=s.cid or getattr(s,'redraw_pending',None):return
 scope=worldcam.scope(cid,record['fields'])
 for token,_ in reversed(s.playout.ready):
  try:
   item=cached(token,cid)
   if not item or token==parent or item.get('parent')!=parent or item.get('id')!=token:continue
   if (item.get('kind')!='h3idle' or item.get('audible') is not False
       or item.get('session')!=s.id or item.get('character')!=cid
       or item.get('version')!=record['version'] or item.get('size')!=engine.size()):continue
   if item.get('shot_scope')!=refresh.scope(cid,record['fields']):continue
   if item.get('handoff')!='latent' or item.get('url')!=f'/media/einstein-idle/{cid}/{token}.mp4':continue
   png=CACHE/cid/(token+'.tail.png')
   if not png.is_file() or not png.with_suffix('.handoff').is_file():continue
   context=handoff.context_path(png,'latent')
   if not context.is_file() or (postprocess.enabled() and not context.with_suffix('.soft.npz').is_file()):continue
   marker=json.loads(png.with_suffix('.handoff').read_bytes())
   if marker.get('kind')!='latent' or marker.get('size')!=engine.size() or marker.get('world_scope')!=scope:continue
   if scope and not worldcam.trusted(png,scope,engine.size()):continue
   payload=json.loads((CACHE/cid/(token+'.request.json')).read_bytes())
   # This fast path bypasses latent_key. Never relabel an older prompt
   # with the active action from the current record.
   if payload.get('size')!=item['size']:continue
   if speech_parent(record,parent):
    first=director.tail(record)
   elif cached_parent(s,record,parent):
    first=CACHE/cid/(parent+'.tail.png')
   else:continue
   if not first or payload.get('_context')!=str(handoff.context_path(first,'latent')):continue
   if payload.get('_digest')!=json.loads(first.with_suffix('.handoff').read_bytes())['sha256']:continue
   actor=record.get('guest') or director.CATALOG[cid]
   expected=handoff.without_picture(idle_cue(record,actor,'breathe')[3],continuing=True)
   check=dict(prompt=orient_prompt(expected,item['size']),audio='none',frames=payload['frames'])
   h3_prompt.compose(check, [{}], getattr(s, 'debug', None))
   if payload['prompt']!=check['prompt']:continue
  except (OSError,ValueError,KeyError,AttributeError):
   continue
  info=director.prompt_info(payload,record['fields'],token,'continuation')
  return dict(item,director_prompt=info,scene_shot=director.staged(record['fields'],cid))


def install(app,get_session,character,sessions,gpu_lock,tela):
 global api_idle_runner,render_ahead
 async def render_ahead(candidate,payload):
  global active
  s=candidate.s
  def cancelled():
   return candidate.stale() or any(not x.closed and (
       (x.active_render and not (x is s and candidate.speech and not candidate.adopted))
       or x.texts or (x.reply_task and not x.reply_task.done())
       or getattr(x,'idle_hold_until',0)>time.time()) for x in sessions.values())
  if gpu_lock.locked() or cancelled():raise media.Superseded()
  async with gpu_lock:
   await guard.ensure()
   if cancelled():raise media.Superseded()
   cache=ROOT/'handoff-cache'
   cache.mkdir(exist_ok=True)
   candidate.stage=tempfile.TemporaryDirectory(prefix='idle-',dir=cache)
   candidate.raw=Path(candidate.stage.name)/'candidate.raw.mp4'
   candidate.start=time.perf_counter()
   log('idle_render_start',id=candidate.key,parent=candidate.source,prefetched=True,seed=payload['seed'],
       character=s.cid,beat='breathe',audio=payload['audio'])
   # The previous sample includes our own parent. Tela health in media.render
   # still gates POST, and the low-priority job yields at every poll.
   active=True
   try:
    result=await media.render(tela,payload,candidate.raw,cancelled=cancelled,priority='idle',session_id=s.id)
   finally:
    active=False
   payload.pop('_candidate',None)
   if cancelled():raise media.Superseded()
   return result

 @app.post('/api/sessions/{sid}/idle/activity')
 async def activity(sid:str,request:Request):
  body=await request.json();s=get_session(sid,activity=request.headers.get('X-H3-Background')!='1')
  if body.get('interrupt') and body.get('revision',s.revision)==s.revision:
   if request.headers.get('X-H3-Background')=='1' and s.playout.version:
    # The client discarded this branch (hidden page, stale download,
    # settings). It is not a new utterance and needs no 15 s input hold.
    from .playout import Playout
    captures=s.playout.captures
    s.playout=Playout()
    s.playout.captures=captures
   else:
    interrupt('browser_input');s.idle_hold_until=time.time()+15
  if body.get('revision',s.revision)==s.revision and not s.active_render and not s.texts:
   s.playout.confirm(body.get('anchor'),body.get('remaining'))
   await set_anchor(s,body.get('anchor'),body.get('fallback'))
   if isinstance(body.get('anchor'),str) and body.get('revision',s.revision)==s.revision:
    s.displayed=body['anchor']
  return {'ok':True}

 @app.post('/api/sessions/{sid}/idle/next')
 async def next_idle(sid:str,request:Request):
  body=await request.json()
  s=get_session(sid,activity=request.headers.get('X-H3-Background')!='1')
  from . import handoff
  record=director.load(s) if body.get('continuous') is True else None
  continuous=(record and record.get('tail') and record['version']
              and body.get('version')==record['version'] and handoff.mode()=='latent')
  if continuous:
   item=published_child(s,record,body.get('parent'))
   if item:
    if s.playout.warm and s.playout.warm[:2]==(item['parent'],item['version']):s.playout.warm=None
    log('idle_published_hit',id=item['id'],parent=item['parent'],version=item['version'])
    return item
  # A cache miss during input must not even launch a task. This also
  # covers a browser that enters capture before the VAD notification.
  if (body.get('cache_only') or s.playout.captures or s.active_render or s.texts
      or (s.reply_task and not s.reply_task.done())):
   return Response(status_code=204)
  if continuous:
   warm=s.playout.warm
   if warm and warm[:2]==(body.get('parent'),record['version']):
    s.playout.warm=None
    task=warm[2]
   else:
    task=s.playout.launch(s,body,generate)
  else:
   task=s.track(generate(s,body))
  try:return await task
  except asyncio.CancelledError:
   if s.closed:return Response(status_code=204)
   raise

 async def generate(s,body,api_window=False,flow=None,ahead=None):
  global active
  await lifecycle.ensure(s)
  if s.closed:return Response(status_code=204)
  record=director.load(s)
  cid=record['preset'] or s.cid
  revision=s.revision;ticket=epoch;redraw=getattr(s,'redraw_pending',None)
  if body.get('version',record['version'])!=record['version']:return Response(status_code=204)
  directory=CACHE/cid
  first,parent,latest_seq=await resolve_anchor(s,body.get('parent'),body.get('fallback'))
  world_scope=worldcam.scope(cid,record['fields'])
  if world_scope and (not worldcam.trusted(first,world_scope,engine.size()) or (parent and parent.get('session')!=s.id)):
   first=None
  plate=None if world_scope else first
  soften=None
  from . import handoff
  kind=handoff.mode()
  use_context=kind!='off'
  if not world_scope and not use_context and os.getenv('H3_IDLE_SOFTEN')=='1' and parent and latest_seq==record['version']:
   from . import idle_soften
   # Compare the effective idle description, including any held motion.
   _,_,preview=idle_request(record,record.get('guest') or character(cid),first,body.get('beat'),debug=s.debug)
   try:
    first,soften=await asyncio.to_thread(idle_soften.prepare,first,parent,record,preview,cached)
   except (OSError,ValueError,cv2.error) as exc:
    log('idle_soften_failed',parent=parent['id'],error=str(exc))
    return Response(status_code=204)
   if ticket!=epoch or s.closed or s.revision!=revision or director.load(s)['version']!=latest_seq:
    return Response(status_code=204)
   log('idle_soften',character=cid,version=latest_seq,parent=parent['id'],**soften)
  if latest_seq!=record['version']:return Response(status_code=204)
  source=parent['id'] if parent else body.get('parent')
  if source and not parent and not speech_parent(record,source):return Response(status_code=204)
  if record.get('tail') and not first:return Response(status_code=204)
  continuing=bool(record.get('tail'))
  beat,audible,payload=idle_request(record,record.get('guest') or character(cid),first,body.get('beat'),debug=s.debug)
  if use_context:
   try:
    # A successor always consumes its playback parent's own tail.
    continuity=await asyncio.to_thread(handoff.condition,payload,first,kind)
    if parent and continuity=='bootstrap':return Response(status_code=204)
   except (OSError,ValueError,KeyError) as exc:
    log('handoff_failed',parent=source,error=str(exc))
    return Response(status_code=204)
   handoff.plan_anchor(s,payload,idle=True)
   if refresh.active(payload):
    await asyncio.to_thread(refresh.plan,s,payload,
        scope=refresh.motion_scope(cid,record['fields']))
   if continuity!='bootstrap':plate=None
   if kind=='latent' and not audible and payload['audio']=='none':
    # Apply only here. A wordless director turn still uses dialogue timing.
    window=handoff.IDLE_WINDOW
    if flow and continuity=='latent':
     window=handoff.FIRST_WINDOW if str(source).startswith('speech:') else handoff.CONTINUOUS_WINDOW
    payload['frames'],payload['_publish_frames'],payload['_publish_fps']=window
  if ahead:
   # Rebuild from the committed marker, scope, anchor and refresh lineage.
   # A different parent or dependency invalidates even a completed render.
   payload['seed']=ahead.payload['seed']
   if ahead.stale() or first!=ahead.first or payload!=ahead.payload or latent_key(latest_seq,source,payload)!=ahead.key:
    log('idle_yielded',id=ahead.key,parent=source,prefetched=True,reason='parent_changed')
    return Response(status_code=204)
  def with_prompt(item,job=None):
   handoff.remember_anchor(s,payload,directory/(item['id']+'.tail.png'))
   if use_context:
    refresh.commit(s,payload,directory/(item['id']+'.tail.png'),item.get('segment_index',1),job,idle=True)
   info=director.prompt_info(payload,record['fields'],item['id'],'continuation' if continuing else 'idle')
   return dict(item,director_prompt=info,scene_shot=director.staged(record['fields'],record['preset']))
  if use_context and '_digest' in payload:
   key=latent_key(latest_seq,source,payload)
  else:
   key=hashlib.sha256(cache_policy(payload)+b"tail-v6"+str(latest_seq).encode()+str(source).encode()+json.dumps(payload,sort_keys=True).encode()+(first.read_bytes() if first else s.id.encode())).hexdigest()[:24]
   if kind=='latent' and postprocess.enabled():
    key=hashlib.sha256(postprocess.VERSION+key.encode()).hexdigest()[:24]
  hit=cached(key,cid)
  if hit and (hit.get('session')!=(s.id if latest_seq else None) or hit.get('parent')!=source
              or hit.get('shot_scope')!=refresh.scope(cid,record['fields'])):hit=None
  if hit and use_context:
   png=directory/(key+'.tail.png')
   if not png.is_file() or not png.with_suffix('.handoff').is_file() or not handoff.context_path(png,kind).is_file():hit=None
   if hit and world_scope and not worldcam.trusted(png,world_scope,engine.size()):hit=None
   if hit and kind=='latent' and postprocess.enabled() and not handoff.context_path(png,kind).with_suffix('.soft.npz').is_file():hit=None
  if redraw!=getattr(s,'redraw_pending',None):return Response(status_code=204)
  if hit:log('idle_cache_hit',character=cid,beat=beat,id=key);return with_prompt(hit)
  owner=asyncio.current_task()
  def may_finish(x):
   return (api_window and x is s and getattr(s,'api_waiting',False)) or (
      flow is not None and x is s and flow is s.playout and
      (flow.finish is owner or flow.planning==s.revision or getattr(s,'api_waiting',False)))
  def stale():
   if flow is None:return s.revision!=revision
   return flow is not s.playout or not flow.matches(latest_seq) or flow.preempt is owner or flow.pending is not owner
  def busy():
   # An unacknowledged published clip (including a disconnected tab's)
   # has no GPU work left. Only pending inference takes priority here.
   return any(not x.closed and (x.active_render or x.texts or
     (x.pending and not continuing) or
     (x.reply_task and not x.reply_task.done() and not may_finish(x)) or
     (getattr(x,'idle_hold_until',0)>time.time() and not (x is s and api_window))) for x in sessions.values())
  def cancelled():return (ahead and ahead.stale()) or director.load(s)["version"]!=latest_seq or ticket!=epoch or redraw!=getattr(s,'redraw_pending',None) or s.closed or stale() or busy() or (api_window and not getattr(s,'api_waiting',False))
  if not ahead:
   if gpu_lock.locked() or busy():return Response(status_code=204)
   if await wait_for_reply_plan(s,flow,source,kind):
    if s.closed or gpu_lock.locked() or busy() or stale():return Response(status_code=204)
   async with httpx.AsyncClient(trust_env=False,timeout=2,verify=False) as client:
    health=(await client.get(tela+'/health')).json()
   if health.get('jobs_in_progress') or health.get('jobs_queued') or not health.get('ready'):return Response(status_code=204)
   try:
    for attempt in range(5 if flow else 1):
     if cancelled() or gpu_lock.locked():return Response(status_code=204)
     usage=await nvml_sample("usage")
     if usage is None:
      usage=int((await media.command(['nvidia-smi','--query-gpu=utilization.gpu','--format=csv,noheader,nounits','-i','0'])).decode().strip())
     if usage<=10:break
     if flow:await asyncio.sleep(.045)
    if usage>10:log('idle_deferred_gpu_busy',utilization=usage);return Response(status_code=204)
   except Exception:log('idle_deferred_gpu_unmeasured');return Response(status_code=204)
  start=ahead.start if ahead else time.perf_counter()
  epoch_start=time.time()-(time.perf_counter()-start)
  successor=None
  try:
   if ahead:
    if cancelled():raise media.Superseded()
    result=ahead.task.result()
    ahead.raw.replace(directory/(key+'.raw.mp4'))
    submitted=ahead.raw.with_suffix('.submitted.json')
    if submitted.exists():submitted.replace(directory/(key+'.raw.submitted.json'))
   else:
    if gpu_lock.locked() or cancelled():return Response(status_code=204)
    async with gpu_lock:
     if cancelled():return Response(status_code=204)
     if flow:flow.rendering(payload,source)
     await guard.ensure();active=True
     log('idle_render_start',id=key,character=cid,beat=beat,parent=source or 'fallback',audio=payload['audio'],seed=payload['seed'],vram_free_mb=health.get('vram_free_mb'))
     try:
      result=await media.render(tela,payload,directory/(key+'.raw.mp4'),cancelled=cancelled,priority='idle',session_id=s.id)
     finally:
      active=False
   if cancelled():raise media.Superseded()
   frames,skip=handoff.publication(payload)
   fps=payload.get('_publish_fps',media.FPS)
   if flow and use_context and not audible and continuity=='latent' and payload['audio']=='none':
    successor=prefetch(s,record,key,directory/(key+'.tail.png'),payload,result,frames/fps)
   post=postprocess.paths(payload,directory/(key+'.tail.png'))
   publication=await asyncio.to_thread(media.publish_video,directory/(key+'.raw.mp4'),directory/(key+'.mp4'),
                           target=frames if skip or '_publish_fps' in payload else None,skip=skip,plate=plate,fps=fps,post=post,crf=payload['crf'])
   # Never condition a successor on the corrected display pixels.
   await asyncio.to_thread(tail,directory/(key+('.raw.mp4' if post else '.mp4')),directory/(key+'.tail.png'))
   if use_context:
    await asyncio.to_thread(handoff.save,directory/(key+'.tail.png'),kind,directory/(key+'.raw.mp4'),result,payload['size'],None,world_scope)
   if cancelled():raise media.Superseded()
   item=dict(id=key,idle_policy=IDLE_POLICY,shot_scope=refresh.scope(cid,record['fields']),
     size=payload['size'],kind='h3idle',beat=beat,character=cid,version=latest_seq,
     session=s.id if latest_seq else None,parent=source,segment_index=(parent.get('segment_index',0)+1 if parent else 1),
     url=f'/media/einstein-idle/{cid}/{key}.mp4',seed=payload['seed'],duration=frames/fps,frames=frames,audible=audible,volume=.12 if audible else 0,render_s=time.perf_counter()-start)
   if '_publish_fps' in payload:item.update(fps=fps,native_frames=payload['frames'],skip_frames=skip)
   if skip:item.update(native_frames=payload['frames'],skip_frames=skip,prefix_steps=handoff.PREFIX_STEPS)
   if use_context:item.update(handoff=kind,continuity=continuity)
   if 'crf' in publication:item['crf']=publication['crf']
   if post and 'postprocess' in publication:item['postprocess']=publication['postprocess']
   if soften and soften['applied']:item['idle_soften']=soften
   (directory/(key+'.json')).write_text(json.dumps(item,ensure_ascii=False),'utf-8')
   (directory/(key+'.request.json')).write_text(json.dumps(handoff.request_log(payload),ensure_ascii=False),'utf-8')
   log('idle_render_done',**item,attention=result.get('job',{}).get('tela',{}).get('attention'),health_before=result['health_before'],health_after=result['health_after'])
   ready=with_prompt(item,result['job'].get('id'))
   if successor:
    ready['_successor']=successor
    successor=None
   return ready
  except media.Superseded:
   log('idle_yielded',id=key,elapsed_s=time.perf_counter()-start);return Response(status_code=204)
  except Exception as e:
   log('idle_failed',id=key,error=str(e));return Response(status_code=204)
  finally:
   if successor:await successor.discard()
   from . import timeline
   timeline.emit('idle_candidate',epoch_start,time.time(),'gpu',session=s.id,revision=revision,api_window=api_window,measurement='host attempt envelope; may include queue/cancel; not GPU kernel time')
 api_idle_runner=generate
