import asyncio,json,os
from pathlib import Path
from urllib.parse import urlparse
from playwright.async_api import async_playwright
R=Path(__file__).resolve().parents[1];os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(R/'tools/playwright');E=R/'evidence/ui-voice'
async def main():
 async with async_playwright() as p:
  for channel in ['chrome','msedge']:
   b=await p.chromium.launch(channel=channel,headless=False,args=['--disable-background-networking','--disable-sync','--no-first-run','--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream',f'--use-file-for-fake-audio-capture={R}/runtime/mic-fixture.wav'])
   c=await b.new_context(viewport={'width':1200,'height':1050},record_video_dir=str(E/(channel+'-injected-mic')))
   async def route(r):
    u=urlparse(r.request.url)
    if u.hostname=='127.0.0.1' and u.port in (8870,8871):await r.continue_()
    else:await r.abort()
   await c.route('**/*',route);page=await c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
   await page.goto('http://127.0.0.1:8870');await page.wait_for_function('document.querySelector("#character").options.length===4');await page.locator('#join').click()
   await page.wait_for_function('document.querySelector("#transcript").textContent.includes("衣服")',timeout=120000)
   await page.wait_for_function('h3.player.state==="speech"',timeout=120000);await page.locator('#input').fill('笑一下');await page.locator('#send').click();assert '角色正在回答' in await page.locator('#error').inner_text();await page.wait_for_timeout(3500)
   await page.screenshot(path=str(E/(channel+'-mic-response.png')),full_page=True)
   sid=await page.evaluate('h3.session');s=await(await c.request.get('http://127.0.0.1:8870/api/sessions/'+sid)).json()
   (E/(channel+'-mic.json')).write_text(json.dumps({'method':'synthetic WAV injected as browser capture device, NOT physical microphone or phone','diagnostics':await page.evaluate('callDiagnostics'),'session':s,'errors':errors},ensure_ascii=False,indent=2),encoding='utf-8')
   await page.locator('#stop').click();await page.wait_for_timeout(1200);await page.locator('#hangup').click();await c.close();await b.close();print(channel,'capture -> VAD -> ASR -> H3 response',flush=True)
asyncio.run(main())
