"""Warm user-to-first-sound test in an isolated local-only browser."""
import asyncio,json,os,time
from pathlib import Path
from urllib.parse import urlparse
ROOT=Path(__file__).resolve().parents[1]
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(ROOT/'tools/playwright')
from playwright.async_api import async_playwright
async def main():
 async with async_playwright() as p:
  b=await p.chromium.launch(channel='chrome',headless=False,args=['--disable-background-networking','--disable-sync','--no-first-run'])
  c=await b.new_context(viewport={'width':1440,'height':1100})
  async def local(route):
   u=urlparse(route.request.url)
   if u.hostname=='127.0.0.1' and u.port in (8870,8871):await route.continue_()
   else:await route.abort()
  await c.route('**/*',local);page=await c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
  await page.goto('http://127.0.0.1:8870/?qa=1',wait_until='networkidle')
  await page.get_by_role('button',name='开始录制画面').click()
  await page.get_by_role('textbox',name='输入对话').fill('今天有点累，请用一句短话鼓励我。')
  await page.get_by_role('button',name='开始对话',exact=True).click()
  start=time.monotonic()
  while time.monotonic()-start<180:
   if await page.evaluate("h3.log.some(x=>x.type==='first_sound'&&x.kind==='speech')"):break
   await asyncio.sleep(.5)
  else:raise TimeoutError('No generated speech')
  await page.wait_for_timeout(5500)
  events=await page.evaluate('h3.log');sid=await page.evaluate('h3.session');state=await(await c.request.get(f'http://127.0.0.1:8870/api/sessions/{sid}')).json()
  await page.get_by_role('button',name='停止并保存录制').click()
  await page.get_by_role('button',name='开始录制画面').wait_for()
  report={'events':events,'server':state,'errors':errors,'latency_label':await page.locator('#latency').inner_text()}
  (ROOT/'evidence/warm-browser-latency.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(report['latency_label'],errors,flush=True)
  await page.screenshot(path=str(ROOT/'evidence/ui-warm-reply.png'),full_page=True)
  await page.get_by_role('button',name='结束本次对话').click();await c.close();await b.close()
asyncio.run(main())
