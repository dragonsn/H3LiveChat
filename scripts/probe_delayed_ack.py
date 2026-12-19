"""Force segment to arrive before its HTTP acknowledgement, with playback pending."""
import asyncio,json,os
from pathlib import Path
from datetime import datetime
from urllib.parse import urlparse
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'evidence/acceptance'/('delayed-ack-'+datetime.now().strftime('%Y%m%d-%H%M%S'));OUT.mkdir(parents=True)
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(ROOT/'tools/playwright')
async def main():
 result={'errors':[],'fault':'delay message HTTP acknowledgement 6.5 seconds; hold video play until acknowledgement received'}
 async with async_playwright() as p:
  b=await p.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--disable-gpu','--disable-background-networking'])
  c=await b.new_context(viewport=dict(width=1200,height=1700),record_video_dir=str(OUT/'raw-video'))
  async def route(r):
   u=urlparse(r.request.url)
   if u.hostname!='127.0.0.1' or u.port not in (8870,8871):return await r.abort()
   if u.path.endswith('/messages'):
    response=await r.fetch();await asyncio.sleep(6.5);return await r.fulfill(response=response)
   await r.continue_()
  await c.route('**/*',route)
  await c.add_init_script('''window.releaseSpeech=false;const play=HTMLMediaElement.prototype.play;HTMLMediaElement.prototype.play=function(){if(this.src.includes('/segments/')&&!releaseSpeech){window.heldVideo=this;return new Promise(()=>{})}return play.call(this)};navigator.mediaDevices.getUserMedia=()=>{throw Error('不允许采集设备')}''')
  page=await c.new_page();page.on('pageerror',lambda e:result['errors'].append(str(e)))
  cd=await c.new_cdp_session(page);await cd.send('Network.enable');await cd.send('Network.emulateNetworkConditions',dict(offline=False,downloadThroughput=125000,uploadThroughput=62500,latency=120))
  try:
   await page.goto('http://127.0.0.1:8870',wait_until='domcontentloaded')
   await page.wait_for_function('window.h3?.connection.status==="online"&&h3.player.current',timeout=90000)
   await page.locator('#input').fill('今天心情还不错，想和你聊一句。');await page.locator('#send').click()
   await page.wait_for_function('window.heldVideo&&h3.player.buffering',timeout=20000)
   result['before_ack']=await page.evaluate('({revision:h3.player.revision,queue:h3.player.queue.map(x=>x.sequence),buffering:!!h3.player.buffering,input:document.querySelector("#input").value})')
   await page.wait_for_function('document.querySelector("#input").value===""',timeout=10000)
   result['after_ack']=await page.evaluate('({revision:h3.player.revision,queue:h3.player.queue.map(x=>x.sequence),buffering:!!h3.player.buffering})')
   await page.evaluate('()=>{releaseSpeech=true;heldVideo.play().catch(()=>{})}')
   await page.wait_for_function('callDiagnostics.marks.some(m=>m.name==="first_sound")',timeout=15000)
   result['diagnostics']=await page.evaluate('callDiagnostics');result['notice']=await page.locator('#error').inner_text()
   result['passed']=result['before_ack']['queue']==result['after_ack']['queue'] and result['after_ack']['buffering'] and bool(result['after_ack']['queue']) and not result['errors'] and not result['notice']
   await page.screenshot(path=str(OUT/'played.png'))
  except Exception as e:result['errors'].append(str(e));result['passed']=False
  finally:
   (OUT/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8');v=page.video;await c.close();await v.save_as(str(OUT/'probe.webm'));await b.close();print(OUT,result.get('passed'),result['errors'],flush=True)
if __name__=='__main__':asyncio.run(main())
