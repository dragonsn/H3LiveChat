"""Play published H3 clips through the release SSE and MP4 endpoints in isolated Chrome."""
import argparse
import asyncio
import json
from pathlib import Path
import shutil
import socket
import tempfile
import uvicorn
from playwright.async_api import async_playwright
from regression_suite import ROOT, LIVE, sandbox, save


async def replay(base, source, stream, out, paced):
    from app import server
    records = json.loads((source/'render.json').read_bytes())
    clips = [c for c in records if c['file'].startswith(('goal-', 'enter_goal-'))]
    if not clips:
        clips = [c for c in records if c['file'].startswith('enter-')]
    assert 1 <= len(clips) <= 12 and sum(c['frames'] for c in clips) <= 60*24
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel='chrome', headless=True,
                                          args=['--autoplay-policy=no-user-gesture-required'])
        page = await browser.new_page(viewport=dict(width=390, height=844))
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        await page.goto(f'{base}/?idlePrefetch=0&speechStream={int(stream)}')
        await page.wait_for_function("window.h3?.session && h3.connection.status==='online'")
        sid = await page.evaluate("h3.session")
        s = server.sessions[sid]
        await page.evaluate('h3.player.unlock()')
        try:
            # Interrupt a plan after the first buffered window. The next
            # revision must discard the incomplete clip, including prefetch.
            s.sequence = 1
            s.emit('generating', sequence=1, segment_index=1, segment_count=2, role='head',
                   cutscene=True, continuous_audio=True, text='', character=clips[0]['guest']['id'])
            shutil.copyfile(source/clips[0]['file'], s.directory/'0001.mp4')
            s.emit('segment', sequence=1, segment_index=1, segment_count=2, role='head',
                   text='', character=clips[0]['guest']['id'], duration=clips[0]['duration'],
                   frames=clips[0]['frames'], shot_version=1, hold_visual=True, final_segment=False)
            await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='segment_received'&&m.sequence===1)")
            s.new_revision(s.cid, '')
            s.emit('cancelled', reason='playback')
            s.new_revision(s.cid, '')
            for index, clip in enumerate(clips, 1):
                s.sequence = index + 1
                role = 'head' if index == 1 else 'continuation'
                meta = dict(sequence=s.sequence, segment_index=index, segment_count=len(clips), role=role,
                            text=clip['text'], character=clip['guest']['id'])
                s.emit('generating', **meta, cutscene=True, continuous_audio=True)
                await asyncio.sleep(clip['render_s'] if paced else .12)
                shutil.copyfile(source/clip['file'], s.directory/f'{s.sequence:04d}.mp4')
                s.emit('segment', **meta, duration=clip['duration'], frames=clip['frames'],
                       shot_version=index, hold_visual=True, final_segment=index==len(clips))
                if index < len(clips):
                    await page.wait_for_function("n=>callDiagnostics.marks.some(m=>m.name==='segment_received' && m.sequence===n)", arg=s.sequence)
                    enqueued = await page.evaluate("callDiagnostics.marks.filter(m=>m.name==='enqueue_received').map(m=>m.sequence)")
                    # Never release an incomplete head or data from the interrupted revision.
                    if index<3:
                        assert not enqueued, enqueued
                    elif not paced:
                        assert enqueued==list(range(2,index+2)), enqueued
            await page.wait_for_function("n=>callDiagnostics.marks.some(m=>m.name==='speech_end'&&m.sequence===n)",
                                         arg=s.sequence, timeout=70000)
        finally:
            marks = await page.evaluate("""callDiagnostics.marks.filter(m=>['segment_received','enqueue_received',
                'first_sound','speech_end','clip_start','speech_route','player_error','stream_fallback',
                'backend_failure','speech_download','speech_reserve'].includes(m.name))""")
            save(out, dict(browser=browser.version, paced=paced, marks=marks, errors=errors))
            await browser.close()
        starts = [m for m in marks if m['name']=='clip_start' and m.get('kind')=='speech']
        assert not errors and not any(m['name']=='player_error' for m in marks), (errors, marks[-3:])
        assert [m['sequence'] for m in starts]==list(range(2, len(clips)+2)), starts
        approvals = [m for m in marks if m['name']=='segment_received' and m['sequence']>=2]
        enqueued = [m for m in marks if m['name']=='enqueue_received']
        assert [m['sequence'] for m in enqueued]==list(range(2,len(clips)+2)), enqueued
        assert enqueued[0]['at_ms']>=approvals[min(len(clips),3)-1]['at_ms']
        if len(clips)>3 and not paced:
            assert enqueued[0]['at_ms']<approvals[-1]['at_ms']
        elapsed = (max(m['at_ms'] for m in marks if m['name']=='speech_end')-starts[0]['at_ms'])/1000
        print(out, 'starts', len(starts), 'elapsed', round(elapsed, 3), 's', flush=True)
        assert abs(elapsed-sum(c['duration'] for c in clips)) < 1.0


async def main(args):
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        sandbox(Path(tmp), False)
        from app import server, timeline, providers
        shutil.copytree(LIVE/'static', server.ROOT/'static')
        motion = server.ROOT/'characters/motion'
        (motion/'einstein').mkdir()
        intro = args.source/'enter-1.mp4'
        shutil.copyfile(intro if intro.exists() else args.source/'enter_goal-1.mp4', motion/'einstein/breathe.mp4')
        save(motion/'manifest.json', {'einstein/breathe':dict(kind='breathe', character='einstein',
                                                            url='/characters/motion/einstein/breathe.mp4')})
        sock.bind(('127.0.0.1',0))
        web = uvicorn.Server(uvicorn.Config(server.app, lifespan='off', log_level='error', timeout_graceful_shutdown=1))
        task = asyncio.create_task(web.serve(sockets=[sock]))
        try:
            while not web.started:
                await asyncio.sleep(.05)
            base = f'http://127.0.0.1:{sock.getsockname()[1]}'
            for mode in args.routes:
                await replay(base, args.source, mode=='stream', args.source/f'chrome-{mode}.json', args.paced)
        finally:
            web.should_exit=True
            await task
            await providers.close()
            timeline.flush()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path)
    parser.add_argument('--routes', nargs='+', default=['stream','native'])
    parser.add_argument('--paced', action='store_true')
    asyncio.run(main(parser.parse_args()))
