"""Epoch-scoped input. Game microphones can capture during ASR and playback."""
import asyncio,json,os,re,struct,unicodedata
from .performance import Mode, set_performance_mode
import numpy as np
from scipy.signal import resample_poly
from fastapi import WebSocket,WebSocketDisconnect,HTTPException
from .audio_input import MeetingVAD
from . import command_voiceprint, lead_switch, state_reset

# Input only. Leave typed messages and the independent output ASR untouched.
_FILLERS=re.compile(r'(?:[嗯恩啊阿哦噢唔呃额诶哎唉欸呀哼]|哈[喽啰罗]|hello|hi|hey|you|uh+|um+|hm+|ah+)+')
_FRAGMENT=re.compile(
 r'我|你|他|她|它|我们|你们|所以|但是|因为|还有|如果|'
 r'我想|我想说|我觉得|我说|我想要|你能|能不能|请你|你可以|帮我|给我|你给我|你把|把|'
 r'i|the|and|i m|can you|i want to'
)

def meaningful(text,history=(),code='zh'):
 """Match the entire recognition, preserving short commands and mixed speech."""
 clean=unicodedata.normalize('NFKC',re.sub(r'<\|.*?\|>','',text or '')).casefold()
 tokens=re.findall(r'[a-z]+|\d+|[^\W\d_]',clean)
 compact=''.join(tokens)
 if code.startswith('en') and compact in ('hi','hello','hey'):return True
 if not compact or _FILLERS.fullmatch(compact):return False
 if _FRAGMENT.fullmatch(' '.join(tokens)):return False
 rest=re.sub(r'^(?:[嗯呃额啊哦唔诶哎哼呀]|hello)+','',compact)
 rest=re.sub(r'[啊嗯呃呀哦]+$','',rest)
 if rest in ('有','又','由'):
  # SenseVoice can hear a standalone "you" as 有. Allow a short answer.
  return bool(history and history[-1].get('role')=='assistant' and
              re.search(r'[?？]|吗|有没有',history[-1].get('content','')))
 if re.fullmatch(r'[你我他她它]+|([\u3400-\u9fff])[啊呀嗯呃]+\1',rest):return False
 rest=re.sub(r'^([我你])\1+',r'\1',rest)
 rest=re.sub(r'(?:那个|这个|然后|就是)+$','',rest)
 return bool(rest) and not _FRAGMENT.fullmatch(rest)

from .mic_asr import MicrophoneASR

mic=MicrophoneASR()
lock=asyncio.Lock()

VOICE_LIMIT=64
_PAUSES='。！？；，、：…,.!?;:'

def voice_cut(text):
 """Return a complete prefix only when this cumulative ASR result reaches the limit."""
 count=boundary=pause=0
 for end,char in enumerate(text or '',1):
  if char in _PAUSES:
   if count:pause=end
  elif (char.isdecimal() or 'a'<=char<='z' or 'A'<=char<='Z'
        or 'Ａ'<=char<='Ｚ' or 'ａ'<=char<='ｚ'
        or unicodedata.name(char,'').startswith(('CJK UNIFIED IDEOGRAPH-', 'CJK COMPATIBILITY IDEOGRAPH-'))):
   if count==VOICE_LIMIT:break
   count+=1
   boundary=end
 if count==VOICE_LIMIT:return text[:pause or boundary]

def performance_command(text):
 normalized=unicodedata.normalize('NFKC',text).strip().rstrip('.!?\u3002')
 normalized=re.sub(r'^(?:\u8bf7)?(?:\u5207\u6362\u5230|\u5207\u5230|\u5207\u56de|\u5207\u6362\u56de)', '\u8fdb\u5165', normalized.replace(' ', ''))
 return {'\u8fdb\u5165\u5bfc\u6f14\u6a21\u5f0f':'director',
         '\u8fdb\u5165\u6e38\u620f\u6a21\u5f0f':'game',
         '\u8fdb\u5165\u5bf9\u8bdd\u6a21\u5f0f':'dialogue'}.get(normalized)

