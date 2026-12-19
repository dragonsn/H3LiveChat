"""Fresh independent Chromium; localhost only, never opens an input device."""
import asyncio,json,os
from pathlib import Path
from urllib.parse import urlparse
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1]
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(ROOT/'tools/playwright')
async def main():
    async with async_playwright() as p:
        b=await p.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--disable-background-networking','--disable-sync','--no-first-run'])
        c=await b.new_context(viewport={'width':1200,'height':1000})
        async def local(route):
            u=urlparse(route.request.url)
            if u.hostname=='127.0.0.1' and u.port in (8870,8871):await route.continue_()
            else:await route.abort()
        await c.route('**/*',local)
        await c.add_init_script("navigator.mediaDevices.getUserMedia=async()=>{throw Error('TEST: device access forbidden')}")
        page=await c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        await page.goto('http://127.0.0.1:8870')
        await page.wait_for_function('document.querySelector("#character").options.length===4')
        await page.wait_for_timeout(2200)
        state=await page.evaluate('({phase:document.querySelector("#phase").textContent,player:h3.player.state,diagnostics:callDiagnostics})')
        await page.screenshot(path=str(ROOT/'evidence/latent-ab/ui-native.png'),full_page=True)
        (ROOT/'evidence/latent-ab/browser-smoke.json').write_text(json.dumps({'state':state,'errors':errors,'hardware_capture':'blocked by test'},ensure_ascii=False,indent=2),encoding='utf-8')
        print(state,errors)
        await c.close();await b.close()
if __name__=='__main__':asyncio.run(main())
