"""Real UI send/playback, diagnostic verbatim input; no capture hardware."""
import asyncio,json,time,os
from urllib.parse import urlparse
from playwright.async_api import async_playwright
from scripts.native_ab import TEXTS,E
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(E.parents[1]/'tools/playwright')

async def main():
    async with async_playwright() as p:
        b=await p.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--disable-background-networking','--disable-sync','--no-first-run'])
        c=await b.new_context(viewport={'width':1200,'height':1000},record_video_dir=str(E/'browser'))
        async def route(r):
            u=urlparse(r.request.url)
            if u.hostname!='127.0.0.1' or u.port not in (8870,8871):return await r.abort()
            if u.path.endswith('/messages') and r.request.method=='POST':
                body=r.request.post_data_json;body.update(verbatim=True,seed=43)
                return await r.continue_(post_data=json.dumps(body,ensure_ascii=False))
            await r.continue_()
        await c.route('**/*',route)
        await c.add_init_script("navigator.mediaDevices.getUserMedia=async()=>{throw Error('TEST: capture hardware forbidden')}")
        page=await c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        await page.goto('http://127.0.0.1:8870')
        await page.wait_for_function('document.querySelector("#character").options.length===4')
        await page.locator('#input').fill(''.join(TEXTS))
        start=time.perf_counter();await page.locator('#send').click()
        try:
            await page.wait_for_function('h3.player.state==="speech"',timeout=90000)
            latency=time.perf_counter()-start
            await page.screenshot(path=str(E/'browser-speaking.png'),full_page=True)
            await page.wait_for_function('h3.player.startedReply && h3.player.state!=="speech"',timeout=30000)
        except Exception as e:latency=None;errors.append(str(e))
        sid=await page.evaluate('h3.session')
        d=await (await c.request.get('http://127.0.0.1:8870/api/sessions/'+sid)).json()
        state=await page.evaluate('({maxStatic:h3.player.maxStatic,errors:callDiagnostics.errors,devices:callDiagnostics.devices,boundaries:h3.player.boundaryLog})')
        (E/'browser-reply.json').write_text(json.dumps({'clip_start_latency_s':latency,'state':state,'errors':errors,'session':d,'input':'verbatim diagnostic route','audio_output':'muted at Chromium; generated file unchanged'},ensure_ascii=False,indent=2),encoding='utf-8')
        await c.request.delete('http://127.0.0.1:8870/api/sessions/'+sid)
        video=page.video;await c.close();await video.save_as(str(E/'browser-native-reply.webm'));await b.close()
        print('clip_start_latency_s',latency,'errors',errors,flush=True)
if __name__=='__main__':asyncio.run(main())
