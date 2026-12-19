"""Local Chrome with real MP4, fake mic and isolated HTTP, SSE and voice endpoints."""
import argparse
import asyncio
import json
from pathlib import Path
import socket

import uvicorn
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import FileResponse, StreamingResponse, Response
from fastapi.staticfiles import StaticFiles
from playwright.async_api import async_playwright
from test_system_volume import AUDIT, LIVE

SID = '012345abcdef'
VOICE = '/api/sessions/' + SID
# State is per page. A successful type write is not a physical route measurement.
PROBE = """
window.tracks=[];window.types=[];window.opens=0;
window.fakeSession={state:'active',value:'auto',get type(){return this.value},set type(v){
  if(v==='playback' && tracks.some(t=>t.readyState==='live'))window.unsafe=true;
  if(window.rejectType)throw new DOMException('unsupported','NotSupportedError');
  types.push(v);this.value=v;
}};
Object.defineProperty(navigator,'audioSession',{value:window.simulate?fakeSession:undefined});
const gum=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
navigator.mediaDevices.getUserMedia=async c=>{
 if(!c.audio)return gum(c);
 if(navigator.audioSession?.type==='playback')throw new DOMException('capture blocked','InvalidStateError');
 opens++;
 if(window.deny)throw new DOMException('denied','NotAllowedError');
 if(window.holdOpen)await new Promise(resolve=>window.resumeOpen=resolve);
 const stream=await gum(c);tracks.push(stream.getAudioTracks()[0]);return stream;
};
const list=navigator.mediaDevices.enumerateDevices.bind(navigator.mediaDevices);
navigator.mediaDevices.enumerateDevices=async()=>[
 ...(await list()).filter(d=>d.kind!=='audiooutput'),
 {kind:'audiooutput',deviceId:'dummy-id',label:'Test speaker'},
 {kind:'audiooutput',deviceId:'unavailable',label:'Test rejected'}
];
for(const proto of [HTMLMediaElement.prototype,AudioContext.prototype]){
 Object.defineProperty(proto,'sinkId',{get(){return this.testSink||''}});
 proto.setSinkId=async function(id){
  if(id==='unavailable')throw new DOMException('denied','NotAllowedError');
  this.testSink=id;
 };
}
window.live=()=>tracks.filter(t=>t.readyState==='live').length;
window.routes=()=>callDiagnostics.marks.filter(m=>m.name==='audio_session');
"""


def server(src):
    app = FastAPI()
    app.mount('/static', StaticFiles(directory=src/'static'))
    app.state.telemetry = []

    @app.get('/')
    async def index():
        return FileResponse(src/'static/index.html')

    @app.get('/loop.mp4')
    async def loop():
        return FileResponse(LIVE/'characters/motion/einstein/breathe.mp4')

    @app.get('/clip/{seq}.mp4')
    async def clip(seq: int):
        assert seq in (12, 13, 15)
        return FileResponse(LIVE/f'runtime/87579b24cca0/{seq:04}.mp4')

    @app.get(VOICE + '/events')
    async def events():
        async def stream():
            while True:
                yield ': ping\n\n'
                await asyncio.sleep(2)
        return StreamingResponse(stream(), media_type='text/event-stream')

    @app.websocket(VOICE + '/voice')
    async def voice(ws: WebSocket):
        await ws.accept()
        while True:
            message = await ws.receive()
            if message['type'] == 'websocket.disconnect':
                return
            if message.get('text'):
                await ws.send_json(dict(control='blocked', **json.loads(message['text'])))

    @app.api_route('/api/{path:path}', methods=['POST', 'GET', 'DELETE'])
    async def stub(path: str, request: Request):
        if path == 'director':
            return dict(preset='einstein',preview=None,shot_version=None)
        if path == 'characters':
            return [dict(id='einstein', name='爱因斯坦', prompt_name='Einstein')]
        if path == 'assets':
            return {'einstein/breathe': dict(kind='breathe', character='einstein', url='/loop.mp4')}
        if path == 'health':
            return dict(microphone_enabled=True)
        if path.endswith('telemetry'):
            app.state.telemetry.extend((await request.json())['items'])
        if path.endswith('/idle/next'):
            return Response(status_code=204)
        return dict(id=SID, revision=0, drained=False)

    return app


