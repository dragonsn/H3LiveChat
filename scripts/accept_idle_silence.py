import asyncio,json,os,time,base64
from pathlib import Path
from playwright.async_api import async_playwright
R=Path.cwd();O=R/'evidence/h3-idle'/str(int(time.time()));O.mkdir(parents=True,exist_ok=True);os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(R/'tools/playwright')
async def main():
 async with async_playwright() as p:
  b=await p.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--disable-gpu','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream','--use-file-for-fake-audio-capture='+str(R/'evidence/acceptance/20261212-081022/silence.wav')]);c=await b.new_context(permissions=['microphone','camera'],viewport={'width':1100,'height':1600},record_video_dir=str(O/'video'))
  await c.route('**/*',lambda r:r.continue_() if r.request.url.startswith('http://127.0.0.1:8870/') else r.abort())
  await c.add_init_script('const base=AudioContext.prototype.createMediaStreamSource;AudioContext.prototype.createMediaStreamSource=function(stream){const s=base.call(this,stream),mix=this.createGain();s.connect(mix);window.testCapture={ctx:this,mix};return mix}')
  page=await c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)));await page.goto('http://127.0.0.1:8870');await page.wait_for_function('window.h3?.connection.status==="online"&&h3.player.current',timeout=90000);await page.locator('#join').click();await page.wait_for_function('h3.active&&h3.connection.voice==="open"');await page.locator('#record').click()
  await page.evaluate('''async()=>{const buffer=await testCapture.ctx.decodeAudioData(await(await fetch('/media/acceptance-mic-probe.wav')).arrayBuffer());window.humGateCheck=null;const timer=setInterval(()=>{if(h3.player.current?.item.beat!=='hum')return;clearInterval(timer);const before=h3.voiceStats.sent;const src=testCapture.ctx.createBufferSource();src.buffer=buffer;src.connect(testCapture.mix);src.start();setTimeout(()=>window.humGateCheck={before,after:h3.voiceStats.sent,delta:h3.voiceStats.sent-before,method:'Chinese audio injected before microphone worklet during H3 humming'},2500)},50)}''')
  for i in range(9):
   await page.wait_for_timeout(10000);print(await page.evaluate('({state:h3.player.state,beat:h3.player.current?.item.beat,queue:h3.player.dynamicIdle?.beat,errors:callDiagnostics.errors})'),flush=True)
  await page.screenshot(path=str(O/'idle.png'))
  d=await page.evaluate('({diagnostics:callDiagnostics,session:h3.session,boundaries:h3.player.boundaryLog,humGateCheck:window.humGateCheck})');d['errors']=errors;(O/'probe.json').write_text(json.dumps(d,ensure_ascii=False,indent=2),'utf-8')
  data=await page.evaluate('''async()=>{const p=h3.player,r=p.recording;await new Promise(done=>{r.recorder.onstop=done;r.recorder.stop()});const blob=new Blob(r.chunks,{type:r.recorder.mimeType});return await new Promise(done=>{const f=new FileReader();f.onload=()=>done(f.result.split(';base64,')[1]);f.readAsDataURL(blob)})}''');(O/'idle-audio.webm').write_bytes(base64.b64decode(data));v=page.video;await c.close();await v.save_as(str(O/'browser.webm'));await b.close()
asyncio.run(main())
