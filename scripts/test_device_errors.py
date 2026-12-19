import asyncio,json,os
from pathlib import Path
from urllib.parse import urlparse
from playwright.async_api import async_playwright
R=Path(__file__).resolve().parents[1];E=R/'evidence/ui-voice';os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(R/'tools/playwright')
async def main():
 async with async_playwright() as p:
  b=await p.chromium.launch(channel='msedge',headless=False,args=['--disable-background-networking','--disable-sync','--no-first-run']);c=await b.new_context(permissions=['microphone','camera'],viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
  async def route(r):
   u=urlparse(r.request.url)
   if u.hostname=='127.0.0.1' and u.port in (8870,8871):await r.continue_()
   else:await r.abort()
  await c.route('**/*',route);page=await c.new_page();await page.goto('http://127.0.0.1:8870');await page.wait_for_function('document.querySelector("#character").options.length===4');await page.locator('#join').click();await page.wait_for_timeout(5000);await page.screenshot(path=str(E/'mobile-layout-emulated.png'),full_page=True)
  d=await page.evaluate('callDiagnostics');d['method']='Desktop Edge, real device access, phone viewport emulation; NOT iPhone Safari';(E/'edge-devices.json').write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8');await page.locator('#hangup').click()
  await c.clear_permissions();session=await c.new_cdp_session(page);info=await session.send('Target.getTargetInfo');await session.send('Browser.setPermission',{'permission':{'name':'microphone'},'browserContextId':info['targetInfo']['browserContextId'],'setting':'denied','origin':'http://127.0.0.1:8870'});await page.locator('#join').click();await page.wait_for_function('document.querySelector("#error").textContent.length>0',timeout=10000);err=await page.locator('#error').inner_text();assert '权限被拒绝' in err,err;(E/'permission-denied.json').write_text(json.dumps({'error':err},ensure_ascii=False),encoding='utf-8');await c.close();await b.close();print('Edge devices, mobile layout, permission denial verified')
asyncio.run(main())
