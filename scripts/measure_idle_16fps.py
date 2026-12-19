"""Exercise the deployed Web on a separate loopback port using drift5's fairy.

Requires an already warm, idle 8766. Does not own or stop the shared engine.
"""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys
import time

import httpx
from playwright.async_api import async_playwright
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / 'releases/latent-20261214-live'
OUT = ROOT / 'qa-records/idle-16fps' / time.strftime('%Y%m%d-%H%M%S')
ANCHOR = 'h3idle/archived-cast/2b47c4d64503eb5cb62faeff.tail'


async def run(count):
    os.environ.update(H3_SELFTEST='1', H3_CPU_PARTITION='0', H3_HANDOFF='latent',
        H3_EXTERNAL_LLM='1', H3_CONTINUATION_STEPS='4', H3_HEAD_FRAMES='100',
        H3_DIALOGUE_STEPS='3', H3_WINDOW_MODE='chain124', H3_SUBTITLE_REPAIR='0',
        H3_TELA_URL='http://127.0.0.1:8766')
    sys.path.insert(0, str(LIVE))
    from app import server, director, lifecycle, idle, media, handoff
    lifecycle.LOCAL = False
    if '--baseline' in sys.argv:
        # Local control only. Reuse the long dialogue window and 24 fps muxer.
        handoff.IDLE_WINDOW = (*handoff.WINDOWS[124], media.FPS)
    async with httpx.AsyncClient(trust_env=False) as client:
        h = (await client.get(server.TELA + '/health')).json()
        assert h['ready'] and not (h['jobs_queued'] or h['jobs_in_progress'])
    data = (LIVE / 'handoff-cache' / (ANCHOR+'.safetensors')).read_bytes()
    assert hashlib.sha256(data).hexdigest() == '6f132250f95e44b3308a2a4518593e1ec0f33f39b3b0c4fcee39f6291fab0e68'
    shot = director.load()
    assert shot['fields']['name']=='Fairy' and shot['fields']['identity']=='Human, Fairy'
    OUT.mkdir(parents=True)
    print(OUT, flush=True)
    director.STATE = OUT / 'fairy.json'
    director.STATE.write_text(json.dumps(dict(shot, tail=ANCHOR+'.png')), 'utf8')
    events = []
    def log(name, start, **info):
        events.append(dict(name=name, start=start, end=time.time(), **info))

    def timed(obj, key):
        fn = getattr(obj,key)
        def sync(*args,**kwargs):
            t = time.time()
            try: return fn(*args,**kwargs)
            finally: log(key,t)
        async def observe(*args,**kwargs):
            t = time.time()
            result = await fn(*args,**kwargs)
            extra = {}
            if key=='render':
                extra = dict(timing=result['timing'], tela=result['job']['tela'],
                             queue=result['queue_observation'], job=result['job']['id'])
            if key=='command': extra = dict(usage=int(result))
            log(key,t,**extra)
            return result
        setattr(obj,key,observe if asyncio.iscoroutinefunction(fn) else sync)

    for obj,key in [(idle.guard,'ensure'),(media,'render'),(media,'command'),
                    (media,'publish_video'),(idle,'tail'),(handoff,'save')]:
        timed(obj,key)
    @server.app.middleware('http')
    async def watch(request,call_next):
        t = time.time()
        response = await call_next(request)
        if request.url.path.endswith('/idle/next'):
            log('next',t,status=response.status_code)
            print('next',response.status_code,round(time.time()-t,3),flush=True)
        return response

    web = uvicorn.Server(uvicorn.Config(server.app, host='127.0.0.1',port=18873,
                        log_level='warning',access_log=False))
    task = asyncio.create_task(web.serve())
    try:
        while not web.started:
            if task.done(): return await task
            await asyncio.sleep(.1)
        async with async_playwright() as p:
            browser = await p.chromium.launch(channel='chrome',headless=True,
                args=['--mute-audio','--autoplay-policy=no-user-gesture-required',
                      '--disable-background-timer-throttling'])
            ctx = await browser.new_context(viewport=dict(width=412,height=800))
            page = await ctx.new_page()
            page.on('pageerror',lambda err: print(err,flush=True))
            await page.goto('http://127.0.0.1:18873/')
            try:
                if '--record' in sys.argv:
                    (LIVE/'evidence').mkdir(exist_ok=True)
                    await page.wait_for_function("window.h3?.player.lastEndpoint",timeout=30000)
                    await page.evaluate('h3.player.startRecording()')
                await page.wait_for_function("""n=>window.callDiagnostics?.marks.filter(
                    m=>m.media_event==='playing'&&m.url?.startsWith('einstein/')).length>=n""",
                    arg=count, timeout=1000*(count*7+20))
                await asyncio.sleep(1)
                if '--record' in sys.argv:
                    await page.evaluate("h3.player.stopRecording('idle16-'+h3.session)")
            finally:
                result = await page.evaluate("""()=>({sid:h3.session,build:h3.build,
                    prefetch:h3.idlePrefetch,origin:performance.timeOrigin,
                    errors:callDiagnostics.errors,marks:callDiagnostics.marks})""")
                result['chrome']=browser.version
                (OUT/'browser.json').write_text(json.dumps(result,indent=2),'utf8')
                print(result['sid'],result['errors'],flush=True)
                await page.evaluate("document.getElementById('hangup').click()")
                await asyncio.sleep(1)
                await ctx.close()
                await browser.close()
    finally:
        web.should_exit=True
        await task
        (OUT/'server.json').write_text(json.dumps(events,indent=2),'utf8')


if __name__=='__main__':
    asyncio.run(run(int(sys.argv[1]) if len(sys.argv)>1 and sys.argv[1].isdigit() else 10))
