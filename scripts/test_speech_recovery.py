"""Offline replay of rev 11 with the published MP4s and an early media end.

Chrome MediaSource exercises the single-element route. It does not emulate
WebKit's decoder. Serve only recorded media, never call a renderer.
"""
import argparse
import asyncio
import json
from pathlib import Path
import socket
import sys

from fastapi.responses import FileResponse, Response, StreamingResponse
from playwright.async_api import async_playwright
import uvicorn

from build_ui_v2 import LIVE
from test_loudness_route import SID, VOICE, server


async def replay(browser, args, mode):
    from app.media import fragment_mp4
    session = args.session
    records = [json.loads(line) for line in (session/'events.jsonl').read_bytes().splitlines()]
    turn = [d for d in records if d.get('revision') == 11]
    turn = turn[max(i for i,d in enumerate(turn) if d['event']=='user'):]
    anchor = next(d for d in turn if d['event']=='reanchor' and d['count']==14)
    folder = session.parent/'einstein-idle/einstein'
    idle = json.loads((folder/(anchor['clip']+'.json')).read_bytes())
    assert idle['parent']=='speech:39'
    app = server(args.src)
    # Keep the fixture's static assets and telemetry sink.
    stub = app.router.routes.pop()
    app.router.routes[:] = [r for r in app.router.routes if r.path != VOICE+'/events']
    events = asyncio.Queue()
    acks, errors, requests = [], [], []
    idle_ready = asyncio.Event()

    @app.get('/v2/')
    async def layout():
        return FileResponse(args.src/'static/v2.html')

    @app.post('/api/sessions')
    @app.get(VOICE)
    async def snapshot():
        # The poll must never unlock the UI on behalf of the player.
        return dict(id=SID, revision=11, cursor=0, preset='einstein', continuous_idle=True,
                    prompt='', turns=[], language='zh', drained=False, pending=7-len(acks))

    @app.get(VOICE+'/events')
    async def stream():
        async def send():
            yield ': online\n\n'
            while (event := await events.get()) is not None:
                yield 'data: '+json.dumps(event)+'\n\n'
        return StreamingResponse(send(), media_type='text/event-stream')

    @app.post(VOICE+'/played/{seq}')
    async def played(seq: int):
        acks.append(seq)
        return dict(ok=True)

    @app.post(VOICE+'/idle/next')
    async def next_idle(body: dict):
        if body.get('parent') != idle['parent']:
            return Response(status_code=204)
        assert body['version'] == idle['version']
        await idle_ready.wait()
        return idle

    @app.get(idle['url'])
    async def motion():
        return FileResponse(folder/(anchor['clip']+'.mp4'))

    @app.get(VOICE+'/segments/{seq}.mp4')
    async def media(seq: int, fragmented: bool=False, keyframes: bool=False):
        requests.append((seq, fragmented))
        path = session/f'{seq:04}.mp4'
        if fragmented:
            if seq==37:
                await asyncio.sleep(.08)  # let the element detach first on the broken build
            data = await asyncio.to_thread(fragment_mp4, path, keyframes)
            return Response(data, media_type='video/mp4')
        return FileResponse(path)

    app.router.routes.append(stub)
    page = await browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True)
    page.on('pageerror', lambda e: errors.append(str(e)))
    await page.add_init_script("""
        Object.defineProperty(navigator,'platform',{value:'MacIntel'});
        Object.defineProperty(navigator,'maxTouchPoints',{value:5});
        window.ManagedMediaSource=window.MediaSource;
    """)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        web = uvicorn.Server(uvicorn.Config(app,log_level='error',access_log=False,timeout_graceful_shutdown=1))
        task = asyncio.create_task(web.serve(sockets=[sock]))
        wait = page.wait_for_function
        try:
            while not web.started:
                if task.done():
                    await task
                await asyncio.sleep(.02)
            url = f'http://127.0.0.1:{sock.getsockname()[1]}'
            await page.goto(url+('/v2/' if mode=='late' else '/'))
            await wait("window.h3?.connection.status==='online' && h3.player.current",timeout=9000)
            assert await page.evaluate("()=>{h3.player.unlock();return h3.player.directAudio}")
            fields = 'event revision sequence character role text duration frames role_name final_segment segment_index segment_count shot_version continuous_audio compact_count'.split()
            for row in turn:
                if row is anchor:
                    break
                if row['event'] not in ('generating','segment','reanchor'):
                    continue
                seq = row.get('sequence')
                if row['event']=='generating' and seq==37:
                    await wait("h3.player.current?.item.sequence===36 && h3.player.speechStream.completed===36")
                    await page.evaluate("h3.player.speechStream.source.endOfStream()")
                if row['event']=='segment' and seq==37:
                    await wait("h3.player.current?.item.kind==='tail-breathe'")
                    await asyncio.sleep(.54)
                event = {k:row[k] for k in fields if k in row} if seq else row
                if row['event']=='segment':
                    event['url']=f'{VOICE}/segments/{seq}.mp4?revision=11'
                events.put_nowait(event)
                await asyncio.sleep(.06)
            events.put_nowait(anchor)
            if args.baseline:
                await wait("callDiagnostics.marks.filter(m=>m.name==='preparing'&&m.sequence===36).length>0",timeout=4000)
            else:
                await wait("h3.player.current?.item.sequence===39 && h3.player.current.firstFrame",timeout=23000)
                if mode=='stall':
                    await page.evaluate("Object.defineProperty(h3.player.directVideo,'ended',{get:()=>false})")
                await wait("document.getElementById('stop').disabled && document.getElementById('phase').textContent==='对方正在听'",timeout=16000)
                idle_ready.set()
                await wait("id=>h3.player.current?.item.id===id",arg=idle['id'],timeout=5000)
        finally:
            result = await page.evaluate("""()=>({
              phase:document.getElementById('phase').textContent, state:window.h3?.player.state,
              errorsUI:callDiagnostics.errors.slice(-3),connection:h3.connection,
              queue:window.h3?.player.queue.map(i=>i.sequence),
              marks:window.callDiagnostics?.marks.filter(m=>['speech_route','preparing','stream_fallback',
                'speech_end','clip_start','player_error','first_frame','speech_download'].includes(m.name))
            })""")
            result.update(acks=acks, errors=errors, requests=requests, browser=browser.version)
            print(mode,result['phase'],acks,errors,[m for m in result['marks'] if m['name'] in ('stream_fallback','player_error')],flush=True)
            if args.out:
                (args.out/(mode+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
            idle_ready.set()
            events.put_nowait(None)
            await page.close()
            web.should_exit=True
            await task
    if args.baseline:
        return
    expected = list(range(33,40))
    assert not errors and acks==expected and result['state']=='idle' and not result['queue']
    for name in ('clip_start','speech_end','first_frame'):
        items = [m for m in result['marks'] if m['name']==name and m.get('sequence')]
        assert [m['sequence'] for m in items]==expected,items
        assert all(m['media_time'] is not None for m in items),items
    assert not any(m['name']=='player_error' for m in result['marks']) or mode=='stall'
    assert (36,True) in requests and (36,False) not in requests


async def main(args):
    sys.path.insert(0,str(args.src.resolve()))
    if args.out:
        args.out.mkdir(parents=True,exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel='chrome',headless=True,
            args=['--disable-gpu','--autoplay-policy=no-user-gesture-required'])
        try:
            for mode in args.modes:
                await replay(browser,args,mode)
        finally:
            await browser.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--src',type=Path,default=LIVE)
    parser.add_argument('--session',type=Path,default=LIVE/'runtime/8865c2343c75')
    parser.add_argument('--out',type=Path)
    parser.add_argument('--baseline',action='store_true')
    parser.add_argument('--modes',nargs='+',default=['late','stall'])
    asyncio.run(main(parser.parse_args()))