def exit_fullscreen(text):
 return bool(re.fullmatch(r'\s*(?:\u9000\u51fa\u5168\u5c4f|exit\s+full\s*screen)[\s\u3002\uff01\uff1f!?.,\uff0c\u3001\u2026\uff1b;\uff1a:]*',
                          text or '',re.IGNORECASE))

# Minimum verified quiet in 100 ms blocks. Only "vad" waits for the normal endpoint.
EARLY_PAUSE_BLOCKS={'1':6,'500ms':5,'vad':6}

class SentenceCache:
 """One uninterrupted stretch of dialogue. All updates hold vad_lock."""
 def __init__(self,revision):
  self.revision=revision
  self.text=None
  self.stable=False
  self.covered=0
  self.checking=False
  self.ended=False
  self.quiet=0

 def observe(self,text,blocks,session):
  from . import camera_panel,language
  # A control must see the ordinary endpoint and the complete recording.
  candidate=(text and text.endswith(('.','?','!','\u3002','\uff1f','\uff01'))
             and not text.endswith('..')
             and meaningful(text,getattr(session,'history',()),getattr(session,'language','zh'))
             and not (state_reset.command(text) or performance_command(text) or exit_fullscreen(text)
                      or lead_switch.voice_request(text) or language.intent(text)
                      or camera_panel.intent(text,dialogue=True)))
  self.stable=bool(candidate and text==self.text)
  self.text=text if candidate else None
  self.covered=blocks

 def complete(self,blocks):
  return self.stable and self.covered>=blocks-self.quiet

 def should_confirm(self,vad,quiet_blocks):
  # Do not compete with final recognition if even the remaining silence
  # budget cannot establish the required quiet interval.
  remaining=vad.silence_blocks-vad.silence
  return (self.text and not self.checking and not self.complete(len(vad.parts))
          and self.quiet and self.quiet+remaining>=quiet_blocks
          and remaining>=4)

async def transcribe(samples,recognizer=mic):
 async with lock:
  pcm=resample_poly(samples,1,3).astype(np.float32)
  # Drain an in-flight response before reusing the same recognizer on another
  # socket. A cancelled preview must never become someone else's final text.
  task=asyncio.create_task(recognizer(pcm))
  try:return await asyncio.shield(task)
  except asyncio.CancelledError:
   await asyncio.gather(task,return_exceptions=True)
   raise

