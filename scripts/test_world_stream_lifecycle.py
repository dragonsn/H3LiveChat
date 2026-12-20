"""Exercise directed playback with real SSE, media, cancel and hangup on loopback.

Provide a folder of six enter-1.mp4 ... enter-6.mp4 clips. H3_TEST_RELEASE
selects the test build. No director calls, engine startup or production state.
"""
import argparse
import asyncio
from pathlib import Path
import shutil
import socket
import tempfile
from unittest.mock import AsyncMock, patch

import uvicorn
from playwright.async_api import async_playwright
from regression_suite import LIVE, sandbox, save


async def until(condition):
    async with asyncio.timeout(10):
        while not condition():
            await asyncio.sleep(.04)


async def exercise(browser, base, server, folder, case, cursors):
    old = case.endswith('-native')
    scenario = case.removesuffix('-native')
    errors = []
    page = await browser.new_page(
        viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True,
        user_agent='Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile Safari/604.1')
    page.on('pageerror', lambda error: errors.append(str(error)))
    await page.add_init_script("""window.ManagedMediaSource=window.MediaSource;
        localStorage.setItem('h3-v2-captions','1');""")
    await page.goto(f'{base}/v2/?idlePrefetch=0&speechStream={int(not old)}')
    page.set_default_timeout(12000)
    await page.wait_for_function("window.h3?.session && h3.connection.status==='online'")
    sid = await page.evaluate('h3.session')
    s = server.sessions[sid]
    await page.evaluate('h3.player.unlock()')
    s.new_revision(s.cid, '')
    origin = s.revision

    async def mark(name, seq=None):
        await page.wait_for_function("""([name,seq])=>callDiagnostics.marks.some(
          m=>m.name===name && (seq===null || m.sequence===seq))""", arg=[name, seq])

    def send(seq, index, count=6, rev=None, prepare_only=False):
        s.sequence = max(s.sequence, seq)
        data = dict(sequence=seq, revision=s.revision if rev is None else rev, segment_index=index,
                    segment_count=count, role='head' if index==1 else 'continuation',
                    character=s.cid, text=f'测试第{seq}段。')
        s.emit('generating', **data, continuous_audio=True, cutscene=True)
        if prepare_only:
            return
        path = s.directory/f'{seq:04d}.mp4'
        shutil.copyfile(folder/f'enter-{index}.mp4', path)
        if rev is None:
            s.pending[seq] = data
            s.pipeline_outstanding.add(seq)
        timing = {'at': 1000+index*12} if scenario=='slow' else {}
        s.emit('segment', **data, **timing, frames=119, duration=119/24, shot_version=seq,
               hold_visual=True, final_segment=index==count)

    async def disconnect():
        # End this client's SSE response, preserving the server session.
        previous = len(cursors[sid])
        s.force_sse_eof = True
        s.emit('settings')
        await mark('connection_restored')
        await until(lambda: len(cursors[sid]) > previous)
        assert cursors[sid][-1]>0, cursors[sid]

    async def assert_stopped():
        await page.wait_for_function("""()=>{
          const p=h3.player;
          return !p.queue.length&&!p.buffering&&!p.switching&&!p.interrupted&&
            !p.speechStream&&!p.speechDownloads.size&&p.state!=='speech'&&
            (!p.current?.item.sequence||p.current.held)&&
            !Array.from(p.pool.values()).some(e=>e.item.sequence&&!e.video.paused)&&
            !document.querySelector('#dialogue')?.innerText.trim();
        }""")
        assert not s.pending and not s.pipeline_outstanding, case

    try:
        if scenario in ('one','two'):
            count = 1 if scenario=='one' else 2
            send(1,1,count)
            await mark('first_frame',1)
            assert await page.evaluate("callDiagnostics.marks.find(m=>m.name==='cutscene_release').approved")==1
            if count==2:
                send(2,2,count)
            await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='speech_end'&&m.final_segment)", timeout=18000)
            started=await page.evaluate("callDiagnostics.marks.filter(m=>m.name==='clip_start'&&m.sequence).map(m=>m.sequence)")
            assert started==list(range(1,count+1)) and not errors
            await until(lambda:not s.pending)
            print('PASS',case,'starts',started,flush=True)
            return
        before = scenario in ('failure-before','stop-before','reconnect-before')
        if before:
            send(1,1,prepare_only=True)
            await mark('media_prefetch',1)
            assert not await page.evaluate("callDiagnostics.marks.some(m=>m.name==='enqueue_received')")
        if scenario=='reconnect-before':
            await disconnect()
        if scenario not in ('failure-before','stop-before'):
            send(1,1)
            await mark('first_frame',1)
            assert await page.evaluate("callDiagnostics.marks.filter(m=>m.name==='cutscene_release').map(m=>m.approved)")==[1]
            send(2,2)
            await mark('enqueue_received',2)
        if scenario in ('failure-before','gap','slow','stop-before'):
            expected=[] if before else [1]
            if scenario=='gap':
                send(4,4)
                await mark('event_dropped',4)
            elif scenario=='slow':
                send(3,3)
                send(4,4)
                send(5,5)
                await mark('enqueue_received',5)
                assert await page.evaluate("h3.player.queue.map(i=>i.sequence)")==[2,3,4,5]
                await page.click('#stop')
            elif scenario=='stop-before':
                await page.click('#stop')
            else:
                s.emit('error',stage='native_render',message='fixture failure')
                await mark('backend_failure')
            await until(lambda:s.revision>origin)
            await assert_stopped()
        else:
            send(3,3)
            await mark('enqueue_received',3)
            assert await page.evaluate("h3.player.queue.map(i=>i.sequence)") == [2,3]
            assert await page.evaluate("h3.player.current.item.text") == '测试第1段。'
            await page.wait_for_function("document.querySelector('#dialogue').innerText.includes('第1段')")
            expected=[1]
            send(4,4)
            await mark('enqueue_received',4)
            if scenario=='reconnect':
                await disconnect()
                # Re-delivery under a fresh SSE id must not enqueue twice.
                send(4,4,rev=origin)
            if scenario.startswith('reconnect'):
                send(5,5)
                send(6,6)
                await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='speech_end'&&m.sequence===6)", timeout=48000)
                expected=list(range(1,7))
                await until(lambda:not s.pending)
                enqueued=await page.evaluate("callDiagnostics.marks.filter(m=>m.name==='enqueue_received').map(m=>m.sequence)")
                assert enqueued==expected, enqueued
            else:
                send(5,5,prepare_only=scenario not in ('failure-last','stop-after-ready'))
                await mark('media_prefetch',5)
                if scenario in ('failure-last','stop-after-ready'):
                    send(6,6,prepare_only=scenario=='failure-last')
                    await mark('media_prefetch' if scenario=='failure-last' else 'enqueue_received',6)
                if scenario in ('stop','stop-after-ready','lost-stop','ack-lost'):
                    drop=scenario in ('lost-stop','ack-lost')
                    if drop:
                        async def lose(route):
                            if scenario=='ack-lost':
                                await route.fetch()
                            await route.abort()
                        await page.route('**/cancel',lose,times=1)
                    await page.evaluate("document.getElementById('stop').click()")
                    if drop:
                        await mark('connection_restored')
                        assert s.revision==origin+1, (s.revision,origin)
                    await until(lambda:s.revision>origin)
                elif scenario=='hangup':
                    await page.evaluate("document.getElementById('hangup').click()")
                    await until(lambda:s.closed)
                    await page.wait_for_function("!h3.session && h3.player.stopped")
                elif scenario in ('failure','failure-last'):
                    s.emit('error',stage='native_render',message='fixture failure')
                    await mark('backend_failure')
                    await until(lambda:s.revision>origin)
                elif scenario=='reenter':
                    await page.evaluate("h3.submit('进入新的天空群岛世界')")
                    await until(lambda:s.revision>origin)
                elif scenario=='replace':
                    s.new_revision(s.cid, '')
                    await page.wait_for_function('r=>h3.player.revision>r',arg=origin)
                else:
                    raise AssertionError(case)
                await assert_stopped()
                if not s.closed:
                    # Both the old approval and an obsolete error can arrive late.
                    send(5,5,rev=origin)
                    s.emit('error',revision=origin,stage='native_render',message='stale')
                    await asyncio.sleep(.25)
                    await assert_stopped()
        if scenario not in ('hangup','reconnect','reconnect-before'):
            if scenario not in ('reenter','replace'):
                s.new_revision(s.cid,'')
            for i in range(1,4):
                send(i+6,i,3)
            await mark('first_frame',7)
            await mark('enqueue_received',9)
            expected.append(7)
            assert await page.evaluate("h3.player.queue.map(i=>i.sequence)")==[8,9]
        await asyncio.sleep(.25)
        started=await page.evaluate("callDiagnostics.marks.filter(m=>m.name==='clip_start'&&m.sequence).map(m=>m.sequence)")
        assert started==expected, (case,started,expected)
        assert not errors and not await page.evaluate("callDiagnostics.marks.some(m=>m.name==='player_error')"), (case,errors)
        print('PASS',case,'starts',started,'SSE cursors',cursors[sid],flush=True)
    except Exception:
        print('FAIL',case,errors,await page.evaluate("""()=>({state:h3.player.state,revision:h3.player.revision,
           queue:h3.player.queue.map(i=>i.sequence),last:callDiagnostics.marks.filter(m=>m.name!=='media').slice(-12).map(m=>[m.name,m.sequence,m.reason]),
           dialogue:document.querySelector('#dialogue')?.innerText})"""),flush=True)
        raise
    finally:
        await page.close()
        await server.close_session(sid,'client')


