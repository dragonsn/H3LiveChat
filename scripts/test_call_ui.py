import asyncio,json,time
from pathlib import Path
from urllib.parse import urlparse
from playwright.async_api import async_playwright
R=Path(__file__).resolve().parents[1];E=R/'evidence/ui-voice';E.mkdir(exist_ok=True)
async def main():
 async with async_playwright() as p:
  b=await p.chromium.launch(channel='chrome',headless=False,args=['--disable-background-networking','--disable-sync','--no-first-run'])
  c=await b.new_context(viewport={'width':1200,'height':1050},permissions=['microphone','camera'],record_video_dir=str(E/'desktop'))
  async def route(r):
   u=urlparse(r.request.url)
   if u.hostname=='127.0.0.1' and u.port in (8870,8871):await r.continue_()
   else:await r.abort()
  await c.route('**/*',route);page=await c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
  await page.goto('http://127.0.0.1:8870');await page.wait_for_function('document.querySelector("#character").options.length===4');await page.wait_for_timeout(1500)
  await page.locator('#join').click();await page.wait_for_timeout(5000)
  (E/'devices-desktop.json').write_text(json.dumps(await page.evaluate('callDiagnostics'),ensure_ascii=False,indent=2),encoding='utf-8');await page.screenshot(path=str(E/'desktop.png'),full_page=True)
  await page.locator('#record').click()
  for text in ['招招手并说你好，很高兴见到你。','换个衣服并说今天穿蓝色。']:
   await page.locator('#input').fill(text);await page.locator('#send').click()
   await page.wait_for_timeout(1500)
   for _ in range(120):
    state=await page.evaluate('({s:h3.player.state,drained:h3.player.drained,queue:h3.player.queue.length})')
    if state['s']=='speech':break
    await page.wait_for_timeout(1000)
   await page.screenshot(path=str(E/('wave.png' if '招' in text else 'outfit.png')),full_page=True)
   await page.wait_for_function('!document.querySelector("#stop").disabled',timeout=3000)
   await page.wait_for_function('document.querySelector("#stop").disabled',timeout=120000)
  await page.locator('#record').click();await page.wait_for_timeout(1000)
  sid=await page.evaluate('h3.session');data=await (await c.request.get('http://127.0.0.1:8870/api/sessions/'+sid)).json();(E/'actions.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
  (E/'browser-errors.json').write_text(json.dumps(errors));await page.locator('#hangup').click();await c.close();await b.close();print('desktop complete',errors,flush=True)
asyncio.run(main())
