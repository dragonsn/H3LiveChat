"""Half-duplex input. Receive controls even while ASR is busy; reject old PCM epochs."""
import asyncio,json,os,re,struct,unicodedata
import numpy as np
from scipy.signal import resample_poly
from fastapi import WebSocket,WebSocketDisconnect,HTTPException
from .audio_input import MeetingVAD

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

def install(app,get_session,message,Message):
 async def warm_microphone():
  if os.getenv('H3_MIC_ENABLED','0')=='1':await mic.warmup()
 app.router.add_event_handler('startup',warm_microphone)
 app.router.add_event_handler('shutdown',mic.close)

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
  blocked=True;epoch=-1;busy=False;pending=None;cancel_generation=0
  stats={'accepted_blocks':0,'discarded_blocks':0,'submitted':0}
  # Only the v2 client opts in. Preview the current VAD buffer on the same
  # CPU recognizer. Never queue partials behind another session or publish
  # them to the conversation. The normal final pass owns submission.
  dictation=ws.query_params.get('dictation')=='1'
  preview=None
  screen=None
  capture_flow=None
  def release_idle():
   nonlocal capture_flow
   if capture_flow is not None:
    capture_flow.captures.discard(ws)
    capture_flow=None
  async def show_partial(parts,gate,revision):
   try:
    text=await transcribe(np.concatenate(parts))
    if (text and not blocked and not busy and gate==epoch and not s.closed
        and vad.active and vad.parts is parts and s.revision==revision):
     await ws.send_json({'partial':text,'epoch':gate,'revision':revision})
   except Exception:
    # Best effort only. Final recognition still reports its normal errors.
    pass
  async def recognize_utterance(samples,generation,revision):
   nonlocal busy,blocked
   try:
    await ws.send_json({'phase':'transcribing'})
    text=await transcribe(samples)
    if generation!=cancel_generation or getattr(s,'revision',0)!=revision:return
    if not meaningful(text,getattr(s,'history',()),getattr(s,'language','zh')):
     await ws.send_json({'phase':'listening','ignored':True})
     return
    body=Message(text=text)
    if screen:body.screen=screen
    result=await message(sid,body);blocked=True;stats['submitted']+=1
    if s.closed:return
    s.emit('transcript',text=text)
    await ws.send_json({'phase':'thinking','text':text,**result})
   except asyncio.CancelledError:raise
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
      if not isinstance(control,dict) or not isinstance(control.get('blocked'),bool):raise ValueError()
      new_epoch=control.get('epoch')
      if type(new_epoch) is not int or not 0<=new_epoch<=0xffffffff:raise ValueError()
      if new_epoch<epoch:continue
      if control['blocked']!=blocked or new_epoch!=epoch:
       vad.reset()
       if not busy:release_idle()
      blocked=control['blocked'];epoch=new_epoch
      if blocked and busy and control.get('reason')=='waiting' and isinstance(control.get('screen'),str):
       screen=control['screen']
      if blocked and control.get('reason') in ('playback','muted'):
       cancel_generation+=1
       if pending and not pending.done():pending.cancel()
      s.emit('voice_gate',blocked=blocked,epoch=epoch,reason=control.get('reason'),**stats)
      await ws.send_json({'control':'blocked','blocked':blocked,'epoch':epoch,**stats})
     except (json.JSONDecodeError,ValueError):
      await ws.send_json({'error':'收到无效的语音控制消息，已忽略；通话保持连接。'})
     continue
    raw=data.get('bytes',b'')
    if len(raw) not in (1600*2+4,4800*4+4):stats['discarded_blocks']+=1;continue
    capture_epoch=struct.unpack_from('<I',raw)[0]
    if blocked or busy or capture_epoch!=epoch:
     stats['discarded_blocks']+=1;continue
    stats['accepted_blocks']+=1;was_active=vad.active
    pcm=np.frombuffer(raw,dtype='<i2',offset=4).astype(np.float32)/32768 if len(raw)==3204 else np.frombuffer(raw,dtype=np.float32,offset=4)
    if len(raw)==3204:pcm=resample_poly(pcm,3,1).astype(np.float32)
    samples=await asyncio.to_thread(vad.feed,pcm)
    if s.closed:break
    if vad.active and not was_active:
     from . import idle
     import time
     s.last_seen=time.monotonic()
     if getattr(getattr(s,'playout',None),'version',None):
      capture_flow=s.playout
      capture_flow.captures.add(ws)
      capture_flow.yield_pending()
     else:
      idle.interrupt('voice_onset');s.idle_hold_until=time.time()+25
     await ws.send_json({'phase':'capturing'})
    if samples is None:
     if (dictation and vad.active and not vad.silence and len(vad.parts)%7==0
         and not lock.locked() and (preview is None or preview.done())):
      preview=asyncio.create_task(show_partial(vad.parts,epoch,s.revision))
     continue
    screen=getattr(s,'displayed',None)
    busy=True;vad.reset()
    pending=s.track(recognize_utterance(samples,cancel_generation,getattr(s,'revision',0)))
  except WebSocketDisconnect:pass
  finally:
   release_idle()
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
