"""Low priority, cancellable H3 beat cache. Cache identity includes its predecessor.

Never treat DELETE acknowledgement as proof that a GPU kernel has stopped:
the dialogue renderer still waits for Tela health to become idle.
"""
import asyncio,hashlib,json,time,os,tempfile
from functools import lru_cache
import re
import secrets
import stat
from pathlib import Path
import cv2,httpx
from fastapi import HTTPException,Request
from fastapi.responses import Response
from . import accounts,engine,latent,media,director,lifecycle,postprocess
from .gpu_guard import guard, nvml_sample
from . import worldcam,refresh,h3_prompt,pipeline,temp_character,clip_refresh,visuals
from .playout import LONG_REPLY_SECONDS
from . import game_player, orientation
from .orientation import orient_prompt

ROOT=Path(__file__).resolve().parents[1]
CACHE=ROOT/'runtime/einstein-idle';CACHE.mkdir(parents=True,exist_ok=True)


def manual_refresh(s):
    return (getattr(s, 'performance_mode', None) == 'dialogue' and
            (getattr(s, 'refreshing_idle', False) or getattr(s, 'display_redraw', None)))


def enabled(s):
    # Game already has an autonomous successor on the native worker. A
    # competing idle child can hold a playback credit that nobody will report.
    return (getattr(s, 'performance_mode', None) not in ('director', 'game') and not getattr(s, 'command_hold', False)
            and not getattr(s, 'deciding', False) and getattr(s, 'cid', None) != director.cast.VACANT)


def idle_policy(reference):
    family = 'ref2va' if reference else 'fl2va'
    if reference and os.getenv('H3_REFMOD') == '1':
        family = 'refmod'
    return f'composition-v9-quiet-{family}'


IDLE_POLICY = idle_policy(engine.REF2VA)
IDLE_MOUTH = ('Close the lips immediately at the start and keep the mouth closed and still for the entire clip. '
              'Lips are gently together, jaw still, with no talking motion: no lip movement, no lip sync, '
              'no mouthing words, no silent speech, no speaking.')
epoch=0
active=False
api_idle_runner=render_ahead=None

async def wait_for_input(s, flow, parent, kind, payload):
 # On this engine an acknowledged DELETE can still leave the GPU occupied
 # for a whole window. Only defer a third request behind two published
 # silent clips. Never hold the GPU lock or delay either necessary child.
 if (not flow or kind!='latent' or os.getenv('H3_IDLE_INPUT_GRACE','1')!='1'
     or not flow.deadline or flow.parent!=parent or len(flow.ready)<2):
  return False
 reserve=flow.idle_reserve(payload)
 if reserve is None:return False
 task=asyncio.current_task()
 revision=s.revision
 until=time.monotonic()+2
 waited=False
 while (not s.closed and s.playout is flow and s.revision==revision
        and flow.pending is task and flow.preempt is not task and flow.planning is None
        and not flow.captures and len(flow.ready)>=2 and flow.ready[-1][0]==parent):
  now=time.monotonic()
  # Respect both the latest playback confirmation and the server's actual
  # publication clock. A stale client estimate alone cannot add a wait.
  lead=min(flow.deadline,flow.ready[-1][1])-now
  left=min(until-now,lead-reserve)
  if left<=0 or flow.ready[-2][1]<=now:break
  if not waited:
   log('idle_wait_for_input',parent=parent,lead_s=round(lead,3),limit_s=round(left,3),reserve_s=round(reserve,3))
   waited=True
  await asyncio.sleep(min(.02,left))
 return waited

async def wait_for_reply_plan(s, flow, parent, kind):
 # A new idle job cannot yield immediately after DELETE. When the selected
 # parent covers even the long reply budget in Playout.reserve, keep the
 # GPU free until the director returns or another idle clip is needed.
 if kind!='latent' or not postprocess.enabled() or not flow:return False
 waited=False
 while (not s.closed and s.playout is flow and flow.planning==s.revision
        and flow.ready and flow.ready[-1][0]==parent):
  surplus=flow.ready[-1][1]-time.monotonic()-LONG_REPLY_SECONDS
  if surplus<=0:break
  if not waited:
   log('idle_wait_for_plan',parent=parent,lead_s=round(surplus+LONG_REPLY_SECONDS,3))
   waited=True
  await asyncio.sleep(min(.05,surplus))
 return waited


def cache_policy(payload, beat=None):
    # Motion identity survives crop projection even if two visual cues coincide.
    policy = IDLE_POLICY.encode() + (b':prompt-v2' if h3_prompt.structured(payload.get('prompt', '')) else b'')
    if engine.REF2VA and os.getenv('H3_REFMOD') == '1':
        from . import character_pack, refmod
        pack = character_pack.check_references(payload)
        if pack and not isinstance(pack, character_pack.CastReferences):
            policy += (refmod.select(payload, pack) or 'raw').encode()
    return policy + (b':beat:' + beat.encode() if beat else b'')


def latent_key(version, source, payload, beat=None):
    # The digest already identifies the native bytes. Keep the on-disk key
    # identical whether we read those bytes from memory or the saved sidecar.
    spec = {k: v for k, v in payload.items() if k != '_candidate'}
    key = hashlib.sha256(cache_policy(payload,beat) + b'h3-context-v3' + json.dumps(
        [version, source, spec], sort_keys=True).encode()).hexdigest()[:24]
    if payload['_handoff'] == 'latent' and postprocess.enabled():
        key = hashlib.sha256(postprocess.VERSION + key.encode()).hexdigest()[:24]
    return key


