"""Run in runtime/<copy> with release app, characters, static, runtime/asr. No GPU."""
import asyncio, os, socket, time, sys, wave
import uvicorn
from playwright.async_api import async_playwright
os.environ.update(H3_MIC_ENABLED='1',H3_LLM_URL='http://127.0.0.1:1/v1')
from test_reconnect import server, ROOT, lifecycle, timeline

async def main():
    incoming=asyncio.Queue()
    async def reply(s,text,verbatim):
        await incoming.put((s.id,text))
        s.done=True
    server.reply=reply
    sock=socket.socket()
    sock.bind(('127.0.0.1',0))
    base=f'http://127.0.0.1:{sock.getsockname()[1]}/?idlePrefetch=0'
    web=uvicorn.Server(uvicorn.Config(server.app,lifespan='off',log_level='error',timeout_graceful_shutdown=1))
    task=asyncio.create_task(web.serve(sockets=[sock]))
    while not web.started:await asyncio.sleep(.02)
    errors=[]
    wav=ROOT.parent/'voice-test.wav'
    if '--baseline' in sys.argv or '--deadline' in sys.argv:
        wav=ROOT/'silence.wav'
        with wave.open(str(wav),'wb') as f:
            f.setparams((1,2,48000,0,'NONE','NONE'))
            f.writeframes(bytes(48000*2*10))
    try:
        async with async_playwright() as pw:
            b=await pw.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream',f'--use-file-for-fake-audio-capture={wav}%noloop'])
            ctx=await b.new_context(permissions=['microphone'])
            page=await ctx.new_page()
            page.set_default_timeout(12000)
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.on('response',lambda r:print(r.request.method,r.status,r.url.split('/api/')[-1]) if '/api/sessions' in r.url and ('/resume' in r.url or '/events' in r.url or r.status>=400 or r.url.endswith('/sessions')) else None)
            online="window.h3?.session && h3.connection.status==='online' && h3.connection.events==='open'"
            joined=online+" && h3.active && h3.connection.voice==='open'"
            await page.goto(base)
            await page.wait_for_function(online)
            sid=await page.evaluate('h3.session')
            print(b.version,await page.evaluate('h3.build'),sid)
            async def speak(label):
                await page.locator('#join').click()
                await page.wait_for_function(joined)
                assert await page.evaluate("h3.session===localStorage.getItem('h3-einstein-session') && !callDiagnostics.marks.some(m=>m.name==='hangup')")
                user,text=await asyncio.wait_for(incoming.get(),12)
                assert user==sid and text
                print('PASS',label,'SSE + Join + WebSocket + worklet + VAD + ASR -> reply',user,text)
            s=server.sessions[sid]
            s.last_seen=time.monotonic()-lifecycle.TIMEOUT+1
            if '--baseline' in sys.argv or '--deadline' in sys.argv:
                await page.locator('#join').click()
                await page.wait_for_function(joined)
                watch=asyncio.create_task(lifecycle.watch(server.sessions,server.close_session))
                await asyncio.sleep(1.3)
                watch.cancel()
                print('after Join',await page.evaluate("[h3.session,h3.connection.status,document.querySelector('#phase').textContent]"))
                assert s.closed == ('--baseline' in sys.argv)
                return
            await speak('fresh')
            await page.close()
            for _ in range(100):
                if sid not in server.sessions: break
                await asyncio.sleep(.03)
            assert sid not in server.sessions
            restored=await server.resume_session(sid)
            s=server.sessions[sid]
            s.last_seen-=lifecycle.TIMEOUT+1
            watch=asyncio.create_task(lifecycle.watch(server.sessions,server.close_session))
            await asyncio.sleep(1.3)
            watch.cancel()
            assert sid not in server.sessions and s.events[-1].get('reason')=='timeout'
            r=await ctx.request.get(base.split('/?')[0]+'/api/sessions/'+sid)
            assert r.status==410
            print('closed snapshot HTTP 410')
            page=await ctx.new_page()
            page.set_default_timeout(12000)
            page.on('pageerror',lambda e:errors.append(str(e)))
            page.on('response',lambda r:print(r.request.method,r.status,r.url.split('/api/')[-1]) if '/api/sessions' in r.url and ('/resume' in r.url or '/events' in r.url or r.status>=400) else None)
            await page.goto(base)
            await page.wait_for_function(online)
            assert await page.evaluate('h3.session')==sid
            assert (await server.close(sid,restored['attachment']))['superseded']
            await speak('localStorage after watchdog timeout')
            await server.close_session(sid,'client')
            await page.wait_for_function(joined+" && callDiagnostics.marks.some(m=>m.name==='connection_restored')")
            assert await page.evaluate('h3.session')==sid and sid in server.sessions
            print('PASS concurrent client close recovers voice')
            await page.locator('#hangup').click()
            await page.wait_for_function('!h3.session')
            await asyncio.sleep(.8)
            assert sid not in server.sessions
            print('PASS manual hangup stays closed')
            await page.evaluate("localStorage.setItem('h3-einstein-session','ffffffffffff')")
            await page.reload()
            await page.wait_for_function(online)
            assert await page.evaluate('h3.session') not in (sid,'ffffffffffff')
            print('PASS missing ID fallback')
            new_sid=await page.evaluate('h3.session')
            async def gone(route):
                await route.fulfill(status=410,body='{}')
            async def closing(route):
                await route.fulfill(status=409,body='{}')
            await page.route('**/sessions/'+new_sid+'/resume',closing,times=1)
            await page.route('**/sessions/'+new_sid+'/messages',gone,times=1)
            await page.evaluate("h3.submit('Testing recovery')")
            assert await asyncio.wait_for(incoming.get(),3)==(new_sid,'Testing recovery')
            assert await page.evaluate(online+" && !callDiagnostics.marks.some(m=>m.name==='hangup')")
            print('PASS injected message 410 and transient resume 409, original SID, delivered once')
            await page.route('**/sessions/'+new_sid+'/resume',gone,times=1)
            await page.reload()
            await page.wait_for_function(online)
            assert await page.evaluate('h3.session')!=new_sid
            print('PASS injected resume 410 fallback')
            await b.close()
            assert not errors,errors
    finally:
        web.should_exit=True
        await task
        timeline.flush()

asyncio.run(main())

