"""Real local-only Chromium, exact requested CDP shaping, no daily profile/hardware."""
import asyncio,json,os,time,wave,sys,base64,subprocess
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlparse
from playwright.async_api import async_playwright

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'evidence/acceptance'/datetime.now().strftime('%Y%m%d-%H%M%S');OUT.mkdir(parents=True)
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(ROOT/'tools/playwright')
LIMIT={'offline':False,'downloadThroughput':125000,'uploadThroughput':62500,'latency':120}
TEXTS=['今天工作有点累，陪我聊聊窗外的风景。','如果明天阳光很好，你想去哪里散步？','晚上准备听音乐放松，你喜欢什么感觉的旋律？']

async def main():
 wav=OUT/'silence.wav'
 with wave.open(str(wav),'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(48000);w.writeframes(bytes(48000*2*2))
 probe=ROOT/'runtime/acceptance-mic-probe.wav'
 subprocess.run(['ffmpeg','-y','-v','error','-i',str(ROOT/'evidence/stage-profile/before/isolated-1.mp4'),'-t','2.5','-vn','-ac','1','-ar','48000',str(probe)],check=True)
 result={'started_utc':datetime.now(timezone.utc).isoformat(),'limits':LIMIT,'rounds':[], 'polls':[], 'errors':[], 'checks':{},'microphone':'Chromium fake silent input; no physical hardware','speaker':'muted physical output; WebAudio analyser and video state measured'}
 async with async_playwright() as p:
  b=await p.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--disable-gpu','--disable-background-networking','--disable-sync','--no-first-run','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream',f'--use-file-for-fake-audio-capture={wav}'])
  c=await b.new_context(viewport={'width':1200,'height':1700},permissions=['microphone','camera'],record_video_dir=str(OUT/'raw-video'),record_video_size={'width':960,'height':1360})
  async def route(r):
   u=urlparse(r.request.url)
   if u.hostname!='127.0.0.1' or u.port not in (8870,8871):return await r.abort()
   await r.continue_()
  await c.route('**/*',route)
  await c.add_init_script('''const captureSource=AudioContext.prototype.createMediaStreamSource;AudioContext.prototype.createMediaStreamSource=function(stream){const input=captureSource.call(this,stream),mix=this.createGain();input.connect(mix);window.testMicCapture={ctx:this,mix};return mix};''')
  page=await c.new_page();page.on('pageerror',lambda e:result['errors'].append(str(e)))
  async def response(r):
   if '/api/sessions/' in r.url and r.request.method=='GET' and '/events' not in r.url:
    try:result['polls'].append({'url':r.url,'bytes':len(await r.body()),'status':r.status,'at':datetime.now(timezone.utc).isoformat()})
    except Exception:pass
  page.on('response',response)
  cdp=await c.new_cdp_session(page);await cdp.send('Network.enable');await cdp.send('Network.emulateNetworkConditions',LIMIT)
  try:
   for path in ['/','/static/app.js','/static/pcm-worklet.js']:
    r=await c.request.get('http://127.0.0.1:8870'+path);result['checks'][path]=r.status
   await page.goto('http://127.0.0.1:8870',wait_until='domcontentloaded',timeout=90000)
   await page.wait_for_function('window.h3?.connection.status==="online" && h3.player.current',timeout=120000)
   await page.locator('#join').click()
   await page.wait_for_function('h3.active && h3.connection.voice==="open" && callDiagnostics.marks.some(m=>m.name==="microphone_gate_ack"&&!m.blocked)',timeout=20000)
   await page.evaluate('''async()=>{window.testMicBuffer=await testMicCapture.ctx.decodeAudioData(await (await fetch('/media/acceptance-mic-probe.wav')).arrayBuffer())}''')
   await page.locator('#record').click();start=time.monotonic()
   for i,text in enumerate(TEXTS):
    target=start+i*30
    if target>time.monotonic():await asyncio.sleep(target-time.monotonic())
    before=await page.evaluate('callDiagnostics.marks.length')
    await page.locator('#input').fill(text);await page.locator('#send').click()
    await page.wait_for_function('(n)=>callDiagnostics.marks.slice(n).some(m=>m.name==="first_frame")',arg=before,timeout=30000)
    injection=await page.evaluate('''()=>{const s=testMicCapture.ctx.createBufferSource();s.buffer=testMicBuffer;s.connect(testMicCapture.mix);s.start();return {at_ms:performance.now(),duration_s:testMicBuffer.duration,method:'known Chinese audio injected before the actual microphone worklet during reply playback'}}''')
    await page.screenshot(path=str(OUT/f'round-{i+1}.png'))
    samples=[]
    for _ in range(6):
     samples.append(await page.evaluate('({at:performance.now(),muted:h3.player.current.entry.video.muted,time:h3.player.current.entry.video.currentTime,state:h3.player.state,sent:h3.voiceStats.sent})'))
     await asyncio.sleep(.2)
    await page.wait_for_function('(n)=>callDiagnostics.marks.slice(n).some(m=>m.name==="speech_end"&&m.sequence) && h3.player.drained && !h3.player.queue.length && h3.player.state!=="speech" && document.querySelector("#phase").textContent==="对方正在听"',arg=before,timeout=30000)
    marks=await page.evaluate('(n)=>callDiagnostics.marks.slice(n)',before)
    send=next(m for m in marks if m['name']=='input_submit');frame=next(m for m in marks if m['name']=='first_frame');sound=next((m for m in marks if m['name']=='first_sound'),None);end=next(m for m in reversed(marks) if m['name']=='speech_end' and m.get('sequence'))
    row={'round':i+1,'text':text,'send':send,'first_frame':frame,'first_sound':sound,'end':end,'first_frame_s':(frame['at_ms']-send['at_ms'])/1000,'first_sound_s':(sound['at_ms']-send['at_ms'])/1000 if sound else None,'playback_samples':samples,'muted_false':all(not x['muted'] for x in samples),'time_progress':samples[-1]['time']>samples[0]['time']+.7,'mic_frames_during_playback':samples[-1]['sent']-samples[0]['sent'],'ending_state':await page.locator('#phase').inner_text()}
    states=await page.evaluate('callDiagnostics.states');since=datetime.fromisoformat(send['at_iso'].replace('Z','+00:00')).timestamp()*1000
    row['phases']=[x['phase'] for x in states if x['at']>=since];row['speech_injection']=injection
    row['state_cycle']=all(x in row['phases'] for x in ['thinking','speaking','listening'])
    result['rounds'].append(row);print('round',i+1,row['first_frame_s'],row['first_sound_s'],row['muted_false'],row['time_progress'],row['state_cycle'],flush=True)
    (OUT/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
   await asyncio.sleep(max(0,91-(time.monotonic()-start)))
   result['continuous_s']=time.monotonic()-start
   result['diagnostics']=await page.evaluate('callDiagnostics')
   result['session']=await page.evaluate('h3.session')
   events=[json.loads(x) for x in (ROOT/'runtime'/result['session']/'events.jsonl').read_text('utf-8').splitlines()]
   result['unexpected_voice_transcripts']=sum(e['event']=='transcript' for e in events)
   # Export the test artifact over the automation channel, not the user's capped
   # upload path. Media/API traffic remains throttled throughout the call.
   capture=await page.evaluate('''async()=>{const p=h3.player,r=p.recording;const duration=(performance.now()-r.started)/1000;await new Promise(done=>{r.recorder.onstop=done;r.recorder.stop()});p.recording=null;const blob=new Blob(r.chunks,{type:r.recorder.mimeType});const data=await new Promise(done=>{const f=new FileReader();f.onload=()=>done(f.result.slice(f.result.indexOf(';base64,')+8));f.readAsDataURL(blob)});return {duration_s:duration,bytes:blob.size,data,max_static_s:p.maxStatic}}''')
   (OUT/'canvas-audio-90s.webm').write_bytes(base64.b64decode(capture.pop('data')));result['recording']=capture
   # Refresh is explicitly required by acceptance, not used for recovery during the 90s.
   oldtext=await page.locator('#transcript').inner_text()
   # Exercise Safari's unresolved-play-Promise behavior without claiming an iOS
   # hardware test: actual native play/events still occur, the Promise never settles.
   await c.add_init_script('const nativePlay=HTMLMediaElement.prototype.play;HTMLMediaElement.prototype.play=function(){nativePlay.call(this).catch(()=>{});return new Promise(()=>{})}')
   await page.reload(wait_until='domcontentloaded',timeout=90000)
   await page.wait_for_function('window.h3?.connection.status==="online" && h3.player.current',timeout=120000)
   result['refresh_text_retained']=(await page.locator('#transcript').inner_text())==oldtext
   await page.locator('#join').click();await page.wait_for_function('h3.active&&h3.connection.voice==="open"',timeout=20000)
   result['refresh_join']=True
   n=await page.evaluate('callDiagnostics.marks.length')
   await page.locator('#input').fill('刚才聊得很开心，我们下次再接着聊。');await page.locator('#send').click()
   await page.wait_for_function('(n)=>callDiagnostics.marks.slice(n).some(m=>m.name==="speech_end"&&m.sequence)',arg=n,timeout=30000)
   result['refresh_reply']=True;result['unresolved_play_promise_pass']=True;result['refresh_diagnostics']=await page.evaluate('callDiagnostics')
  except Exception as e:
   result['errors'].append(str(e));print('FAILED',str(e),flush=True)
   try:result['diagnostics_at_failure']=await page.evaluate('window.callDiagnostics');await page.screenshot(path=str(OUT/'failure.png'))
   except Exception:pass
  finally:
   result['finished_utc']=datetime.now(timezone.utc).isoformat()
   result['poll_max_bytes']=max((r['bytes'] for r in result['polls']),default=0)
   notices=[m.get('message','') for d in [result.get('diagnostics',{}),result.get('refresh_diagnostics',{})] for m in d.get('marks',[]) if m['name'] in ('notice','player_error')]
   result['notices']=notices
   result['passed']=len(result['rounds'])==3 and all(r['first_frame_s']<=6 and r['muted_false'] and r['time_progress'] and r['first_sound'] and r['mic_frames_during_playback']==0 and r['state_cycle'] for r in result['rounds']) and not result['errors'] and not notices and result.get('continuous_s',0)>=90 and result.get('refresh_reply',False) and result['poll_max_bytes']<1024 and result.get('unexpected_voice_transcripts',1)==0
   (OUT/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
   video=page.video;await c.close();await video.save_as(str(OUT/'browser-90s.webm'));await b.close()
   print('RESULT',str(OUT),'PASSED',result['passed'],flush=True)

if __name__=='__main__':asyncio.run(main())