class IdleAhead:
    """One private render. Only the published parent's playout may join it."""
    def __init__(self, s, record, source, first, payload, result, speech, beat):
        self.s, self.flow = s, s.playout
        self.record, self.first = record, first
        self.source, self.speech, self.beat = source, speech, beat
        self.revision, self.ticket = s.revision, epoch
        self.owner = self.flow.pending
        self.data = result['tail_bytes']
        self.reference = result.get('anchor_reference', getattr(s, 'anchor_refs', {}).get(payload.get('_context')))
        self.link = refresh.successor(payload, first, self.data)
        self.adopted = False
        self.stage = self.key = None
        self.start = time.perf_counter()
        self.task = s.track(self.render())

    def stale(self):
        s, flow = self.s, self.flow
        if (manual_refresh(s) or not enabled(s) or s.closed or epoch != self.ticket or s.revision != self.revision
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
            if not enabled(s):
                return None
            _, _, p = idle_request(self.record, self.record.get('guest') or director.active_catalog()[s.cid],
                                   self.first, self.beat, debug=s.debug)
            handoff.candidate(p, self.first, self.data)
            handoff.plan_anchor(s, p, idle=True, pending=self.reference)
            if refresh.active(p, s):
                await asyncio.to_thread(refresh.plan, s, p, pending=self.link,
                                        scope=refresh.motion_scope(s.cid, self.record['fields']))
            window = handoff.FIRST_WINDOW if self.speech else handoff.CONTINUOUS_WINDOW
            p['frames'], p['_publish_frames'], p['_publish_fps'] = window
            self.key = latent_key(self.record['version'], self.source, p, self.beat)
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
        from .playback_clock import ledger
        ledger(self.s).release('idle:'+str(self.key))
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
        body = dict(version=self.record['version'], parent=self.source, beat=self.beat, lead=lead)
        self.adopted = True
        self.owner = self.flow.launch(self.s, body, consume)
        self.flow.warm = (self.source, body['version'], self.owner)
        # A hangup may cancel the consumer before its coroutine ever runs.
        self.owner.add_done_callback(lambda task: self.cancel() if task.cancelled() else None)


def prefetch(s, record, source, first, payload, result, duration, *, speech=False, index=0):
    from .single_stream import serial
    if serial() or not enabled(s) or manual_refresh(s):
        return
    flow = s.playout
    if (not flow.version or not render_ahead or os.getenv('H3_PUBLISH_OVERLAP','1') != '1'
            or payload.get('_handoff') != 'latent' or not result.get('tail_bytes')
            or flow.captures or flow.planning is not None or s.texts or s.closed
            or (not speech and getattr(s,'refreshing_idle',False))
            or s.redraw_pending or payload.get('_refresh', {}).get('n') == 7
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
    if duration >= LONG_REPLY_SECONDS:
        return
    actor = record.get('guest') or director.active_catalog()[s.cid]
    beat = automatic_beat(record, actor, index)
    return IdleAhead(s, record, source, first, payload, result, speech, beat)


def after_speech(s, event):
 # Start as soon as the checked speech segment is published, overlapping
 # its network transfer and first decode. Only for opted-in visible clients.
 if not enabled(s) or not s.playout.version or not event['final_segment'] or not api_idle_runner:return
 parent='speech:'+str(event['sequence'])
 body=dict(version=event['shot_version'],parent=parent,beat='breathe',lead=event['duration'])
 task=s.playout.launch(s,body,api_idle_runner)
 s.playout.warm=(parent,body['version'],task)


def resume_redraw(s, parent, version, duration):
    """Warm one child for the browser to join after the manual job releases its slot."""
    from . import handoff
    flow = s.playout
    if (s.performance_mode != 'dialogue' or s.closed or not enabled(s) or manual_refresh(s)
            or not api_idle_runner or handoff.mode() != 'latent' or flow.captures or s.texts):
        return
    if version is None:
        # A display-only replay must never rewind a newer endpoint. Restore
        # only the exact prefetch that yielded, even if it has since exited.
        if not flow.pending or flow.preempt is not flow.pending or not flow.parent:
            return
        parent, version = flow.parent, flow.version
        duration = max(0., flow.deadline - time.monotonic())
        reason = 'resume_preempted'
    else:
        if flow.pending and not flow.pending.done() and flow.pending is not flow.preempt:
            return
        reason = 'redrawn_tail'
    body = dict(parent=parent, version=version, beat='auto', lead=duration)
    task = flow.launch(s, body, api_idle_runner)
    flow.warm = (parent, version, task)
    s.emit('redraw_continuation_scheduled', reason=reason, parent=parent, shot_version=version)


def during_api(s):
 """Use only an actual API-wait window; never queue behind foreground work."""
 if not enabled(s) or api_idle_runner is None:return None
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

def publish_beat(raw, final, image, *, post, native_tail=False, **options):
    # Reuse only the native, uncorrected frame. Plain publication has
    # historically handed off the encoded output and keeps that behavior.
    reuse = bool(post) and os.getenv('H3_REUSE_TAIL', '1') == '1'
    state = postprocess.with_tail(post, image) if reuse else post
    result = media.publish_video(raw, final, post=state, **options)
    if not reuse or result.get('postprocess', {}).get('raw_tail_ms') is None or not image.is_file():
        tail(raw if post or native_tail else final, image)
    return result


def cache_dir(cid):
    if cid == temp_character.ID:
        return CACHE.parent / 'private' / 'temp-idle'
    return CACHE / cid


def temp_cache_valid(directory):
    return directory.resolve() == ROOT.resolve() / 'runtime/private/temp-idle'


def discard_temp(key):
    """Remove only the files belonging to one generated idle token."""
    if len(key) != 24 or any(c not in '0123456789abcdef' for c in key):
        return
    directory = cache_dir(temp_character.ID)
    if not temp_cache_valid(directory):
        return
    for suffix in ('.json', '.request.json', '.mp4', '.raw.mp4', '.raw.submitted.json',
                   '.tail.png', '.tail.handoff', '.tail.safetensors', '.tail.soft.npz', '.tail.mp4'):
        try:
            (directory / (key + suffix)).unlink(missing_ok=True)
        except OSError:
            # A Windows reader can still hold a file. It cannot authorize a new GET.
            continue


def retire_temp(portrait_hash):
    """Remove published idle files from the retired slot, never a session recording."""
    directory = cache_dir(temp_character.ID)
    try:
        if not temp_cache_valid(directory):
            return
        for index in directory.glob('*.json'):
            key = index.stem
            if len(key) != 24 or any(c not in '0123456789abcdef' for c in key) or index.is_symlink():
                continue
            try:
                item = json.loads(index.read_bytes())
                if (not isinstance(item, dict) or item.get('id') != key
                        or item.get('character') != temp_character.ID or item.get('portrait_hash') != portrait_hash):
                    continue
                discard_temp(key)
            except (OSError, ValueError):
                continue
    except OSError:
        return


async def write_idle(temporary, function, *args, **kwargs):
    work = asyncio.to_thread(function, *args, **kwargs)
    if temporary:
        # An interrupted slot must not get new bytes after its cleanup.
        return (await pipeline.settle(work))[0]
    return await work


def valid_cache_id(token, cid):
    return (isinstance(token, str) and re.fullmatch(r'[0-9a-f]{24}', token) is not None
            and isinstance(cid, str) and re.fullmatch(r'[a-z0-9_-]{1,48}', cid) is not None)


def redirected(path):
    info = path.lstat()
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT))


def cached(token, cid):
    if not valid_cache_id(token, cid):
        return None
    path = cache_dir(cid)/token
    try:
        # Reject redirected cache roots, character directories (including Windows
        # junctions), sidecars and media before reading any metadata.
        if (redirected(CACHE.parent) or redirected(path.parent.parent) or redirected(path.parent)
                or (cid == temp_character.ID and not temp_cache_valid(path.parent))
                or redirected(path.with_suffix('.mp4')) or redirected(path.with_suffix('.json'))):
            return None
        item = json.loads(path.with_suffix('.json').read_bytes())
    except (OSError, ValueError, RuntimeError):
        return None
    actor = director.active_catalog().get(cid, {})
    if cid == temp_character.ID and (not actor.get('temporary') or not actor.get('portrait_hash')):
        return None
    if (isinstance(item, dict) and item.pop('guest_scope', None) == accounts.guest_scope()
            and item.get('idle_policy') == IDLE_POLICY
            and item.get('portrait_hash') == (actor['portrait_hash'] if actor.get('temporary') else None)
            and item.get('id') == token and item.get('character') == cid
            and item.get('url') == f'/media/einstein-idle/{cid}/{token}.mp4'
            and path.with_suffix('.mp4').is_file()):
        return item


