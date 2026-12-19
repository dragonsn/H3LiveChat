"""Isolated Playwright browser acceptance. Launch only when that browser path is authorized.

The page itself records its live canvas + Web Audio. Playwright additionally
records the whole viewport and takes UI screenshots; no offline video stitching.
"""
import asyncio
import json
import os
from pathlib import Path
import time
import sys
import subprocess
import httpx
from urllib.parse import urlparse

ROOT=Path(__file__).resolve().parents[1]
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(ROOT/'tools/playwright')

async def main():
    from playwright.async_api import async_playwright
    launch_start=None
    if '--cold' in sys.argv:
        launch_start=time.time()
        launcher=subprocess.Popen(['powershell.exe','-NoProfile','-File',str(ROOT/'scripts/start.ps1')],cwd=ROOT,creationflags=subprocess.CREATE_NO_WINDOW)
        async with httpx.AsyncClient(trust_env=False) as client:
            for _ in range(150):
                try:
                    r=await client.get('http://127.0.0.1:8870/api/characters',timeout=1)
                    if r.is_success:break
                except httpx.HTTPError:pass
                await asyncio.sleep(.2)
            else:raise RuntimeError('Web launcher failed')
    evidence=ROOT/'evidence';(evidence/'browser-viewport').mkdir(exist_ok=True)
    async with async_playwright() as p:
        browser=await p.chromium.launch(channel='chrome',headless=False,args=['--disable-background-networking','--disable-sync','--no-first-run'])
        context=await browser.new_context(viewport={'width':1440,'height':1100},
            record_video_dir=str(evidence/'browser-viewport'),record_video_size={'width':1440,'height':1100})
        async def local_only(route):
            u=urlparse(route.request.url)
            if u.hostname=='127.0.0.1' and u.port in (8870,8871):await route.continue_()
            else:await route.abort()
        await context.route('**/*',local_only)
        page=await context.new_page();errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        await page.goto('http://127.0.0.1:8870/?qa=1',wait_until='networkidle')
        await page.get_by_role('button',name='运行 90 秒现场验收').wait_for()
        await page.screenshot(path=str(evidence/'ui-ready.png'),full_page=True)
        await page.get_by_role('button',name='运行 90 秒现场验收').click()
        start=time.monotonic();before=False;after=False
        while time.monotonic()-start<380:
            text=await page.locator('#qa-status').inner_text()
            print(text,flush=True)
            cid=await page.evaluate("window.h3?.player.current?.item.character || ''")
            if not before and time.monotonic()-start>35 and cid=='einstein':
                await page.screenshot(path=str(evidence/'ui-character-before.png'),full_page=True);before=True
            if not after and time.monotonic()-start>85 and cid.startswith('guest-'):
                await page.screenshot(path=str(evidence/'ui-character-after.png'),full_page=True);after=True
            if text.startswith('已保存现场录屏'):break
            if '验收中断' in await page.locator('#status').inner_text():raise RuntimeError(text)
            await asyncio.sleep(10)
        else:raise TimeoutError('Browser acceptance did not finish')
        await page.screenshot(path=str(evidence/'ui-final.png'),full_page=True)
        if launch_start:
            events=await page.evaluate('h3.log')
            sound=[e for e in events if e['type']=='first_sound']
            cold={'process_start_epoch':launch_start,'method':'new app processes; OS file cache retained; browser first_sound + device latency estimate',
                'cold_to_ack_s':next((e['client_at']-launch_start+e.get('output_latency_s',0) for e in sound if e['kind']=='ack'),None),
                'cold_to_new_reply_s':next((e['client_at']-launch_start+e.get('output_latency_s',0) for e in sound if e['kind']=='speech'),None)}
            (evidence/'cold-browser.json').write_text(json.dumps(cold,indent=2))
        await page.get_by_role('button',name='结束本次对话').click()
        (evidence/'browser-errors.json').write_text(json.dumps(errors,ensure_ascii=False,indent=2),encoding='utf-8')
        await context.close();await browser.close()
        if errors:raise RuntimeError(errors)

if __name__=='__main__':asyncio.run(main())
