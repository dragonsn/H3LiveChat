"""No join, no capture permissions; capture the complete SSE-to-player chain."""
import asyncio,json,os,sys
from pathlib import Path
from datetime import datetime
from urllib.parse import urlparse
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'evidence/acceptance'/('text-probe-'+datetime.now().strftime('%Y%m%d-%H%M%S'));OUT.mkdir(parents=True)
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(ROOT/'tools/playwright')
async def main():
 result={'errors':[],'responses':[]}
 async with async_playwright() as p:
  b=await p.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--disable-gpu','--disable-background-networking'])
  c=await b.new_context(viewport={'width':1200,'height':1700},record_video_dir=str(OUT/'video'))
  await c.add_init_script('navigator.mediaDevices.getUserMedia=()=>{throw Error("Unexpected capture request in text-only mode")}')
  async def route(r):
   u=urlparse(r.request.url)
   if u.hostname!='127.0.0.1' or u.port not in (8870,8871):return await r.abort()
   await r.continue_()
  await c.route('**/*',route);page=await c.new_page();page.on('pageerror',lambda e:result['errors'].append(str(e)))
  page.on('response',lambda r:result['responses'].append({'url':r.url,'status':r.status}))
  cdp=await c.new_cdp_session(page);await cdp.send('Network.enable');await cdp.send('Network.emulateNetworkConditions',{'offline':False,'downloadThroughput':125000,'uploadThroughput':62500,'latency':120})
  try:
   await page.goto('http://127.0.0.1:8870',wait_until='domcontentloaded')
   if '--pending-refresh' in sys.argv:
    await page.wait_for_function('window.h3?.connection.status==="online"&&h3.player.current',timeout=90000)
   # Deliberately type while initial session/SSE setup is still in flight.
   await page.locator('#input').fill('今天想看看窗外的风景，陪我聊一句。');await page.locator('#send').click()
   if '--pending-refresh' in sys.argv:
    await page.wait_for_function('callDiagnostics.marks.some(m=>m.name==="event_received"&&m.event==="reply_delta")',timeout=10000)
    result['before_pending_refresh']=await page.evaluate('({session:h3.session,player_revision:h3.player.revision,diagnostics:callDiagnostics})')
    await page.reload(wait_until='domcontentloaded')
    await page.locator('#input').click()  # Fresh document needs a user gesture for audible autoplay; never Join.
    await page.wait_for_function('window.h3?.connection.status==="online"&&h3.player.current',timeout=90000)
    await page.wait_for_function('callDiagnostics.marks.some(m=>m.name==="enqueue_dropped"||m.name==="first_sound")',timeout=15000)
    result['pending_refresh']=await page.evaluate('({session:h3.session,player_revision:h3.player.revision,diagnostics:callDiagnostics})')
    return
   await page.wait_for_function('window.callDiagnostics?.marks.some(m=>m.name==="first_sound")',timeout=45000)
   result['first_played']=True
   await page.wait_for_function('h3.player.drained&&!h3.player.queue.length&&h3.player.state!=="speech"',timeout=30000)
   result['before_refresh']=await page.evaluate('({session:h3.session,active:h3.active,player_revision:h3.player.revision,diagnostics:callDiagnostics})')
   await page.reload(wait_until='domcontentloaded')
   await page.wait_for_function('window.h3?.connection.status==="online"&&h3.player.current',timeout=90000)
   await page.locator('#input').fill('现在轻松一点了，再说一句鼓励的话。');await page.locator('#send').click()
   await page.wait_for_function('callDiagnostics.marks.some(m=>m.name==="first_sound")',timeout=30000)
   result['second_played']=True
  except Exception as e:result['errors'].append(str(e));print('FAILED',str(e),flush=True)
  finally:
   result['final']=await page.evaluate('({session:h3?.session,active:h3?.active,player_revision:h3?.player.revision,diagnostics:window.callDiagnostics,notice:document.querySelector("#error").textContent})')
   await page.screenshot(path=str(OUT/'final.png'));(OUT/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8');v=page.video;await c.close();await v.save_as(str(OUT/'probe.webm'));await b.close();print(OUT,result.get('first_played'),result.get('second_played'),flush=True)
if __name__=='__main__':asyncio.run(main())