def playback_item(session, token, cid):
    """Return the authorized sidecar, never caller-supplied media metadata."""
    from .role_cards import guest_id
    if not valid_cache_id(token, cid):
        return None
    guest = guest_id(cid)
    if guest and cid != getattr(session, 'cid', None):
        return None
    if not guest and cid != temp_character.ID and cid not in director.active_catalog():
        return None
    item = cached(token, cid)
    if not item or item.get('kind') != 'h3idle':
        return None
    # Only catalog opening beats can be shared across sessions.
    shared = not guest and item.get('session') is None and item.get('version', 0) == 0
    if not shared and item.get('session') != session.id:
        return None
    return item


def playback_source(session, token, cid):
    if playback_item(session, token, cid):
        return cache_dir(cid) / (token + '.mp4')


def cached_parent(s, record, token):
    if getattr(s, 'visual_version', 0) and record['version'] <= s.visual_version:
        return None
    cid = record['preset'] or s.cid
    item = cached(token, cid)
    if (item and item.get('size') == engine.size() and item.get('version') == record['version']
            and item.get('shot_scope') == refresh.scope(cid, record['fields'])
            and item.get('session') == (s.id if record['version'] else None)
            and (cache_dir(cid)/(token+'.tail.png')).is_file()):
        return item


async def resolve_anchor(s,token=None,fallback=None):
 record=director.load(s)
 cid=record['preset'] or s.cid
 directory=cache_dir(cid)
 if cid==temp_character.ID and not temp_cache_valid(directory):raise ValueError('Invalid idle cache path')
 directory.mkdir(parents=True,exist_ok=True)
 version=record['version']
 parent=cached_parent(s,record,token)
 if parent:return directory/(token+'.tail.png'),parent,version
 first=director.tail(record)
 if first:return first,None,version
 if getattr(s,'visual_version',0) and version==s.visual_version:return None,None,version
 if record.get('tail') or record.get('guest') or record['fields'].get('world') or engine.REF2VA or director.active_catalog().get(cid, {}).get('ref'):return None,None,version
 kind=fallback if fallback in ('breathe','glance','settle','listen') else 'breathe'
 src=ROOT/'characters/motion'/cid/(kind+'.mp4')
 if not src.is_file():src=src.with_name('breathe.mp4')
 if not src.is_file():return None,None,version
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
  if int(seq)<=getattr(s,'visual_floor',0):return
  path=director.tail(record) if speech_parent(record,token) else s.directory/f'{int(seq):04d}.tail.png'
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
      or not getattr(s,'visual_version',0)<item.get('version',0)<=record['version']):return
  if item.get('shot_scope')!=refresh.scope(record['preset'],record['fields']):return
  if item['version']!=record['version'] and token!=s.displayed:return
  path=cache_dir(record['preset'])/(token+'.tail.png')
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


def world_idle_prompt(fields, character, *, continuing=True):
    prompt = director.screen_direction(dict(fields=fields), character, continuing=continuing, idle=True)
    if game_player.hidden(fields) or director.lens.rear_player_view(fields):
        return prompt
    return prompt.rstrip() + ' ' + IDLE_MOUTH


def talk_photo_anchor(record, cid, character, *, enabled=None):
    """A temporary portrait can anchor quiet talk/idle loops at both ends.

    Only for the temporary single-photo character in ordinary talk mode:
    no world, no active action, no camera movement. The feature is opt-in
    until the A/B quality check has passed.
    """
    if enabled is None:
        enabled = os.getenv('H3_TALK_PHOTO_ANCHOR', '0') == '1'
    if not enabled:
        return None
    if cid != temp_character.ID or not character.get('temporary'):
        return None
    raw = record['fields']
    if raw.get('world') or director.lens.moving(raw):
        return None
    fields = director.lens.settled(raw)
    if fields.get('active_action') or fields.get('pose'):
        return None
    path = temp_character.path(ROOT / 'runtime')
    try:
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != character.get('portrait_hash'):
            return None
    except OSError:
        return None
    return path


@lru_cache(maxsize=1)
def repertoire():
    return json.loads((Path(__file__).resolve().parents[1]/'characters/idle-beats.json').read_text('utf-8'))


def dialogue_idle(record):
    fields = record['fields']
    return not (fields.get('world') or fields.get('world_kind') or fields.get('active_action')
                or fields.get('pose') or director.lens.moving(fields))


def dialogue_beats(record, actor):
    fields = record['fields']
    identity = fields.get('identity') or actor.get('prompt_identity') or ''
    hair = (not fields.get('hat') and re.search(r'\b(?:hair|curls|locks|bangs)\b', identity, re.I)
            and not re.search(r'\b(?:bald|shaved|buzz|short|cropped|hairless|no hair)\b', identity, re.I))
    return {row['id']: row['visual'] for row in repertoire()['dialogue']
            if not row.get('audible') and (row['id'] != 'hair' or hair)}


def automatic_beat(record, actor, index):
    if not dialogue_idle(record):
        return 'breathe'
    # Keep conspicuous gestures apart even over long chains of idle children.
    allowed = dialogue_beats(record, actor)
    options = [beat for beat in repertoire()['dialogue_cycle'] if beat in allowed]
    return options[index % len(options)]


def vocal_request(record, actor, body):
    return (dialogue_idle(record) and not record.get('tail') and not actor.get('ref')
            and any(row['id'] == body.get('vocal_beat') and row.get('audible')
                    for row in repertoire().get(actor.get('id'), ())))


def requested_beat(record, actor, body, parent):
    # Old browser tabs may still submit an automatic vocal or prop beat.
    if vocal_request(record, actor, body):
        return body['vocal_beat']
    requested = body.get('beat')
    if not dialogue_idle(record):
        return 'breathe' if requested in (None, 'auto', 'hum', 'egg') else requested
    if not isinstance(requested, str) or requested not in dialogue_beats(record, actor):
        index = parent.get('segment_index', 0) if parent else body.get('beat_index', 0)
        if str(body.get('parent')).startswith('speech:'):
            index = 0
        return automatic_beat(record, actor, index if type(index) is int else 0)
    return requested


