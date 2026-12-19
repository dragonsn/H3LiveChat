"""Regression for resume2. Run from an isolated runtime/<copy> with app, static, characters, runtime/asr.
--sid selects an isolated, previously closed session. --live uses only a new test session on idle 8870.
"""
import argparse, asyncio, json, os, socket, time, wave
from pathlib import Path
import httpx
from playwright.async_api import async_playwright

args=argparse.ArgumentParser()
args.add_argument('--baseline',action='store_true')
args.add_argument('--live',action='store_true')
args.add_argument('--sid')
opts=args.parse_args()
root=Path(__file__).resolve().parents[1]
start=time.monotonic()

def log(*a):
    print(f'{time.monotonic()-start:.2f}',*a,flush=True)

async def run(base,server=None):
    wav=root/'runtime/resume3-silence.wav'
    with wave.open(str(wav),'wb') as f:
        f.setparams((1,2,48000,0,'NONE','NONE'))
        f.writeframes(bytes(48000*2*10))
    async with httpx.AsyncClient(base_url=base,trust_env=False,timeout=12) as api, async_playwright() as pw:
        browser=await pw.chromium.launch(channel='chrome',headless=True,args=[
            '--mute-audio','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream',
            f'--use-file-for-fake-audio-capture={wav}'])
        ctx=await browser.new_context(permissions=['microphone'])
        page=await ctx.new_page()
        page.set_default_timeout(15000)
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        counts={'create':0,'resume':0,'snap':0,'sse':0,'ws':0,'injected':0}
        def response(r):
            path=r.url.split('?')[0]
            if '/api/sessions' not in path:return
            if path.endswith('/sessions'):counts['create']+=1
            elif path.endswith('/resume'):counts['resume']+=1
            elif path.endswith('/events'):counts['sse']+=1
            elif '?lite=1' in r.url:counts['snap']+=1
            else:return
            if '?lite=1' not in r.url or r.status>=400:log(r.status,r.url.split('/api/')[-1])
        page.on('response',response)
        def ws(_):
            counts['ws']+=1
        page.on('websocket',ws)
        online="window.h3?.session && h3.connection.status==='online' && h3.connection.events==='open'"
        joined=online+" && h3.active && h3.connection.voice==='open' && h3.voiceStats.sent>2"
        async def stats(label):
            result=await page.evaluate("""() => {
              const m=callDiagnostics.marks, n=name=>m.filter(x=>x.name===name).length;
              return {sid:h3.session,attach:m.filter(x=>x.source==='call_attach').length,
                retry:n('connection_retry'),restored:n('connection_restored'),banner:window.banner,
                sent:h3.voiceStats.sent,status:h3.connection.status,events:h3.connection.events,voice:h3.connection.voice};
            }""")
            log(label,counts,result,errors)
            return result
        sid=None
        try:
            if opts.live:
                h=(await api.get('/api/health')).json()
                assert h['active_sessions']==0 and h['tela'].get('sleeping'),'busy'
            if opts.sid:
                assert (await api.get('/api/sessions/'+opts.sid+'?lite=1')).status_code==410
                await page.add_init_script("localStorage.setItem('h3-einstein-session',"+json.dumps(opts.sid)+")")
            async def stale(route):
                counts['injected']+=1
                await route.fulfill(status=410,json={'detail':'closed'})
            if server:
                # No rendering engine in the isolated copy.
                await page.route('**/idle/next',lambda route:route.fulfill(status=204))
                await page.route('**/api/sessions/*?lite=1',stale)
            await page.goto(base+('/?idlePrefetch=0' if server else '/'))
            await page.wait_for_function(online)
            sid=await page.evaluate('h3.session')
            log(browser.version,await page.evaluate('h3.build'),sid,await page.evaluate('h3.language'))
            assert not opts.sid or opts.sid==sid
            if opts.sid:
                s=server.sessions[sid]
                turns=server.published_history(s.events)
                if turns:
                    assert await page.locator('#transcript').text_content()==(turns[-1].get('user') or '—')
                    assert await page.locator('#reply').text_content()==(turns[-1].get('reply') or '')
                assert await page.evaluate('h3.player.revision')==s.revision
                log('verified restored player revision',s.revision,'history turns',len(turns))
            await page.click('#join')
            await page.wait_for_function(joined)
            await page.evaluate("""() => {window.banner=[];const el=document.querySelector('#error');
              new MutationObserver(()=>{if(el.textContent && banner.at(-1)!==el.textContent)banner.push(el.textContent)})
              .observe(el,{childList:true,subtree:true,characterData:true})}""")
            t=time.monotonic()
            initial=await stats('joined')
            if opts.baseline:
                await asyncio.sleep(9.5)
                assert (await stats('baseline'))['attach']>=6
                return
            if server:
                await page.route('**/api/sessions/*?lite=1**',stale)
                await asyncio.sleep(9.5)
                await page.unroute('**/api/sessions/*?lite=1**',stale)
                assert counts['injected']>=3
                await stats('persistently stale snapshot')
                async def failed(route):
                    await route.fulfill(status=503,json={})
                await page.route('**/api/sessions/*?lite=1**',failed,times=1)
            await asyncio.sleep(max(0,t+61-time.monotonic()))
            stable=await stats(f'stable {time.monotonic()-t:.1f}s')
            assert stable['attach']==counts['create']+counts['resume']==counts['sse']==counts['ws']==1
            assert not stable['banner'] and not stable['retry'] and not stable['restored'] and not errors
            assert await page.evaluate(joined) and stable['sent']>initial['sent']
            if server:
                await server.close_session(sid,'client')
            else:
                await ctx.set_offline(True)
                await asyncio.sleep(1.6)
                await ctx.set_offline(False)
            await page.wait_for_function(joined+" && callDiagnostics.marks.some(m=>m.name==='connection_restored')")
            after=await stats('recovered')
            await asyncio.sleep(61 if server else 13)
            final=await stats('post recovery')
            assert final['sid']==sid and final['restored']==1 and final['attach']==1+int(bool(server))
            assert counts['create']+counts['resume']==final['attach'] and counts['sse']==counts['ws']==2
            assert final['sent']>after['sent'] and await page.evaluate(joined) and not errors
            assert len(final['banner'])==2
            log('PASS')
        finally:
            await browser.close()
            if sid and (server or counts['create']==1):
                await api.delete('/api/sessions/'+sid)

async def main():
    if opts.live:
        assert not opts.sid and not opts.baseline
        return await run('http://127.0.0.1:8870')
    import uvicorn
    os.environ.update(H3_MIC_ENABLED='1',H3_LLM_URL='http://127.0.0.1:1/v1')
    from test_reconnect import server,timeline
    sock=socket.socket()
    sock.bind(('127.0.0.1',0))
    web=uvicorn.Server(uvicorn.Config(server.app,lifespan='off',log_level='error',timeout_graceful_shutdown=1))
    task=asyncio.create_task(web.serve(sockets=[sock]))
    try:
        while not web.started:await asyncio.sleep(.02)
        await run('http://127.0.0.1:'+str(sock.getsockname()[1]),server)
    finally:
        web.should_exit=True
        await task
        timeline.flush()

asyncio.run(main())
