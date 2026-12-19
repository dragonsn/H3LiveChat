"""Two separate real-browser paths, serial GPU work, exact CDP shaping.

A uses recorded Chinese speech injected before the real PCM worklet, VAD and
ASR. B denies capture and never joins. Neither path substitutes a video response.
"""
import asyncio,base64,json,os,re,subprocess,sys,time,wave
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlparse
from playwright.async_api import async_playwright

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'evidence/acceptance'/('h3-idle-preemption-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
OUT.mkdir(parents=True)
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(ROOT/'tools/playwright')
LIMIT=dict(offline=False,downloadThroughput=125000,uploadThroughput=62500,latency=120)
TEXTS=['今天想放松一下，陪我聊聊窗外的风景。','明天下午有空，你想去哪里走走？','聊完心情轻松多了，送我一句晚安吧。','今天的风很温柔，聊聊你喜欢的季节。','我想喝杯茶歇一歇，你觉得怎么样？']
INIT='''window.captureRequests=0;window.visibleErrors=[];window.testUnhandled=[];
addEventListener('unhandledrejection',e=>testUnhandled.push(String(e.reason)));
addEventListener('DOMContentLoaded',()=>{const e=document.querySelector('#error');
new MutationObserver(()=>{if(e.textContent)visibleErrors.push({at:Date.now(),text:e.textContent})}).observe(e,{childList:true,subtree:true,characterData:true})});
const capture=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
navigator.mediaDevices.getUserMedia=x=>{captureRequests++;return capture(x)};
const base=AudioContext.prototype.createMediaStreamSource;
AudioContext.prototype.createMediaStreamSource=function(stream){const input=base.call(this,stream),mix=this.createGain();input.connect(mix);window.testCapture={ctx:this,mix};return mix};'''

def now():return datetime.now(timezone.utc).isoformat()
async def run(p,mode):
 out=OUT/mode;out.mkdir()
 result=dict(mode=mode,started_utc=now(),limits=LIMIT,rounds=[],polls=[],media=[],errors=[],checks={},
   input_method='recorded Chinese audio -> actual worklet -> WS -> VAD -> ASR' if mode=='A' else 'text Send; no Join; getUserMedia prohibited',
   audio_measurement='unmuted HTML video, advancing clock, WebAudio RMS > .008; physical speaker muted')
 wav=out/'silence.wav'
 with wave.open(str(wav),'wb') as w:
  w.setnchannels(1);w.setsampwidth(2);w.setframerate(48000);w.writeframes(bytes(48000*4))
 inputs=[]
 if mode=='A':
  for seq in [1,3,4]:
   source=ROOT/'runtime/b671afe79c7e'/f'{seq:04}.mp4';dest=out/f'input-{seq}.wav'
   subprocess.run(['ffmpeg','-y','-v','error','-i',str(source),'-vn','-ac','1','-ar','48000',str(dest)],check=True)
   inputs.append(base64.b64encode(dest.read_bytes()).decode())
 b=await p.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--disable-gpu','--disable-background-networking','--disable-sync','--no-first-run','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream',f'--use-file-for-fake-audio-capture={wav}'])
 c=await b.new_context(viewport=dict(width=1200,height=1700),permissions=['microphone','camera'] if mode=='A' else [],record_video_dir=str(out/'raw-video'),record_video_size=dict(width=960,height=1360))
 async def route(r):
  u=urlparse(r.request.url)
  if u.hostname!='127.0.0.1' or u.port not in (8870,8871):return await r.abort()
  await r.continue_()
 await c.route('**/*',route);await c.add_init_script(INIT)
 if mode=='B':await c.add_init_script('navigator.mediaDevices.getUserMedia=()=>{captureRequests++;throw Error("文字验收禁止访问采集设备")}')
 page=await c.new_page();page.on('pageerror',lambda e:result['errors'].append(str(e)))
 async def response(r):
  path=urlparse(r.url).path
  if r.request.method!='GET':return
  if re.fullmatch(r'/api/sessions/[a-f0-9]+',path):
   try:result['polls'].append(dict(url=r.url,bytes=len(await r.body()),status=r.status,at=now()))
   except Exception:pass
  if '/segments/' in path:result['media'].append(dict(url=r.url,status=r.status,at=now()))
 page.on('response',response)
 cd=await c.new_cdp_session(page);await cd.send('Network.enable');await cd.send('Network.emulateNetworkConditions',LIMIT)
 try:
  for path in ['/','/static/app.js','/static/pcm-worklet.js']:
   result['checks'][path]=(await c.request.get('http://127.0.0.1:8870'+path)).status
  await page.goto('http://127.0.0.1:8870',wait_until='domcontentloaded',timeout=90000)
  await page.wait_for_function('window.h3?.connection.status==="online"&&h3.player.current',timeout=90000)
  if mode=='A':
   await page.locator('#join').click()
   await page.wait_for_function('h3.active&&h3.connection.voice==="open"&&callDiagnostics.marks.some(m=>m.name==="microphone_gate_ack"&&!m.blocked)',timeout=20000)
   await page.evaluate('''async chunks=>{window.testInputBuffers=[];for(const s of chunks){const a=Uint8Array.from(atob(s),x=>x.charCodeAt(0));testInputBuffers.push(await testCapture.ctx.decodeAudioData(a.buffer))}}''',inputs)
  else:
   await page.locator('#input').click() # Normal text user gesture; never Join.
  await page.locator('#record').click();await page.wait_for_function('h3.player.current?.item.id',timeout=60000);start=time.monotonic()
  for i in range(5):
   await asyncio.sleep(max(0,start+i*30-time.monotonic()))
   await page.wait_for_function('h3.player.state!=="speech"&&!h3.player.buffering&&!h3.player.queue.length',timeout=30000)
   # Wait for an actual in-progress idle GPU request, then submit through the UI.
   deadline=time.monotonic()+60
   while time.monotonic()<deadline:
    log=ROOT/'runtime/h3idle/events.jsonl'
    es=[json.loads(x) for x in log.read_text('utf-8').splitlines()] if log.exists() else []
    start_event=next((x for x in reversed(es) if x['event']=='idle_render_start'),None)
    if start_event and not any(x['at']>=start_event['at'] and x['event'] in ['idle_render_done','idle_yielded','idle_failed'] and x.get('id')==start_event['id'] for x in es):break
    await asyncio.sleep(.05)
   else:raise RuntimeError('No active idle render found; preemption not tested')
   result.setdefault('interrupted_jobs',[]).append(start_event)
   n=await page.evaluate('callDiagnostics.marks.length')
   if mode=='A':
    await page.wait_for_function('h3.connection.voice==="open"&&callDiagnostics.marks.filter(m=>m.name==="microphone_gate_ack").at(-1)?.blocked===false')
    await page.evaluate('''i=>{const s=testCapture.ctx.createBufferSource();s.buffer=testInputBuffers[i];s.connect(testCapture.mix);s.start();window.lastTestInput={start:performance.now(),duration:s.buffer.duration}}''',i)
   else:
    await page.locator('#input').press_sequentially(TEXTS[i],delay=50);await page.locator('#send').click()
   await page.wait_for_function('(n)=>callDiagnostics.marks.slice(n).some(m=>m.name==="first_frame")',arg=n,timeout=40000)
   await page.screenshot(path=str(out/f'round-{i+1}.png'))
   samples=[]
   for _ in range(6):
    samples.append(await page.evaluate('({at:performance.now(),muted:h3.player.current.entry.video.muted,time:h3.player.current.entry.video.currentTime,state:h3.player.state,src:h3.player.current.entry.video.currentSrc,sent:h3.voiceStats.sent,active:h3.active})'));await asyncio.sleep(.2)
   await page.wait_for_function('(n)=>callDiagnostics.marks.slice(n).some(m=>m.name==="speech_end"&&m.sequence)&&h3.player.drained&&!h3.player.queue.length&&h3.player.state!=="speech"&&document.querySelector("#phase").textContent==="对方正在听"',arg=n,timeout=30000)
   marks=await page.evaluate('(n)=>callDiagnostics.marks.slice(n)',n)
   send=next(m for m in marks if m['name']=='input_submit');frame=next(m for m in marks if m['name']=='first_frame');sound=next((m for m in marks if m['name']=='first_sound'),None)
   end=next(m for m in reversed(marks) if m['name']=='speech_end' and m.get('sequence'))
   since=datetime.fromisoformat(send['at_iso'].replace('Z','+00:00')).timestamp()*1000
   states=await page.evaluate('callDiagnostics.states');phases=[x['phase'] for x in states if x['at']>=since]
   row=dict(round=i+1,text=await page.locator('#transcript').inner_text(),send=send,first_frame=frame,first_sound=sound,end=end,
     first_frame_s=(frame['at_ms']-send['at_ms'])/1000,first_sound_s=(sound['at_ms']-send['at_ms'])/1000 if sound else None,
     samples=samples,muted_false=all(not x['muted'] for x in samples),time_progress=samples[-1]['time']>samples[0]['time']+.7,
     mic_frames_during_playback=samples[-1]['sent']-samples[0]['sent'],phases=phases,state_cycle=all(x in phases for x in ['thinking','speaking','listening']),
     notice=await page.locator('#error').inner_text())
   result['rounds'].append(row);print(mode,i+1,round(row['first_frame_s'],3),round(row['first_sound_s'] or 0,3),row['text'],row['state_cycle'],flush=True)
   (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
  await asyncio.sleep(max(0,91-(time.monotonic()-start)))
  result['continuous_s']=time.monotonic()-start
  result['session']=await page.evaluate('h3.session');result['diagnostics']=await page.evaluate('callDiagnostics');result['boundaries']=await page.evaluate('h3.player.boundaryLog')
  result['capture_requests']=await page.evaluate('captureRequests');result['visible_errors']=await page.evaluate('visibleErrors');result['unhandled']=await page.evaluate('testUnhandled');result['active']=await page.evaluate('h3.active')
  cap=await page.evaluate('''async()=>{const p=h3.player,r=p.recording;const duration=(performance.now()-r.started)/1000;await new Promise(done=>{r.recorder.onstop=done;r.recorder.stop()});p.recording=null;const blob=new Blob(r.chunks,{type:r.recorder.mimeType});const data=await new Promise(done=>{const f=new FileReader();f.onload=()=>done(f.result.slice(f.result.indexOf(';base64,')+8));f.readAsDataURL(blob)});return {duration_s:duration,bytes:blob.size,data}}''')
  (out/'canvas-audio-90s.webm').write_bytes(base64.b64decode(cap.pop('data')));result['recording']=cap
  events=[json.loads(x) for x in (ROOT/'runtime'/result['session']/'events.jsonl').read_text('utf-8').splitlines()]
  result['voice_transcripts']=[x['text'] for x in events if x['event']=='transcript']
  result['segments']=[x for x in events if x['event']=='segment']
  # Refresh + one new text request on the same path after the uninterrupted capture.
  old=await page.locator('#transcript').inner_text();await page.reload(wait_until='domcontentloaded')
  await page.wait_for_function('window.h3?.connection.status==="online"&&h3.player.current',timeout=90000)
  result['refresh_history_preserved']=(await page.locator('#transcript').inner_text())==old
  if mode=='A':
   await page.locator('#join').click();await page.wait_for_function('h3.active&&h3.connection.voice==="open"',timeout=20000)
  n=await page.evaluate('callDiagnostics.marks.length');await page.locator('#input').fill('我们接着聊，窗外现在很安静。');await page.locator('#send').click()
  await page.wait_for_function('(n)=>callDiagnostics.marks.slice(n).some(m=>m.name==="first_sound")',arg=n,timeout=30000)
  result['refresh_reply']=True;result['refresh_diagnostics']=await page.evaluate('callDiagnostics')
  await page.wait_for_function('h3.player.drained&&!h3.player.queue.length&&h3.player.state!=="speech"',timeout=30000)
 except Exception as e:
  result['errors'].append(str(e));print(mode,'FAILED',str(e),flush=True)
  try:result['failure_diagnostics']=await page.evaluate('window.callDiagnostics');await page.screenshot(path=str(out/'failure.png'))
  except Exception:pass
 finally:
  result['poll_max_bytes']=max((x['bytes'] for x in result['polls']),default=0)
  result['dropped']=[x for x in result.get('diagnostics',{}).get('marks',[]) if x['name']=='enqueue_dropped']
  result['passed']=len(result['rounds'])==5 and all(x['first_sound_s'] is not None and x['first_sound_s']<=6.5 and x['muted_false'] and x['time_progress'] and x['first_sound'] and x['state_cycle'] and not x['notice'] and x['mic_frames_during_playback']==0 for x in result['rounds']) and not result['errors'] and not result.get('visible_errors',[True]) and not result.get('unhandled',[True]) and not result['dropped'] and result.get('continuous_s',0)>=90 and result.get('refresh_reply',False) and result.get('refresh_history_preserved',False) and result['poll_max_bytes']<1024 and all(x==200 for x in result['checks'].values()) and len(result['media'])>=3 and all(x['status'] in (200,206) for x in result['media']) and (len(result.get('voice_transcripts',[]))==3 if mode=='A' else result.get('capture_requests',1)==0 and not result.get('active',True) and not result.get('voice_transcripts',[True]))
  result['finished_utc']=now();(out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
  video=page.video;await c.close();await video.save_as(str(out/'browser-90s.webm'));await b.close();print('RESULT',out,result['passed'],flush=True)
 return result['passed']

async def main():
 async with async_playwright() as p:
  for mode in ([sys.argv[1]] if len(sys.argv)>1 else ['A','B']):await run(p,mode)
if __name__=='__main__':asyncio.run(main())