def idle_cue(record, character, requested_beat, *, vocal=False):
    """Construct the same visual instructions for rendering and cache validation."""
    fields = director.lens.settled(record['fields'])
    continuing = bool(record.get('tail'))
    if fields.get('world'):
        return 'breathe', False, 'none', world_idle_prompt(fields, character, continuing=continuing)
    action = fields.get('active_action')
    subject = 'character' if character.get('h3_subject') == 'character' else 'person'
    if dialogue_idle(record) and not vocal:
        options = dialogue_beats(record, character)
        beat = requested_beat if isinstance(requested_beat, str) and requested_beat in options else 'breathe'
        rest = ('The lips meet immediately and rest together, jaw still. ' if continuing
                else 'Lips resting together, jaw still throughout. ')
        visual = (rest + options[beat]
                  + ' Keep the movement tiny and return to the starting pose.')
        prompt = director.screen_direction(dict(fields=fields, action=visual), character,
                                           continuing=continuing, idle=True,
                                           subject=f'The {subject} in <Picture 1>.')
        return beat, False, 'none', prompt.rstrip() + ' The lips stay gently sealed from start to finish.'
    if continuing or action or character.get('ref') or 'actors' in fields:
        beat, audible, audio = 'breathe', False, 'none'
        if action or director.holds_still(dict(fields=fields)):
            visual = ''
        elif subject == 'character':
            visual = 'Subtle natural movement. Maintain the same form and remain silent.'
        else:
            visual = 'Quiet breathing, soft natural blinks, relaxed closed lips.'
            if character.get('ref') and director.matches_crop(director.lens.view(fields['camera']), 'wide'):
                still = 'stands' if fields.get('pose','').lower().startswith('standing') else 'stays'
                visual = f'The figure {still} quietly in place with subtle breathing.'
    else:
        beats = repertoire()[character['id']]
        initial = next((b for b in beats if b['id'] == requested_beat), None)
        if not initial:
            raise HTTPException(400, '未知待机节拍')
        beat, audible, audio = initial['id'], initial['audible'], 'generate'
        visual = director.performance(initial['visual'])
        if not audible:
            visual += ' Listen silently with relaxed closed lips.'
    prompt = director.screen_direction(dict(fields=fields, action=visual), character, continuing=continuing,
                                       idle=True, subject=f'The {subject} in <Picture 1>.')
    if not audible:
        prompt = prompt.rstrip() + ' ' + IDLE_MOUTH
    return beat, audible, audio, prompt


def idle_shot(record):
    """Share world framing with cache validation without replaying a transient camera cut."""
    fields = record['fields']
    if fields.get('prop_refs') or fields.get('pose_view'):
        return dict(fields=fields)
    return dict(fields={k: fields[k] for k in ('world', 'world_kind', *game_player.FIELDS) if k in fields})


def idle_request(record, character, first, requested_beat, *, debug=None, photo=None, vocal=False):
    """Rebuild from the committed state, without one-shot actions or camera paths."""
    beat, audible, audio, prompt = idle_cue(record, character, requested_beat, vocal=vocal)
    if photo is not None:
        prompt += ' Locked camera. Return to the exact starting pose and framing at the end.'
    payload = {
        'prompt': prompt,
        'refs': [str(first)], 'first_frame': str(first), 'audio': audio,
        'size': engine.size(),
        'frames': 124, 'seed': int.from_bytes(os.urandom(4),'big') % 2147483647,
        **engine.generation_options(debug),
    }
    hidden = game_player.hidden(record['fields'])
    if character.get('ref') and not hidden:
        from . import character_pack
        payload['refs'] = [character_pack.portrait_ref(character)]
        payload.pop('first_frame')
        if photo is not None:
            payload['first_frame'] = str(photo)
            payload['last_frame'] = str(photo)
        # The opening breath has no session lineage. Give it a reusable key.
        if not first and not record.get('version'):
            payload['seed'] = int(character['portrait_hash'][:8], 16) % 2147483647
    elif record['fields'].get('world'):
        payload.pop('refs')
        payload.pop('first_frame')
    if not hidden and engine.REF2VA and 'actors' in record['fields']:
        from . import character_pack
        character_pack.bind_cast(payload, character, dict(fields=record['fields']))
        payload.pop('first_frame', None)
    h3_prompt.compose(payload, [idle_shot(record)], debug)
    return beat, audible, engine.resolve_spark(payload)


def speech_parent(record, token):
    if not isinstance(token, str) or not token.startswith('speech:') or not record.get('tail'):
        return False
    seq = Path(record['tail']).name.partition('.')[0]
    return seq.isascii() and seq.isdigit() and token == f'speech:{int(seq)}'


def published_child(s, record, parent, requested=None):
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
   png=cache_dir(cid)/(token+'.tail.png')
   if not png.is_file() or not png.with_suffix('.handoff').is_file():continue
   context=handoff.context_path(png,'latent')
   if not context.is_file() or (postprocess.enabled() and not context.with_suffix('.soft.npz').is_file()):continue
   marker=json.loads(png.with_suffix('.handoff').read_bytes())
   if marker.get('kind')!='latent' or marker.get('size')!=engine.size() or marker.get('world_scope')!=scope:continue
   if scope and not worldcam.trusted(png,scope,engine.size()):continue
   payload=json.loads((cache_dir(cid)/(token+'.request.json')).read_bytes())
   # This fast path bypasses latent_key. Never relabel an older prompt
   # with the active action from the current record.
   if payload.get('size')!=item['size']:continue
   if speech_parent(record,parent):
    first=director.tail(record)
   elif cached_parent(s,record,parent):
    first=cache_dir(cid)/(parent+'.tail.png')
   else:continue
   if not first or payload.get('_context')!=str(handoff.context_path(first,'latent')):continue
   if payload.get('_digest')!=json.loads(first.with_suffix('.handoff').read_bytes())['sha256']:continue
   actor=record.get('guest') or director.active_catalog()[cid]
   beat=item.get('beat','breathe')
   if dialogue_idle(record):
    options=dialogue_beats(record,actor)
    if not isinstance(beat,str) or beat not in options or payload.get('audio')!='none':continue
    if isinstance(requested,str) and requested in options and beat!=requested:continue
   if actor.get('ref'):
    _,_,check=idle_request(record,actor,first,beat,debug=getattr(s,'debug',None))
    if payload.get('refs')!=check['refs'] or payload.get('first_frame') or payload.get('ref_audio'):continue
   else:
    expected=handoff.without_picture(idle_cue(record,actor,beat)[3],continuing=True)
    check=dict(prompt=expected,size=payload['size'],audio='none',frames=payload['frames'])
    h3_prompt.compose(check, [idle_shot(record)], getattr(s, 'debug', None))
   if payload['prompt']!=check['prompt']:continue
  except (OSError,ValueError,KeyError,AttributeError):
   continue
  info=director.prompt_info(payload,record['fields'],token,'continuation')
  return dict(item,director_prompt=info,dialogue_idle=dialogue_idle(record),scene_shot=director.staged(record['fields'],cid))


