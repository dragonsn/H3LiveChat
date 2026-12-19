"""404 self-healing and denied-microphone isolation, without restarting services."""
import asyncio,json,os,time
from pathlib import Path
from datetime import datetime,timezone
from urllib.parse import urlparse
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'evidence/acceptance'/('recovery-'+datetime.now().strftime('%Y%m%d-%H%M%S'));OUT.mkdir(parents=True)
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(ROOT/'tools/playwright')
async def main():
 result={'timeline':[],'errors':[],'method':'Local Chromium route returns 404 for one existing session; real API creates replacement. No service restart.'}
 def log(event,**data):result['timeline'].append({'event':event,'at':datetime.now(timezone.utc).isoformat(),**data})
 async with async_playwright() as p:
  b=await p.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--disable-gpu','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream','--disable-background-networking'])
  c=await b.new_context(viewport={'width':1200,'height':1700},permissions=['microphone','camera'],record_video_dir=str(OUT/'raw-video'))
  expired=None
  async def route(r):
   u=urlparse(r.request.url)
   if u.hostname!='127.0.0.1' or u.port not in (8870,8871):return await r.abort()
   if expired and u.path.startswith('/api/sessions/'+expired):
    log('injected_404',path=u.path);return await r.fulfill(status=404,content_type='application/json',body='{"detail":"会话不存在"}')
   await r.continue_()
  await c.route('**/*',route)
  await c.add_init_script('''const capture=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);window.denyMic=true;navigator.mediaDevices.getUserMedia=(x)=>x.audio&&denyMic?Promise.reject(new DOMException('Permission denied','NotAllowedError')):capture(x);''')
  await c.add_init_script('''const base=AudioContext.prototype.createMediaStreamSource;AudioContext.prototype.createMediaStreamSource=function(stream){const input=base.call(this,stream),mix=this.createGain();input.connect(mix);window.testCapture={ctx:this,mix};return mix};''')
  page=await c.new_page();page.on('pageerror',lambda e:result['errors'].append(str(e)))
  cdp=await c.new_cdp_session(page);await cdp.send('Network.enable');await cdp.send('Network.emulateNetworkConditions',{'offline':False,'downloadThroughput':125000,'uploadThroughput':62500,'latency':120})
  try:
   await page.goto('http://127.0.0.1:8870',wait_until='domcontentloaded');await page.wait_for_function('h3?.connection.status==="online"&&h3.player.current',timeout=90000)
   await page.locator('#join').click();await page.wait_for_function('h3.connection.microphone==="failed"')
   result['join_denied']={'button_enabled':await page.locator('#join').is_enabled(),'hint':await page.locator('#error').inner_text(),'active':await page.evaluate('h3.active')};log('microphone_denied',**result['join_denied'])
   await page.locator('#input').fill('今天想听你说一句轻松的话。');await page.locator('#send').click()
   await page.wait_for_function('callDiagnostics.marks.some(m=>m.name==="speech_end"&&m.sequence)&&h3.player.drained&&h3.player.state!=="speech"',timeout=30000)
   log('text_reply_after_denied_microphone');result['text_after_join_failure']=True
   await page.evaluate('window.denyMic=false');await page.locator('#mute').click();await page.locator('#join').click();await page.wait_for_function('h3.active&&h3.connection.voice==="open"')
   old=await page.evaluate('({session:h3.session,text:document.querySelector("#transcript").textContent,reply:document.querySelector("#reply").textContent,character:document.querySelector("#character").value,prompt:document.querySelector("#prompt").value})')
   expired=old['session'];log('expire_session',session=expired);start=time.monotonic()
   await page.wait_for_function('(old)=>h3.session&&h3.session!==old&&h3.connection.status==="online"&&h3.connection.voice==="open"&&document.querySelector("#error").textContent==="会话已恢复"',arg=expired,timeout=30000)
   new=await page.evaluate('({session:h3.session,text:document.querySelector("#transcript").textContent,reply:document.querySelector("#reply").textContent,character:document.querySelector("#character").value,prompt:document.querySelector("#prompt").value,notice:document.querySelector("#error").textContent})')
   result['recovered_s']=time.monotonic()-start;result['preserved']=all(old[k]==new[k] for k in ['text','reply','character','prompt']);result['notice']=new['notice'];log('session_recovered',**new,elapsed_s=result['recovered_s'])
   await page.screenshot(path=str(OUT/'restored.png'))
   n=await page.evaluate('callDiagnostics.marks.length');await page.locator('#input').fill('我们继续聊聊明天的安排。');await page.locator('#send').click()
   await page.wait_for_function('(n)=>callDiagnostics.marks.slice(n).some(m=>m.name==="speech_end"&&m.sequence)',arg=n,timeout=30000)
   result['reply_after_404']=True;log('reply_after_404_without_refresh')
   await page.wait_for_function('h3.player.drained&&h3.player.state!=="speech"',timeout=20000)
   await page.locator('#mute').click();await page.wait_for_timeout(500)
   n=await page.evaluate('callDiagnostics.marks.length')
   await page.evaluate('''async()=>{const b=await testCapture.ctx.decodeAudioData(await(await fetch('/media/acceptance-mic-probe.wav')).arrayBuffer());const s=testCapture.ctx.createBufferSource();s.buffer=b;s.connect(testCapture.mix);s.start()}''')
   await page.wait_for_function('(n)=>callDiagnostics.marks.slice(n).some(m=>m.name==="vad_end_received")',arg=n,timeout=15000)
   await page.wait_for_function('(n)=>callDiagnostics.marks.slice(n).some(m=>m.name==="first_sound")',arg=n,timeout=30000)
   result['microphone_reply']=True;result['microphone_transcript']=await page.locator('#transcript').inner_text();log('pcm16_microphone_reply',text=result['microphone_transcript'])
   result['diagnostics']=await page.evaluate('callDiagnostics')
   result['passed']=result['join_denied']['button_enabled'] and not result['join_denied']['active'] and result['text_after_join_failure'] and result['preserved'] and result['notice']=='会话已恢复' and result['reply_after_404'] and result['microphone_reply'] and not result['errors']
  except Exception as e:result['errors'].append(str(e));result['passed']=False;log('failure',detail=str(e));print(str(e),flush=True)
  finally:
   (OUT/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8');v=page.video;await c.close();await v.save_as(str(OUT/'recovery.webm'));await b.close();print(str(OUT),result.get('passed'),flush=True)
if __name__=='__main__':asyncio.run(main())