async def trial(browser, base, direct, faults=False):
    ua = ('iPhone; CPU iPhone OS 17_0 like Mac OS X' if direct else 'Linux; Android 14')
    engine = 'Version/17.0' if direct else 'Chrome/156.0'
    page = await browser.new_page(viewport=dict(width=390, height=844), is_mobile=True, has_touch=True,
        user_agent=f'Mozilla/5.0 ({ua}) AppleWebKit/605.1.15 {engine} Mobile Safari/604.1')
    page.set_default_timeout(12000)
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    await page.add_init_script(AUDIT + f'window.simulate={str(direct).lower()};' + PROBE)
    ev, wait, click = page.evaluate, page.wait_for_function, page.click

    async def speech(ids):
        await ev("""async ids=>{
          const p=h3.player;
          for(const [i,n] of ids.entries()){
            await p.enqueue({revision:0,sequence:n,url:'/clip/'+n+'.mp4',duration:n===15?5.167:4.167,
                role:i?'continuation':'head',final_segment:i===ids.length-1,text:''});
          }
        }""", ids)
        await wait("h3.player.current?.firstFrame && h3.player.state==='speech'")

    async def join():
        await click('#join')
        await wait("h3.active && h3.connection.voice==='open' && live()===1 && h3.voiceStats.sent>0")

    try:
        await page.goto(base+'/?speechStream=0')
        await wait("window.h3?.connection.status==='online' && h3.player.current")
        assert await ev('h3.player.directAudio') == direct
        assert await ev('opens===0 && !types.length')
        await ev('audit.started=true')
        if faults:
            await ev('window.deny=true')
            await click('#join')
            await wait("h3.connection.microphone==='failed'")
            assert await ev('!h3.active && !live() && !!h3.session')
            await ev('deny=false')
        await join()
        if faults:
            await ev('window.rejectType=true')
            await click('#mute')
            await wait("!live() && routes().some(m=>m.reason==='request_failed')")
            await ev('window.deny=true')
            await click('#mute')
            await wait("!h3.active && !document.querySelector('#join').disabled")
            assert await ev("!!h3.session && !!document.querySelector('#error').textContent")
            await ev('deny=false;rejectType=false')
            await join()
            await click('#mediaPlayback')
            await speech([12])
            await wait('!live()')
            await click('#mute')
            await click('#stop')
            await page.wait_for_timeout(800)
            assert await ev("!live() && fakeSession.type==='playback'")
            await ev('window.holdOpen=true')
            await click('#mute')
            await wait('!!window.resumeOpen')
            await click('#hangup')
            await ev('resumeOpen()')
            await wait("tracks.length===3 && !live()")
            assert await ev("!h3.active && !h3.session && fakeSession.type==='auto'")
        else:
            assert await ev('document.body.scrollWidth<=innerWidth')
            target = 'h3.player.directVideo' if direct else 'h3.player.audio'
            await page.select_option('#audioOutput', 'dummy-id')
            await wait(target+".sinkId==='dummy-id'")
            await page.select_option('#audioOutput', 'unavailable')
            await wait("!!document.getElementById('audioNotice').textContent")
            assert await ev("document.querySelector('#audioOutput').value==='dummy-id'")
            await page.select_option('#audioOutput', '')
            await wait(target+".sinkId===''")
            await speech([12])
            assert await ev('live()===1 && !types.length')
            await click('#mediaPlayback')
            await wait('!live()')
            await click('#stop')
            await wait("live()===1 && opens===2")
            sent = await ev('h3.voiceStats.sent')
            await wait(f'h3.voiceStats.sent>{sent}')
            await speech([13,15])
            await wait('!live()')
            await wait("h3.player.current?.item.sequence===15 && h3.player.current.firstFrame")
            assert await ev("!live() && opens===2")
            await wait("live()===1 && opens===3 && h3.player.state!=='speech'")
            sent = await ev('h3.voiceStats.sent')
            await wait(f'h3.voiceStats.sent>{sent}')
            assert await ev("routes().some(m=>m.sequence===15 && m.mic==='off')")
            if direct:
                assert await ev('types') == ['playback','auto']*2
            else:
                assert await ev('!types.length')
            await click('#mute')
            await wait("!live()")
            await click('#mute')
            await wait("live()===1 && opens===4")
            await click('#hangup')
            await wait("!h3.active && !live()")
        result = await ev("""()=>({build:h3.build, direct:h3.player.directAudio, opens,types,
          writes:audit.writes.filter(w=>w[0]==='volume'||w[2]),gains:audit.gains,
          unsafe:!!window.unsafe, live:live(),frames:callDiagnostics.marks.filter(m=>m.name==='first_frame').map(m=>m.sequence),
          playerErrors:callDiagnostics.marks.filter(m=>m.name==='player_error').length})""")
        assert not errors and not any(result[k] for k in ('writes','gains','unsafe','live','playerErrors')), (result,errors)
        print('PASS', 'faults' if faults else 'playback', json.dumps(result), flush=True)
    except Exception:
        print(errors, await ev("""()=>[window.h3?.connection,document.getElementById('error')?.textContent,
          window.h3?.voiceStats,window.opens,window.types,window.routes?.().slice(-5)]"""), flush=True)
        raise
    finally:
        await page.close()


