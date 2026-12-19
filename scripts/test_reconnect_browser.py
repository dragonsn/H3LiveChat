"""Chrome integration test on loopback with previously published QA data, no live rendering."""
import asyncio
import json
import shutil
import socket
from test_reconnect import ROOT, server, director, timeline, lifecycle
from playwright.async_api import async_playwright
import uvicorn

repo = ROOT.parents[1]
out = repo/'docs/reconnect'
source = repo/'qa-records/reconnect/rowan'

def replay(s):
    # Replay two turns of the fictional Rowan fixture with its matching tail PNGs.
    for row in (source/'events.jsonl').read_text('utf8').splitlines():
        event = json.loads(row)
        if event['revision'] > 2:break
        kind = event.pop('event')
        if kind not in ('user','language','role_changed','reply_delta','segment','settings'):continue
        s.revision = event['revision']
        if kind=='segment':
            tail = s.directory/("%04d.tail.png" % event['sequence'])
            shutil.copyfile(source/tail.name,tail)
            director.commit(s,event['shot_version']-1,'rowan',event['director_prompt']['state'],tail)
        s.emit(kind,**event)

async def main():
    sock=socket.socket()
    sock.bind(('127.0.0.1',0))
    base='http://127.0.0.1:%s/?idlePrefetch=0'%sock.getsockname()[1]
    web=uvicorn.Server(uvicorn.Config(server.app,lifespan='off',log_level='error',timeout_graceful_shutdown=1))
    task=asyncio.create_task(web.serve(sockets=[sock]))
    while not web.started:await asyncio.sleep(.02)
    try:
        async with async_playwright() as pw:
            browser=await pw.chromium.launch(channel='chrome',headless=True,args=['--mute-audio'])
            print('Chrome',browser.version,'isolated uvicorn, recorded turns, GPU disabled')
            errors=[]
            async def visit(ctx):
                page=await ctx.new_page()
                page.set_default_timeout(10000)
                page.on('pageerror',lambda e: errors.append(str(e)))
                page.on('response',lambda r: print('HTTP',r.status,r.url.split('?')[0]) if r.status>=400 else None)
                await page.goto(base)
                await page.wait_for_function("window.h3?.connection.status==='online' && h3.session")
                return page
            ctx=await browser.new_context(viewport=dict(width=440,height=1100))
            page=await visit(ctx)
            sid=await page.evaluate('h3.session')
            assert await page.evaluate("h3.language==='en' && h3.player.character==='einstein' && h3.session===localStorage.getItem('h3-einstein-session')")
            print('PASS first visit Einstein/en')
            s=server.sessions[sid]
            await page.close()
            for _ in range(100):
                if sid not in server.sessions:break
                await asyncio.sleep(.03)
            assert sid not in server.sessions
            s.closed=False
            replay(s)
            s.closed=True
            s.emit('session_closed',reason='timeout')
            timeline.flush()
            for i in range(2):
                page=await visit(ctx)
                state=await page.evaluate("""()=>[h3.session,h3.player.character,h3.language,document.documentElement.lang,
                       h3.player.current?.item.shot_version,document.querySelector('#transcript').textContent,
                       document.querySelector('#reply').textContent,document.querySelector('#conversationPrevious').innerText]""")
                print('reopened',i+1,state[1:])
                assert state[:5]==[sid,'rowan','en-GB','en',3]
                assert state[5]=='Explain gravity in ten seconds.' and state[6].count('An apple falls')==1
                assert 'Good day' in state[7] and len(server.sessions[sid].history)==4
                assert server.sessions[sid].history_version==3
                if i==0:
                    await page.screenshot(path=out/'rowan.png',full_page=True)
                    await page.close()
            await page.reload()
            await page.wait_for_function("window.h3?.connection.status==='online' && h3.player.character==='rowan'")
            assert await page.evaluate('h3.session')==sid
            print('PASS pagehide/reopen, reload, same ID, both turns, no duplicate reply, tail v3')
            other=await browser.new_context()
            fresh=await visit(other)
            assert await fresh.evaluate('h3.session')!=sid
            assert await fresh.evaluate("h3.player.character==='einstein' && h3.language==='en' && document.getElementById('conversationCurrent').hidden")
            print('PASS separate browser profile Einstein/en, no shared history')
            await other.close()
            await ctx.close()
            legacy=await browser.new_context()
            await legacy.add_init_script("sessionStorage.setItem('h3-einstein-session','"+sid+"')")
            page=await visit(legacy)
            assert await page.evaluate("localStorage.getItem('h3-einstein-session')") == sid
            assert await page.evaluate("h3.player.character==='rowan'")
            await page.locator('#hangup').click()
            await page.wait_for_function('!h3.session')
            print('PASS migrated old sessionStorage and retained ID on manual hangup')
            await page.reload()
            await page.wait_for_function("window.h3?.connection.status==='online' && h3.player.character==='rowan'")
            assert await page.evaluate('h3.session')==sid
            await server.close_session(sid,'timeout')
            await page.wait_for_function('!h3.session')
            received=asyncio.Event()
            async def check_reply(s,text,verbatim):
                assert s.id==sid and s.cid=='rowan' and s.language=='en-GB'
                assert 'An apple falls' in s.history[-1]['content']
                assert s.history_version==director.load(s)['version']==3
                assert text=='And the apple?'
                received.set()
            server.reply=check_reply
            await page.evaluate("h3.submit('And the apple?')")
            await asyncio.wait_for(received.wait(),3)
            print('PASS same-page submit after server timeout, next /messages received Rowan context')
            await browser.close()
            assert not errors,errors
            print('PASS no browser JS errors')
    finally:
        web.should_exit=True
        await task
        timeline.flush()

asyncio.run(main())