def install(app,get_session,message,Message,*,game_message=None):
 command_voiceprint.install(app)
 async def warm_microphone():
  if os.getenv('H3_MIC_ENABLED','0')=='1':await mic.warmup()
 app.router.add_event_handler('startup',warm_microphone)
 app.router.add_event_handler('shutdown',mic.close)

 @app.post('/api/sessions/{sid}/performance-mode')
 async def performance_mode(sid:str,mode:Mode):
  return set_performance_mode(get_session(sid,activity=True),mode)

 @app.websocket('/api/sessions/{sid}/voice')
 async def voice(ws:WebSocket,sid:str):
  if os.getenv('H3_MIC_ENABLED','0')!='1':
   await ws.close(code=1008,reason='本项目麦克风未启用');return
  # Opening a microphone is user activity even before VAD detects speech.
  try:s=get_session(sid,activity=True)
  except HTTPException:
   await ws.accept();await ws.close(code=4404,reason='会话需要恢复');return
  await ws.accept()
  if s.closed:
   await ws.close(code=4404);return
  s.sockets.add(ws)
  vad=await asyncio.to_thread(MeetingVAD)
  default_quiet=getattr(vad,'silence_blocks',8)
  game=None
  fullscreen=0
  blocked=True;epoch=-1;busy=False;pending=None;cancel_generation=0
  stats={'accepted_blocks':0,'discarded_blocks':0,'submitted':0}
  # Both clients need cumulative recognition. Only v2 displays partials.
  dictation=ws.query_params.get('dictation')=='1'
  vad_lock=asyncio.Lock()
  preview=None
  preview_parts=None
  endpoint_mode=os.getenv('H3_ASR_EARLY_COMMIT','0')
  quiet_blocks=EARLY_PAUSE_BLOCKS.get(endpoint_mode,0)
  cache=None
  screen=None
  capture_flow=None
  def release_idle():
   nonlocal capture_flow
   if hasattr(s, 'voice_captures'):
    s.voice_captures.discard(ws)
   if capture_flow is not None:
    capture_flow.captures.discard(ws)
    capture_flow=None
  def finish_capture(samples,text=None,*,in_flight=None):
   nonlocal screen,busy,pending
   screen=getattr(s,'displayed',None)
   busy=True;vad.reset()
   pending=s.track(recognize_utterance(samples,cancel_generation,getattr(s,'revision',0),fullscreen,text,in_flight))
  def early_current():
   return (cache is not None and cache.revision==getattr(s,'revision',0)
           and getattr(s,'performance_mode',None)=='dialogue')
  def commit_stable():
   if (endpoint_mode!='vad' and early_current() and cache.quiet>=quiet_blocks
       and cache.complete(len(vad.parts))):
    finish_capture(np.concatenate(vad.parts),cache.text)
    return True
   return False
  async def check_partial(samples,parts,gate,revision,snapshot,confirm=False):
   nonlocal preview_parts
   try:
    text=await transcribe(samples)
    cut=voice_cut(text)
    # Never reset the detector while the receive thread is feeding it.
    async with vad_lock:
     if s.closed or getattr(s,'revision',0)!=revision:return
     if confirm:
      # Resumed speech replaces the cache, even while a decode is running.
      if not text or text!=snapshot.text:return
      # The normal browser waiting acknowledgement advances the epoch after
      # transcribing. Only the task joined by this endpoint can reuse text.
      if busy:return text if snapshot.ended and s.performance_mode=='dialogue' else None
      if snapshot is not cache or not early_current() or gate!=epoch or blocked:return
      if not vad.active or vad.parts is not parts:return
      snapshot.stable=True
      snapshot.covered=len(samples)//4800
      commit_stable()
      return
     if busy:return text if cut is not None else None
     if blocked or gate!=epoch or not vad.active or vad.parts is not parts:return
     if cut is not None:
      finish_capture(samples,text)
      return
     if snapshot is cache and early_current():
      snapshot.observe(text,len(samples)//4800,s)
      if commit_stable():return
     if not text:return
    if dictation:await ws.send_json({'partial':text,'epoch':gate,'revision':revision})
   except Exception:
    # Best effort only. Final recognition still reports its normal errors.
    pass
   finally:
    preview_parts=None
  async def recognize_utterance(samples,generation,revision,mode,text,in_flight):
   nonlocal busy,blocked
   from . import camera_panel
   # This short-lived task owns the context copied into the planner task.
   camera_panel.origin.set('voice')
   try:
    await ws.send_json({'phase':'transcribing'})
    # Only a limit result or a confirmed sentence from this capture can win.
    if in_flight is not None:text=await in_flight
    if text is None:text=await transcribe(samples)
    if generation!=cancel_generation or getattr(s,'revision',0)!=revision:return
    # Snapshot the UI at VAD end. A late result must not exit a newer session.
    reset=state_reset.command(text)
    requested=None if reset else performance_command(text or "")
    # Both routes retain the microphone permission check. Only explicit roles can skip planning.
    switch_request=not reset and lead_switch.voice_request(text)
    if switch_request or reset or requested or (mode and exit_fullscreen(text)):
     allowed=await asyncio.to_thread(command_voiceprint.allows,samples)
     if generation!=cancel_generation or getattr(s,'revision',0)!=revision or s.closed:return
     reply={'phase':'listening','ignored':True}
     if allowed and (reset=='world' or switch_request or (reset=='camera' and camera_panel.match(s,text))):
      result=await message(sid,Message(text=text))
      if result.get('control')=='state_reset':
       await ws.send_json(dict(phase='listening',**result))
       return
      blocked=True;stats['submitted']+=1
      s.emit('transcript',text=text)
      await ws.send_json({'phase':'thinking','text':text,**result})
      return
     if allowed and reset:
      try:reply.update(state_reset.apply(s,reset))
      except HTTPException as exc:
       await ws.send_json({'error':exc.detail})
       return
     elif allowed and requested:reply.update(set_performance_mode(s,requested))
     elif allowed and fullscreen==mode:reply.update(control='exit_fullscreen',fullscreen=mode)
     await ws.send_json(reply)
     return
    # Match commands on the whole utterance, never on a shortened prefix.
    original=text
    text=voice_cut(text) or text
    if not meaningful(text,getattr(s,'history',()),getattr(s,'language','zh')):
     await ws.send_json({'phase':'listening','ignored':True})
     return
    body=Message(text=text)
    if original!=text:body._voice_truncated=True
    if screen:body.screen=screen
    result=await message(sid,body);blocked=True;stats['submitted']+=1
    if s.closed:return
    s.emit('transcript',text=text)
    await ws.send_json({'phase':'thinking','text':text,**result})
   except asyncio.CancelledError:raise
   except HTTPException as exc:
    if exc.status_code!=409:raise
    await ws.send_json({'deferred':text})
   except Exception as e:
    s.emit('voice_error',error=type(e).__name__,detail=str(e))
    await ws.send_json({'error':'语音识别暂时未完成，请再说一次；也可输入文字。'})
   finally:
    busy=False
    release_idle()
  try:
   while not s.closed:
    data=await ws.receive()
    if s.closed:break
    if data['type']=='websocket.disconnect':break
    if data.get('text'):
     try:
      control=json.loads(data['text'])
      if isinstance(control,dict) and 'fullscreen' in control:
       mode=control['fullscreen']
       if type(mode) is not int or mode<0:raise ValueError()
       fullscreen=mode
       continue
      if isinstance(control,dict) and 'game_clip' in control:
       if game and game.current() and control.get('epoch')==epoch:
        await game.select(control['game_clip'],control.get('wait_for_end',False),control.get('tail_ready',False))
       continue
      if not isinstance(control,dict) or not isinstance(control.get('blocked'),bool):raise ValueError()
      new_epoch=control.get('epoch')
      if type(new_epoch) is not int or not 0<=new_epoch<=0xffffffff:raise ValueError()
      if new_epoch<epoch:continue
      use_game=control.get('game') is True and not control['blocked']
      if use_game and (not game_message or getattr(s,'performance_mode',None)!='game'
                       or s.attachment!=control.get('attachment')):
       control['blocked']=True
       use_game=False
      if game and (not use_game or new_epoch!=epoch or not game.current()):
       game.close(control.get('reason') or 'gate')
       game=None
      if use_game and game is None:
       from .game_voice import GameInput
       cancel_generation+=1
       if pending and not pending.done():pending.cancel()
       release_idle()
       game_vad=await asyncio.to_thread(MeetingVAD,silence_blocks=6,pre_roll_blocks=4)
       if not s.closed and s.performance_mode=='game' and s.attachment==control.get('attachment'):
        game=GameInput(s,ws,new_epoch,game_vad,lambda:fullscreen,message,game_message,Message,stats)
       else:control['blocked']=True
      if control['blocked']!=blocked or new_epoch!=epoch:
       vad.reset()
       cache=None
       if not busy:release_idle()
      blocked=control['blocked'];epoch=new_epoch
      if blocked and busy and control.get('reason')=='waiting' and isinstance(control.get('screen'),str):
       screen=control['screen']
      if blocked and control.get('reason') in ('playback','muted'):
       cancel_generation+=1
       if pending and not pending.done():pending.cancel()
      s.emit('voice_gate',blocked=blocked,epoch=epoch,game=bool(game),reason=control.get('reason'),**stats)
      await ws.send_json({'control':'blocked','blocked':blocked,'epoch':epoch,'game_open':bool(game),**stats})
     except (json.JSONDecodeError,ValueError):
      await ws.send_json({'error':'收到无效的语音控制消息，已忽略；通话保持连接。'})
     continue
    raw=data.get('bytes',b'')
    if len(raw) not in (1600*2+4,4800*4+4):stats['discarded_blocks']+=1;continue
    capture_epoch=struct.unpack_from('<I',raw)[0]
    if game:
     if blocked or not game.current() or capture_epoch!=epoch:
      stats['discarded_blocks']+=1;continue
     pcm=np.frombuffer(raw,dtype='<i2',offset=4).astype(np.float32)/32768 if len(raw)==3204 else np.frombuffer(raw,dtype='<f4',offset=4)
     if not np.all(np.isfinite(pcm)):
      stats['discarded_blocks']+=1;continue
     stats['accepted_blocks']+=1
     await game.feed(pcm)
     continue
    async with vad_lock:
     if blocked or busy or capture_epoch!=epoch:
      stats['discarded_blocks']+=1;continue
     stats['accepted_blocks']+=1;was_active=vad.active
     # A director may pause between sentences in one instruction. Sample
     # the mode before onset and keep that endpoint until this take ends.
     if not was_active:
      vad.silence_blocks=10 if getattr(s,'performance_mode',None)=='director' else default_quiet
     pcm=np.frombuffer(raw,dtype='<i2',offset=4).astype(np.float32)/32768 if len(raw)==3204 else np.frombuffer(raw,dtype=np.float32,offset=4)
     if len(raw)==3204:pcm=resample_poly(pcm,3,1).astype(np.float32)
     ending_preview=preview if preview_parts is not None and preview_parts is vad.parts else None
     samples=await asyncio.to_thread(vad.feed,pcm)
     if s.closed:break
     ending_text=None
     if quiet_blocks and getattr(s,'performance_mode',None)=='dialogue':
      if not was_active and vad.active and getattr(vad,'parts',None):
       cache=SentenceCache(getattr(s,'revision',0))
      if cache is not None:
       # Silero can classify the final syllables as silence. Require quiet
       # PCM too, using the same RMS threshold as lastCaptureSound.
       quiet=np.mean(pcm*pcm)<=.008**2
       if samples is not None:
        # In vad mode the normal endpoint is the earliest submission time.
        # Never reuse a prefix at the hard 20 s cutoff.
        cache.quiet=cache.quiet+1 if quiet else 0
        cache.ended=(early_current() and cache.quiet>=quiet_blocks
                     and len(samples)<20*48000)
        if cache.ended and cache.complete(len(samples)//4800):
         ending_text=cache.text
       elif vad.active:
        if vad.silence and quiet:cache.quiet+=1
        elif cache.quiet:cache=SentenceCache(getattr(s,'revision',0))
        if commit_stable():continue
     else:cache=None
    if vad.active and not was_active:
     from . import idle
     import time
     s.last_seen=time.monotonic()
     if not hasattr(s, 'voice_captures'):s.voice_captures=set()
     s.voice_captures.add(ws)
     if getattr(getattr(s,'playout',None),'version',None):
      capture_flow=s.playout
      capture_flow.captures.add(ws)
      capture_flow.yield_pending()
     else:
      idle.interrupt('voice_onset');s.idle_hold_until=time.time()+25
     await ws.send_json({'phase':'capturing'})
    if samples is None:
     parts=getattr(vad,'parts',None)
     if vad.active and parts and not lock.locked() and (preview is None or preview.done()):
      # One cumulative check during the pause if the last voiced block is
      # missing or the last two active previews did not yet agree.
      confirm=bool(early_current() and cache.should_confirm(vad,quiet_blocks))
      if confirm or (not vad.silence and len(parts)%7==0):
       if confirm:cache.checking=True
       preview_parts=parts
       preview=asyncio.create_task(check_partial(np.concatenate(parts),parts,epoch,
                                   getattr(s,'revision',0),cache,confirm))
     continue
    finish_capture(samples,text=ending_text,in_flight=None if ending_text else ending_preview)
  except WebSocketDisconnect:pass
  finally:
   release_idle()
   if game and not s.closed:
    game.close('disconnected')
    await asyncio.gather(*game.tasks,return_exceptions=True)
   if preview is not None and not preview.done():
    preview.cancel()
    await asyncio.gather(preview,return_exceptions=True)
   # The recognizer may itself be closing this call following a voice command.
   # Do not cancel its session cleanup when the socket disconnects.
   if pending and not pending.done() and not s.closed:
    pending.cancel()
    try:await pending
    except asyncio.CancelledError:pass
   s.sockets.discard(ws)
   s.emit('voice_closed',**stats)