async def capture_check(browser, base, baseline):
    # No session, sink or getUserMedia shims. Inspect actual Chromium track lifetime.
    page = await browser.new_page()
    await page.add_init_script("""
        window.mics=[];
        const original=AudioContext.prototype.createMediaStreamSource;
        AudioContext.prototype.createMediaStreamSource=function(stream){
          mics.push(stream.getAudioTracks()[0]);return original.call(this,stream);
        };
    """)
    try:
        await page.goto(base + '/')
        await page.wait_for_function("window.h3?.connection.status==='online'")
        await page.click('#join')
        await page.wait_for_function('h3.voiceStats.sent>0')
        await page.click('#mute')
        await page.wait_for_timeout(400)
        state = await page.evaluate('mics[0].readyState')
        assert state == ('live' if baseline else 'ended')
        sent = await page.evaluate('h3.voiceStats.sent')
        await page.wait_for_timeout(350)
        assert await page.evaluate('h3.voiceStats.sent') == sent
        await page.click('#mute')
        await page.wait_for_function(f'h3.voiceStats.sent>{sent}')
        count = await page.evaluate('mics.length')
        assert count == (1 if baseline else 2)
        await page.click('#hangup')
        assert await page.evaluate("mics.every(t=>t.readyState==='ended')")
        print('PASS', await page.evaluate('h3.build'), 'Chrome fake device, native APIs, muted track',
              state, 'PCM paused then resumed, captures', count, flush=True)
    finally:
        await page.close()


async def main(src, baseline):
    app = server(src)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        base = 'http://127.0.0.1:' + str(sock.getsockname()[1])
        srv = uvicorn.Server(uvicorn.Config(app, log_level='warning', access_log=False))
        task = asyncio.create_task(srv.serve(sockets=[sock]))
        while not srv.started:
            await asyncio.sleep(.02)
        try:
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(channel='chrome', headless=True, args=[
                    '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream',
                    '--autoplay-policy=document-user-activation-required'])
                print('Chrome', browser.version, flush=True)
                await capture_check(browser, base, baseline)
                if baseline:
                    await browser.close()
                    return
                print('Simulated session/sinks and fake capture', flush=True)
                await asyncio.gather(trial(browser, base, True), trial(browser, base, False),
                                     trial(browser, base, True, faults=True))
                await browser.close()
                marks = [m for m in app.state.telemetry if m['name']=='audio_session']
                assert marks and all(x not in json.dumps(marks) for x in ['dummy-id','Test speaker','deviceId'])
                print('PASS session telemetry without output names or IDs')
        finally:
            srv.should_exit = True
            await task


if __name__ == '__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('--src', type=Path, default=LIVE)
    cli.add_argument('--baseline', action='store_true')
    args = cli.parse_args()
    asyncio.run(main(args.src, args.baseline))