def install(app,get_session,character,sessions,gpu_lock,tela,*,renditions=None):
 global api_idle_runner,render_ahead
 temp_writers=set()
 async def serial_render(*args,**kwargs):
  if renditions:return await renditions.render(media.render,*args,**kwargs)
  return await media.render(*args,**kwargs)
 async def render_ahead(candidate,payload):
  global active
  s=candidate.s
  def cancelled():
   return candidate.stale() or any(not x.closed and (
       (x.active_render and not (x is s and candidate.speech and not candidate.adopted))
       or x.texts or (x.reply_task and not x.reply_task.done())
       or getattr(x,'idle_hold_until',0)>time.time()) for x in sessions.values())
  if gpu_lock.locked() or cancelled():raise media.Superseded()
  from . import playback_clock
  if not await playback_clock.reserve(s,'idle:'+candidate.key,cancelled):raise media.Superseded()
  async with gpu_lock:
   await guard.ensure()
   if cancelled():raise media.Superseded()
   cache=ROOT/'handoff-cache'
   cache.mkdir(exist_ok=True)
   candidate.stage=tempfile.TemporaryDirectory(prefix='idle-',dir=cache)
   candidate.raw=Path(candidate.stage.name)/'candidate.raw.mp4'
   candidate.start=time.perf_counter()
   log('idle_render_start',id=candidate.key,parent=candidate.source,prefetched=True,seed=payload['seed'],
       character=s.cid,beat=candidate.beat,audio=payload['audio'])
   # The previous sample includes our own parent. Tela health in media.render
   # still gates POST, and the low-priority job yields at every poll.
   active=True
   try:
    result=await serial_render(tela,payload,candidate.raw,cancelled=cancelled,priority='idle',session_id=s.id)
   finally:
    active=False
   payload.pop('_candidate',None)
   if cancelled():raise media.Superseded()
   return result

 @app.post('/api/sessions/{sid}/idle/activity')
 async def activity(sid:str,request:Request):
  body=await request.json()
  if lifecycle.switching:return Response(status_code=204)
  s=get_session(sid,activity=request.headers.get('X-H3-Background')!='1')
  if not enabled(s) or not lifecycle.current(s):return Response(status_code=204)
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
  if (not getattr(s,'refreshing_idle',False) and body.get('revision',s.revision)==s.revision
      and not s.active_render and not s.texts):
   s.playout.confirm(body.get('anchor'),body.get('remaining'))
   await s.track(set_anchor(s,body.get('anchor'),body.get('fallback')))
   if isinstance(body.get('anchor'),str) and body.get('revision',s.revision)==s.revision:
    s.displayed=body['anchor']
    retry=getattr(s,'refresh_retry',None)
    if retry and retry[2].token!=s.displayed:s.refresh_retry=None
    retired=getattr(s,'retired_idle',None)
    if retired and retired[2]==s.displayed:
     s.retired_idle=None
     await asyncio.to_thread(clip_refresh.retire_video,*retired[:2])
  return {'ok':True}

 @app.post('/api/sessions/{sid}/redraw')
 @app.post('/api/sessions/{sid}/refresh')
 async def refresh_idle(sid:str, body:dict, attachment:str, request:Request):
  s=get_session(sid,activity=True)
  if not attachment or attachment!=s.attachment:
   raise HTTPException(409,'Stale call attachment')
  def reject(reason, error=None):
   trigger = 'reanchor' if reason == 'busy' and s.redraw_pending else 'manual_redraw'
   s.emit('idle_refresh_rejected', reason=reason, trigger=trigger)
   log('idle_refresh_rejected',session=s.id,mode=s.performance_mode,revision=s.revision,
       reason=reason,error_type=type(error).__name__ if error else None)
   return dict(queued=False,reason=reason)
  s.emit('idle_refresh_requested',trigger='manual_redraw')
  if lifecycle.switching or not lifecycle.current(s):return reject('switching')
  dialogue=s.performance_mode=='dialogue'
  if manual_refresh(s):return dict(queued=True,pending=True)
  if (body.get('displayed') is True and not dialogue) or str(body.get('clip')).startswith('speech:'):
   if s.performance_mode=='director' or s.cid==director.cast.VACANT:return reject('unavailable')
   from . import display_redraw
   return await display_redraw.submit(s,body,attachment,sessions,gpu_lock,tela,request,reject)
  if not enabled(s):return reject('unavailable')
  if s.refreshing_idle or getattr(s,'display_redraw',None):return reject('busy')
  record=director.load(s)
  version=record['version']
  token=body.get('clip')
  identity=(attachment,s.cid,s.revision,s.mode_version,token,body.get('version'))
  retry=getattr(s,'refresh_retry',None)
  if retry and retry[:2]!=(identity,version):retry=None
  if record['preset']!=s.cid or record.get('portrait_changed'):return reject('reference_changed')
  if body.get('revision')!=s.revision or (not retry and body.get('version')!=version):
   return reject('stale_clip')
  def occupied():
   return (lifecycle.foreground(s) or s.pending or s.playout.captures or s.api_waiting
           or s.redraw_pending or s.mode_cut_pending or s.root_pending
           or (not dialogue and getattr(s,'idle_hold_until',0)>time.time())
           or (s.recording and s.recording.status in ('armed','starting')))
  if not dialogue and occupied():return reject('busy')
  actor=record.get('guest') or character(s.cid)
  if not actor:return reject('reference_changed')
  revision,mode=s.revision,s.mode_version
  def obsolete():
   return (s.closed or s.attachment!=attachment or s.revision!=revision or s.mode_version!=mode
           or lifecycle.switching or not lifecycle.current(s)
           or (s.displayed and not str(token).startswith('speech:') and s.displayed!=token))
  s.refreshing_idle=True
  try:
   if retry:
    clean=retry[2]
    clip=clean._replace(payload=dict(clean.payload,seed=clip_refresh.new_seed(s,clean.payload['seed'])),obsolete=obsolete)
   else:
    clip=await asyncio.to_thread(clip_refresh.recipe,s,record,actor,token,obsolete)
   seed=clip.payload['seed']
   if obsolete():return reject('stale_clip')
   log('idle_refresh_requested',session=s.id,mode=s.performance_mode,clip=token,seed=seed,version=version)
   if dialogue:
    s.playout.yield_pending()
    log('idle_refresh_queued',session=s.id,clip=token,preempted=bool(s.playout.preempt),
        foreground=bool(occupied()),gpu_locked=gpu_lock.locked())
    s.emit('idle_refresh_queued',trigger='background' if s.playout.preempt else 'manual_redraw')
    s.emit('redraw_queued',clip=token,seed=seed,trigger='manual_redraw')
   deadline=time.monotonic()+(330 if dialogue else 15)
   while True:
    if obsolete() or await request.is_disconnected():return reject('stale_clip')
    if time.monotonic()>=deadline:return reject('failed' if dialogue else 'busy')
    if occupied() or gpu_lock.locked():
     if not dialogue and (occupied() or not active):return reject('busy')
     await asyncio.sleep(.1)
     continue
    s.last_refresh_seed=seed
    prior=getattr(s,'refresh_retry',None)
    item=await s.track(generate(s,dict(version=version,identity=identity),fresh=clip))
    if obsolete():return reject('stale_clip')
    if not dialogue and occupied():return reject('busy')
    if isinstance(item,dict):break
    # A lock race before submission is safe to wait out. Never resubmit a failed render.
    if getattr(s,'refresh_retry',None) is not prior:return reject('failed')
    if not dialogue:return reject('busy')
    if not enabled(s) or director.load(s)['version']!=version:return reject('stale_clip')
    await asyncio.sleep(.1)
   s.emit('idle_refreshed',id=item['id'],seed=seed,version=item['version'],trigger='manual_redraw')
   if dialogue:s.emit('redraw_ready',clip=token,seed=seed)
  except clip_refresh.SpeechClip:
   if dialogue and body.get('displayed') is True:
    from . import display_redraw
    s.refreshing_idle=False
    return await display_redraw.submit(s,body,attachment,sessions,gpu_lock,tela,request,reject)
   return reject('speech')
  except clip_refresh.RecipeError as exc:
   return reject(str(exc))
  except FileNotFoundError as exc:
   return reject('recipe_missing',exc)
  except (KeyError,TypeError,ValueError) as exc:
   return reject('invalid_recipe',exc)
  except (OSError,RuntimeError,httpx.HTTPError,TimeoutError) as exc:
   return reject('failed',exc)
  finally:
   s.refreshing_idle=False
  if dialogue and body.get('continuous',True):
   resume_redraw(s,item['id'],item['version'],item['duration'])
  return dict(queued=True,seed=seed,item=item,clip=token,url=item['url'])

 @app.post('/api/sessions/{sid}/idle/next')
 async def next_idle(sid:str,request:Request):
  body=await request.json()
  if lifecycle.switching:return Response(status_code=204)
  s=get_session(sid,activity=request.headers.get('X-H3-Background')!='1')
  if not enabled(s) or not lifecycle.current(s) or getattr(s,'refreshing_idle',False) or getattr(s,'display_redraw',None):return Response(status_code=204)
  if getattr(s,'recording',None) and s.recording.status in ('armed','starting'):
   return Response(status_code=204)
  if lifecycle.LOCAL and lifecycle.KEEP_S and time.monotonic()-s.last_seen >= lifecycle.KEEP_S:
   return Response(status_code=204)
  from . import handoff
  record=director.load(s) if body.get('continuous') is True else None
  continuous=(record and record.get('tail') and record['version']
              and body.get('version')==record['version'] and handoff.mode()=='latent')
  if continuous:
   item=published_child(s,record,body.get('parent'),body.get('beat'))
   if item:
    from .playback_clock import cached as clock_cached
    item=clock_cached(s,item)
    if item is None:return Response(status_code=204)
    if s.playout.warm and s.playout.warm[:2]==(item['parent'],item['version']):s.playout.warm=None
    log('idle_published_hit',id=item['id'],parent=item['parent'],version=item['version'])
    return renditions.select(s,item) if renditions else item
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
  try:
   result=await task
   return renditions.select(s,result) if renditions and isinstance(result,dict) else result
  except asyncio.CancelledError:
   if s.closed:return Response(status_code=204)
   raise

 async def generate(s,body,api_window=False,flow=None,ahead=None,*,fresh=None):
  global active
  if not enabled(s) or lifecycle.switching or not lifecycle.current(s):return Response(status_code=204)
  await lifecycle.ensure(s)
  if not enabled(s) or s.closed:return Response(status_code=204)
  record=director.load(s)
  if fresh and (fresh.obsolete() or record['preset']!=s.cid):
   return Response(status_code=204)
  cid=record['preset'] or s.cid
  revision=s.revision;ticket=epoch;redraw=getattr(s,'redraw_pending',None)
  if body.get('version',record['version'])!=record['version']:return Response(status_code=204)
  directory=cache_dir(cid)
  portrait=director.active_catalog().get(cid,{}).get('portrait_hash') if cid==temp_character.ID else None
  actor=record.get('guest') or character(cid)
  from . import handoff
  kind=handoff.mode()
  world_scope=worldcam.scope(cid,record['fields'])
  if fresh:
   if portrait and not temp_cache_valid(directory):return Response(status_code=204)
   directory.mkdir(parents=True,exist_ok=True)
   payload=fresh.payload
   orientation.prepare(payload)
   latest_seq=record['version']
   beat,audible,continuing=fresh.beat,False,False
   first=parent=source=plate=soften=None
   photo=payload.get('last_frame')
   use_context=kind!='off'
   if use_context:
    payload['_handoff']=kind
    continuity='bootstrap'
  else:
   photo=talk_photo_anchor(record,cid,actor,enabled=getattr(s,'talk_photo_anchor',None))
   if photo:
    first,parent,latest_seq=photo,None,record['version']
   else:
    first,parent,latest_seq=await resolve_anchor(s,body.get('parent'),body.get('fallback'))
   requested=requested_beat(record,actor,body,parent)
   vocal=vocal_request(record,actor,body)
   if world_scope and (not worldcam.trusted(first,world_scope,engine.size()) or (parent and parent.get('session')!=s.id)):
    first=None
   plate=None if world_scope or photo else first
   soften=None
   use_context=kind!='off' and not photo
   if photo and ahead is not None:
    ahead.cancel();ahead=None
   if not world_scope and not photo and not use_context and os.getenv('H3_IDLE_SOFTEN')=='1' and parent and latest_seq==record['version']:
    from . import idle_soften
    # Compare the effective idle description, including any held motion.
    _,_,preview=idle_request(record,actor,first,requested,debug=s.debug,vocal=vocal)
    try:
     first,soften=await asyncio.to_thread(idle_soften.prepare,first,parent,record,preview,cached)
    except (OSError,ValueError,cv2.error) as exc:
     log('idle_soften_failed',parent=parent['id'],error=str(exc))
     return Response(status_code=204)
    if ticket!=epoch or s.closed or s.revision!=revision or director.load(s)['version']!=latest_seq:
     return Response(status_code=204)
    log('idle_soften',character=cid,version=latest_seq,parent=parent['id'],**soften)
   if latest_seq!=record['version']:return Response(status_code=204)
   source=None if photo else (parent['id'] if parent else body.get('parent'))
   if source and not parent and not speech_parent(record,source):return Response(status_code=204)
   if record.get('tail') and not first:return Response(status_code=204)
   continuing=bool(record.get('tail'))
   beat,audible,payload=idle_request(record,actor,first,requested,debug=s.debug,photo=photo,vocal=vocal)
  if use_context and not fresh:
   try:
    # A successor always consumes its playback parent's own tail.
    continuity=await asyncio.to_thread(handoff.condition,payload,first,kind)
    if parent and continuity=='bootstrap' and not (kind=='video' and character(cid).get('ref')):return Response(status_code=204)
   except (OSError,ValueError,KeyError) as exc:
    log('handoff_failed',parent=source,error=str(exc))
    return Response(status_code=204)
   handoff.plan_anchor(s,payload,idle=True)
   if refresh.active(payload,s):
    await asyncio.to_thread(refresh.plan,s,payload,
        scope=refresh.motion_scope(cid,record['fields']))
   if continuity!='bootstrap':plate=None
   if kind=='latent' and not audible and payload['audio']=='none' and (continuity=='latent' or not dialogue_idle(record)):
    # Apply only here. A wordless director turn still uses dialogue timing.
    window=handoff.IDLE_WINDOW
    if flow and continuity=='latent':
     window=handoff.FIRST_WINDOW if str(source).startswith('speech:') else handoff.CONTINUOUS_WINDOW
    payload['frames'],payload['_publish_frames'],payload['_publish_fps']=window
  if ahead and not photo:
   # Rebuild from the committed marker, scope, anchor and refresh lineage.
   # A different parent or dependency invalidates even a completed render.
   payload['seed']=ahead.payload['seed']
   if ahead.stale() or first!=ahead.first or payload!=ahead.payload or latent_key(latest_seq,source,payload,beat)!=ahead.key:
    log('idle_yielded',id=ahead.key,parent=source,prefetched=True,reason='parent_changed')
    return Response(status_code=204)
  def with_prompt(item,job=None,rendered=None):
   output=directory/(item['id']+'.tail.png')
   handoff.remember_anchor(s,payload,output,rendered)
   if use_context:
    refresh.commit(s,payload,output,item.get('segment_index',1),job,idle=True,
                   sha=(rendered or {}).get('tail_sha256'))
   info=director.prompt_info(payload,record['fields'],item['id'],'continuation' if continuing else 'idle')
   return dict(item,director_prompt=info,dialogue_idle=dialogue_idle(record),scene_shot=director.staged(record['fields'],record['preset']))
  if fresh:
   key=secrets.token_hex(12)
  elif use_context and '_digest' in payload:
   key=latent_key(latest_seq,source,payload,beat)
  else:
   identity=first.read_bytes() if first else s.id.encode()
   if not first and not latest_seq and character(cid).get('ref'):
    identity=character(cid)['portrait_hash'].encode()
   key=hashlib.sha256(cache_policy(payload,beat)+b"tail-v6"+str(latest_seq).encode()+str(source).encode()+json.dumps(payload,sort_keys=True).encode()+identity).hexdigest()[:24]
   if kind=='latent' and postprocess.enabled():
    key=hashlib.sha256(postprocess.VERSION+key.encode()).hexdigest()[:24]
  if portrait:
   key=hashlib.sha256((portrait+key).encode()).hexdigest()[:24]
  guest_scope=accounts.guest_scope()
  if guest_scope:
   key=hashlib.sha256((guest_scope+key).encode()).hexdigest()[:24]
  hit=None if fresh else cached(key,cid)
  if hit and (hit.get('session')!=(s.id if latest_seq else None) or hit.get('parent')!=source
              or hit.get('shot_scope')!=refresh.scope(cid,record['fields'])):hit=None
  if hit and use_context:
   png=directory/(key+'.tail.png')
   if not png.is_file() or not png.with_suffix('.handoff').is_file() or not handoff.context_path(png,kind).is_file():hit=None
   if hit and world_scope and not worldcam.trusted(png,world_scope,engine.size()):hit=None
   if hit and kind=='latent' and postprocess.enabled() and not handoff.context_path(png,kind).with_suffix('.soft.npz').is_file():hit=None
  if redraw!=getattr(s,'redraw_pending',None):return Response(status_code=204)
  if s.closed or s.revision!=revision or director.load(s)['version']!=latest_seq:return Response(status_code=204)
  cached_result={}
  if hit and use_context and (payload.get('_refresh') or '_anchor' in payload):
   try:
    data=await asyncio.to_thread(handoff.context_path(png,kind).read_bytes)
    cached_result['tail_sha256']=refresh.digest(data)
    if '_anchor' in payload and payload['_anchor']['reference'] is None:
     cached_result['anchor_reference']=handoff.anchor_reference(data)
   except (OSError,ValueError,KeyError):
    hit=None
   if (redraw!=getattr(s,'redraw_pending',None) or s.closed or s.revision!=revision
       or director.load(s)['version']!=latest_seq):return Response(status_code=204)
  if hit:
   from .playback_clock import cached as clock_cached
   hit=clock_cached(s,with_prompt(hit,rendered=cached_result))
   if hit is None:return Response(status_code=204)
   log('idle_cache_hit',character=cid,beat=beat,id=key);return hit
  owner=asyncio.current_task()
  def may_finish(x):
   return (api_window and x is s and getattr(s,'api_waiting',False)) or (
      flow is not None and x is s and flow is s.playout and
      (flow.finish is owner or flow.planning==s.revision or getattr(s,'api_waiting',False)))
  explicit=bool(fresh and s.performance_mode=='dialogue')
  def stale():
   if not enabled(s) or (not fresh and manual_refresh(s)):return True
   if fresh and (fresh.obsolete() or s.playout.captures or s.pending):return True
   if flow is None:return s.revision!=revision
   return flow is not s.playout or not flow.matches(latest_seq) or flow.preempt is owner or flow.pending is not owner
  def busy():
   # An unacknowledged published clip (including a disconnected tab's)
   # has no GPU work left. Only pending inference takes priority here.
   if explicit:return any(not x.closed and lifecycle.foreground(x) for x in sessions.values())
   return any(not x.closed and (x.active_render or x.texts or
     (x.pending and not continuing) or
     (x.reply_task and not x.reply_task.done() and not may_finish(x)) or
     (getattr(x,'idle_hold_until',0)>time.time() and not (x is s and api_window))) for x in sessions.values())
  def cancelled():return (ahead and ahead.stale()) or director.load(s)["version"]!=latest_seq or (not explicit and ticket!=epoch) or redraw!=getattr(s,'redraw_pending',None) or s.closed or stale() or busy() or (api_window and not getattr(s,'api_waiting',False))
  health={}
  if not ahead and not explicit:
   if gpu_lock.locked() or busy():return Response(status_code=204)
   if await wait_for_input(s,flow,source,kind,payload):
    if cancelled() or flow.captures or gpu_lock.locked():return Response(status_code=204)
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
  from . import playback_clock
  if not await playback_clock.reserve(s,'idle:'+key,cancelled):return Response(status_code=204)
  epoch_start=time.time()-(time.perf_counter()-start)
  successor=None
  published=False
  if portrait:
   # The GPU lock is released before the encoder finishes writing. A
   # duplicate request cannot share or discard this pending file set.
   if key in temp_writers:return Response(status_code=204)
   temp_writers.add(key)
  try:
   if ahead:
    if cancelled():raise media.Superseded()
    result=ahead.task.result()
    ahead.raw.replace(directory/(key+'.raw.mp4'))
    submitted=ahead.raw.with_suffix('.submitted.json')
    if submitted.exists():submitted.replace(directory/(key+'.raw.submitted.json'))
   else:
    if gpu_lock.locked() or cancelled():return Response(status_code=204)
    if renditions:await renditions.begin(s,idle=True)
    async with gpu_lock:
     if cancelled():return Response(status_code=204)
     if flow:flow.rendering(payload,source)
     await guard.ensure()
     if not enabled(s):return Response(status_code=204)
     if fresh:
      if cancelled():return Response(status_code=204)
      if explicit:
       log('idle_refresh_started',session=s.id,clip=fresh.token,seed=payload['seed'])
       s.emit('idle_refresh_started',trigger='manual_redraw')
       s.emit('redraw_started',clip=fresh.token,seed=payload['seed'],trigger='manual_redraw')
      record=visuals.clear_tail(s,record,force=True,notify=False,reason='manual_redraw' if explicit else 'continuity')
      latest_seq=record['version']
      # Preserve only the independent recipe for an explicit retry while
      # the browser still plays the old clip. Never roll back the reset.
      clean=fresh._replace(payload={k:v for k,v in payload.items() if not k.startswith('_')},obsolete=None)
      s.refresh_retry=(body['identity'],latest_seq,clean)
      await asyncio.to_thread(clip_refresh.purge,s.id,s.directory,directory,fresh.token,latest_seq-1)
      if cancelled():return Response(status_code=204)
     active=True
     s.emit('orientation_decision', source='idle', **orientation.decision(payload))
     log('idle_render_start',id=key,character=cid,beat=beat,parent=source or 'fallback',audio=payload['audio'],seed=payload['seed'],vram_free_mb=health.get('vram_free_mb'))
     try:
      result=await serial_render(tela,payload,directory/(key+'.raw.mp4'),cancelled=cancelled,priority='dialogue' if explicit else 'idle',session_id=s.id)
     finally:
      active=False
   if cancelled():raise media.Superseded()
   frames,skip=handoff.publication(payload)
   fps=payload.get('_publish_fps',media.FPS)
   if fresh:frames,fps=fresh.frames,fresh.fps
   if flow and use_context and not audible and continuity=='latent' and payload['audio']=='none':
    successor=prefetch(s,record,key,directory/(key+'.tail.png'),payload,result,frames/fps,index=(parent or {}).get('segment_index',0)+1)
   post=None if s.performance_mode=='game' else postprocess.paths(payload,directory/(key+'.tail.png'))
   publication=await write_idle(portrait,publish_beat,directory/(key+'.raw.mp4'),directory/(key+'.mp4'),
                           directory/(key+'.tail.png'),target=frames if skip or '_publish_fps' in payload or (fresh and (frames!=payload['frames'] or fps!=media.FPS)) else None,
                           skip=skip,plate=plate,fps=fps,post=post,native_tail=explicit,crf=payload['crf'],encode_quality=payload.get('encode_quality'),
                           **({'enhance':False} if s.performance_mode=='game' else {}))
   if use_context:
    if portrait and cancelled():raise media.Superseded()
    await write_idle(portrait,handoff.save,directory/(key+'.tail.png'),kind,directory/(key+'.raw.mp4'),result,payload['size'],None,world_scope)
   if cancelled():raise media.Superseded()
   item=dict(id=key,idle_policy=IDLE_POLICY,shot_scope=refresh.scope(cid,record['fields']),
     size=payload['size'],kind='h3idle',beat=beat,character=cid,version=latest_seq,
     session=s.id if latest_seq else None,parent=source,segment_index=(parent.get('segment_index',0)+1 if parent else 1),
     url=f'/media/einstein-idle/{cid}/{key}.mp4',seed=payload['seed'],duration=frames/fps,frames=frames,audible=audible,volume=.12 if audible else 0,render_s=time.perf_counter()-start)
   if fresh:
    item.update(full_refresh=True,native_frames=payload['frames'],fps=fps,version=latest_seq+1,session=s.id)
   if portrait:item['portrait_hash']=portrait
   if '_publish_fps' in payload:item.update(fps=fps,native_frames=payload['frames'],skip_frames=skip)
   if skip:item.update(native_frames=payload['frames'],skip_frames=skip,prefix_steps=handoff.PREFIX_STEPS)
   if use_context:item.update(handoff=kind,continuity=continuity)
   if 'crf' in publication:item['crf']=publication['crf']
   if post and 'postprocess' in publication:item['postprocess']=publication['postprocess']
   if soften and soften['applied']:item['idle_soften']=soften
   (directory/(key+'.request.json')).write_text(json.dumps(handoff.request_log(payload),ensure_ascii=False),'utf-8')
   stored=dict(item, guest_scope=guest_scope) if guest_scope else item
   (directory/(key+'.json')).write_text(json.dumps(stored,ensure_ascii=False),'utf-8')
   if fresh:
    tail_path=directory/(key+'.tail.png')
    saved=director.commit(s,latest_seq,cid,record['fields'],tail_path,record.get('guest'))
    if s.history_version==latest_seq:s.history_version=saved['version']
    # The freshest branch has just committed; cancelled() must compare against
    # the committed version or enhancement would reject a successful refresh.
    latest_seq=saved['version']
    s.idle_anchor,s.anchor_version=str(tail_path),saved['version']
    s.refresh_retry=(body['identity'],saved['version'],clean)
    if fresh.token and fresh.token!=key and fresh.token.isalnum() and body['identity'][-1]:
     s.retired_idle=(directory,fresh.token,key)
   published=True
   log('idle_render_done',**item,attention=result.get('job',{}).get('tela',{}).get('attention'),health_before=result['health_before'],health_after=result['health_after'])
   ready=with_prompt(item,result['job'].get('id'),result)
   playback_clock.ledger(s).publish('idle:'+key,ready)
   from .profiling import segment_perf
   ready['perf']=segment_perf(dict(total_s=time.perf_counter()-start,
     render_s=result.get('http_wall_s'),tela=result['job'].get('tela')))
   s.emit('quality_diagnostic',idle=key,perf=dict(ready['perf']))
   if renditions:
    renditions.offer(s,ready)
    if s.performance_mode!='game' and not await renditions.require(s,ready,cancelled):return Response(status_code=204)
   if successor:
    ready['_successor']=successor
    successor=None
   return ready
  except media.Superseded:
   log('idle_yielded',id=key,elapsed_s=time.perf_counter()-start);return Response(status_code=204)
  except Exception as e:
   log('idle_failed',id=key,error=str(e));return Response(status_code=204)
  finally:
   if renditions:renditions.end()
   playback_clock.ledger(s).release('idle:'+key)
   if portrait:
    try:
     if not published:await asyncio.to_thread(discard_temp,key)
    finally:temp_writers.discard(key)
   if successor:await successor.discard()
   from . import timeline
   timeline.emit('idle_candidate',epoch_start,time.time(),'gpu',session=s.id,revision=revision,api_window=api_window,measurement='host attempt envelope; may include queue/cancel; not GPU kernel time')
 api_idle_runner=generate
