import asyncio,json
from pathlib import Path
from urllib.parse import urlparse
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1]
async def main():
 async with async_playwright() as p:
  b=await p.chromium.launch(channel='chrome',headless=False,args=['--disable-background-networking','--disable-sync','--no-first-run'])
  c=await b.new_context(viewport={'width':1440,'height':1100});errors=[]
  async def local(route):
   u=urlparse(route.request.url)
   if u.hostname=='127.0.0.1' and u.port in (8870,8871):await route.continue_()
   else:await route.abort()
  await c.route('**/*',local);page=await c.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
  await page.goto('http://127.0.0.1:8870/?qa=1',wait_until='networkidle');await page.wait_for_timeout(6000)
  await page.screenshot(path=str(ROOT/'evidence/ui-smoke.png'),full_page=True)
  print(await page.locator('#status').inner_text(),errors)
  print(await page.evaluate('({state:h3.player.state, current:h3.player.current?.item.url, maxStatic:h3.player.maxStatic})'))
  await c.close();await b.close()
asyncio.run(main())