async def main(args):
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        sandbox(Path(tmp),False)
        from app import server, timeline, providers
        shutil.copytree(LIVE/'static',server.ROOT/'static')
        motion=server.ROOT/'characters/motion'
        (motion/'einstein').mkdir()
        shutil.copyfile(args.source/'enter-1.mp4',motion/'einstein/breathe.mp4')
        save(motion/'manifest.json',{'einstein/breathe':dict(kind='breathe',character='einstein',
                                     url='/characters/motion/einstein/breathe.mp4')})
        cursors={}
        async def relay(scope,receive,send):
            if scope['path'].endswith('/events'):
                session=scope['path'].split('/')[-2]
                cursors.setdefault(session,[]).append(int(scope['query_string'].decode().split('=')[-1]))
                async def transmit(event):
                    if event['type']=='http.response.body' and getattr(server.sessions.get(session),'force_sse_eof',False):
                        server.sessions[session].force_sse_eof=False
                        await send(dict(type='http.response.body',body=b'',more_body=False))
                        raise asyncio.CancelledError()
                    await send(event)
                try:
                    return await server.app(scope,receive,transmit)
                except asyncio.CancelledError:
                    return
            return await server.app(scope,receive,send)
        sock.bind(('127.0.0.1',0))
        base=f'http://127.0.0.1:{sock.getsockname()[1]}'
        web=uvicorn.Server(uvicorn.Config(relay, lifespan='off', log_level='error', access_log=False,timeout_graceful_shutdown=2))
        task=asyncio.create_task(web.serve(sockets=[sock]))
        try:
            await until(lambda:web.started)
            with patch.object(server,'reply',AsyncMock()), patch.object(server.lifecycle,'release',AsyncMock()):
                async with async_playwright() as pw:
                    browser=await pw.chromium.launch(channel='chrome',headless=True,args=['--disable-gpu','--autoplay-policy=no-user-gesture-required'])
                    try:
                        for case in args.cases:
                            await exercise(browser,base,server,args.source,case,cursors)
                    finally:
                        await browser.close()
        finally:
            web.should_exit=True
            await task
            await providers.close()
            timeline.flush()


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('source',type=Path)
    parser.add_argument('--cases',nargs='+',default=['stop','stop-native','failure-before','failure','failure-native',
        'lost-stop','ack-lost','lost-stop-native','ack-lost-native','gap','slow','stop-before',
        'hangup','reenter','replace','reconnect-before','reconnect','one','two',
        'failure-last','failure-last-native','stop-after-ready','stop-after-ready-native'])
    asyncio.run(main(parser.parse_args()))

