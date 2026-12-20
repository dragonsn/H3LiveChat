"""Isolated Chrome audio worklet -> release voice socket -> Silero -> configured mic ASR.
Use a local speech fixture in place of the device and intercept submission before rendering.
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.async_api import async_playwright
import uvicorn
from build_ui_v2 import LIVE, ROOT
from test_loudness_route import server as fixture, SID, VOICE
from test_ui_v2 import PORTRAIT, LANDSCAPE


async def run(src, out, sample):
    os.environ.update(H3_MIC_ENABLED='1',H3_TELA_URL='http://127.0.0.1:1',H3_CPU_PARTITION='0')
    sys.path.insert(0,str(src))
    from app import engine, native_asr, server, voice, playout
    native_asr.ROOT = LIVE  # read the installed model without copying 239 MB
    app=fixture(src)
    app.add_api_route('/v2/',server.index_v2,methods=['GET'])
    app.router.routes[:]=[r for r in app.router.routes if r.path!=VOICE+'/voice']
    spoken,typed,errors=[],[],[]
    state=SimpleNamespace(sockets=set(),track=asyncio.create_task,closed=False,history=[],
                          emit=lambda *a,**k:None,playout=playout.Playout(),language='zh',revision=0)
    state.playout.version=1

    async def accept(sid, msg):
        assert sid==SID
        spoken.append(msg.text)
        state.revision+=1
        return dict(revision=state.revision,language='zh')

    voice.install(app,lambda sid,activity: state,accept,server.Message)
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        audio=Path(tmp)/'mic.wav'
        subprocess.run(['ffmpeg','-loglevel','error','-i',str(sample),'-ar','48000','-ac','1',
                        '-af','adelay=1400:all=1,apad=pad_dur=10','-t','18',str(audio)],check=True)
        with patch.object(engine,'CONF',Path(tmp)/'engine.json'),patch.object(engine,'health',return_value={}), \
             patch.object(engine,'pid_on_port',return_value=None),patch.object(engine.loras,'suggestions',return_value=[]):
            cfg=engine.status()
        await voice.transcribe(voice.np.zeros(48000,dtype='float32'))
        sock.bind(('127.0.0.1',0))
        base='http://127.0.0.1:'+str(sock.getsockname()[1])
        web=uvicorn.Server(uvicorn.Config(app,log_level='warning',access_log=False,timeout_graceful_shutdown=1))
        task=asyncio.create_task(web.serve(sockets=[sock]))
        while not web.started:
            await asyncio.sleep(.05)
        try:
            async with async_playwright() as pw:
                browser=await pw.chromium.launch(channel='chrome',headless=True,args=[
                    '--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream',
                    '--use-file-for-fake-audio-capture='+str(audio),'--autoplay-policy=no-user-gesture-required'])
                for path,w,h in [('/v2/',390,844),('/v2/',844,390),('/',360,800)]:
                    v2=path=='/v2/'
                    mode='portrait' if w<h else 'landscape'
                    width,height=(384,640) if w<h else (640,384)
                    cfg['config'].update(width=width,height=height)
                    cfg['resolution']=f'{width}x{height}'
                    spoken.clear()
                    typed.clear()
                    packets=[]
                    async def handle(route):
                        req=route.request
                        assert req.url.startswith(base+'/')
                        url=urlsplit(req.url).path
                        if url=='/loop.mp4':
                            return await route.fulfill(path=PORTRAIT if w<h else LANDSCAPE,content_type='video/mp4')
                        if url=='/api/engine':
                            return await route.fulfill(json=cfg)
                        if url=='/api/engine/loras':
                            return await route.fulfill(json=dict(count=0,scanned=[],missing=[],source='test'))
                        if url=='/api/characters':
                            return await route.fulfill(json=[dict(id='einstein',name='岚',prompt_name='Lan')])
                        if url==VOICE+'/messages':
                            typed.append(req.post_data_json['text'])
                            state.revision+=1
                            return await route.fulfill(json=dict(revision=state.revision,language='zh'))
                        if url in ('/api/sessions',VOICE,VOICE+'/resume',VOICE+'/cancel'):
                            if url.endswith('/cancel'): state.revision+=1
                            return await route.fulfill(json=dict(id=SID,revision=state.revision,preset='einstein',
                                attachment='fixture',cursor=0,turns=[],prompt='',language='zh'))
                        return await route.continue_()
                    page=await browser.new_page(viewport=dict(width=w,height=h),is_mobile=True,has_touch=True)
                    page.set_default_timeout(8500)
                    page.on('pageerror',lambda e:errors.append(str(e)))
                    page.on('websocket',lambda ws:ws.on('framereceived',lambda frame:packets.append(json.loads(frame))))
                    await page.add_init_script("""window.tracks=[];
                      const gum=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
                      navigator.mediaDevices.getUserMedia=async c=>{
                        if(window.deny)throw new DOMException('denied','NotAllowedError');
                        const stream=await gum(c);
                        tracks.push(...stream.getTracks());
                        if(window.hold)await new Promise(resolve=>window.release=resolve);
                        return stream;
                      };""")
                    await page.route('**/*',handle)
                    await page.goto(base+path)
                    await page.wait_for_function("window.h3?.connection.status==='online' && h3.player.hasFrame")
                    field=page.locator('#input')
                    async def shot(name):
                        if out: await page.screenshot(path=out/(name+'.jpg'),type='jpeg',quality=89)
                    if v2:
                        assert not await page.locator('#join,#joinHint,#joinForm').count()
                        assert await field.is_editable() and not await page.evaluate('tracks.length')
                        await page.fill('#input','你好')
                        await page.click('#send')
                        await page.wait_for_function("!input.value")
                        await page.click('#stop')
                        assert typed==['你好'] and not await page.evaluate('tracks.length')
                        if w<h: await shot('text-only')
                        await page.click('#mute')
                    else:
                        await page.click('#join')
                    await page.wait_for_function("h3.active && h3.connection.voice==='open'")
                    if v2:
                        assert await page.evaluate("""input.readOnly && input.inputMode==='none' && send.disabled &&
                          mute.getAttribute('aria-pressed')==='true' && scrollY===0 &&
                          document.documentElement.scrollHeight===innerHeight""")
                        await page.wait_for_function("!!input.value && h3.player.revision==="+str(state.revision))
                        partials=[d['partial'] for d in packets if 'partial' in d]
                        assert partials and not spoken and await field.input_value() in partials,(packets,spoken)
                        await shot('interim-'+mode)
                        box=await field.bounding_box()
                        await page.touchscreen.tap(box['x']+10,box['y']+10)
                        await page.keyboard.type('KEYBOARD')
                        await page.keyboard.press('Enter')
                        await page.evaluate('chat.requestSubmit()')
                        assert await page.evaluate("document.activeElement!==input && !input.value.includes('KEYBOARD')")
                    await page.wait_for_function("callDiagnostics.states.some(s=>s.phase==='thinking') && transcript.textContent!=='—' && transcript.textContent!==''")
                    await page.wait_for_function("transcript.textContent!=='' && transcript.textContent!=='—' && !['你好'].includes(transcript.textContent)")
                    assert len(spoken)==1,(spoken,packets)
                    final=spoken[0]
                    if v2:
                        assert await field.input_value()==final and typed==['你好']
                        assert not await page.locator('#conversation').is_visible()
                        await shot('dictation-'+mode)
                        print(w,h,'interims',[d['partial'] for d in packets if 'partial' in d],'final',final,
                              'voice submits',len(spoken),'keyboard locked',flush=True)
                        if w>h:
                            await page.wait_for_function("input.value==='' && input.readOnly")
                        await page.click('#mute')
                        assert await field.is_editable() and await field.input_value()==''
                        assert await page.evaluate("!h3.active && tracks.every(t=>t.readyState==='ended') && !send.disabled")
                        await field.fill('回到文字')
                        await page.click('#send')
                        await page.wait_for_function("!input.value")
                        assert typed==['你好','回到文字']
                        await page.click('#stop')
                        if w<h:
                            await field.fill('草稿')
                            await page.evaluate('window.deny=true')
                            await page.click('#mute')
                            await page.wait_for_function("h3.connection.microphone==='failed'")
                            assert await field.is_editable() and await field.input_value()=='草稿'
                            assert '权限' in await page.inner_text('#error')
                            await page.evaluate('window.deny=false;window.hold=true')
                            await page.click('#mute')
                            await page.wait_for_function("!!window.release")
                            await page.click('#mute')
                            await page.evaluate('window.hold=false; window.release()')
                            await page.wait_for_function("tracks.every(t=>t.readyState==='ended')")
                            assert await field.is_editable() and await field.input_value()=='草稿'
                            await field.fill('')
                            await page.click('#mute')
                            await page.wait_for_function("!!input.value")
                            await page.click('#mute')
                            await page.wait_for_timeout(2600)
                            assert len(spoken)==1 and await field.is_editable() and not await field.input_value()
                            await page.click('#mute')
                            await page.wait_for_function("!!input.value")
                            # Lose the real voice socket mid-sentence. Its partial must
                            # disappear before the replacement socket starts listening.
                            assert len(state.sockets)==1
                            await next(iter(state.sockets)).close(code=1012)
                            await page.wait_for_function("input.value==='' && input.disabled && h3.connection.voice==='open'")
                            await page.click('#hangup')
                            assert await field.is_editable() and not await field.input_value()
                            assert await page.evaluate("!h3.active && tracks.every(t=>t.readyState==='ended')")
                            await field.fill('挂断后打字')
                            await page.click('#send')
                            await page.wait_for_function("!input.value")
                            assert typed==['你好','回到文字','挂断后打字'] and len(spoken)==1
                            print('PASS denial, cancelled permission, off during dictation, reconnect, hangup, typing after hangup, no stale submission',flush=True)
                    else:
                        assert not any('partial' in d for d in packets)
                        assert await field.is_editable() and not await field.input_value()
                        print('PASS v1 final only, original join control and editable field',flush=True)
                    await page.close()
                await browser.close()
                assert not errors,errors
        finally:
            web.should_exit=True
            await task


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--src',type=Path,default=LIVE)
    parser.add_argument('--out',type=Path)
    parser.add_argument('--sample',type=Path,default=ROOT/'runtime/voice-test.raw.wav')
    args=parser.parse_args()
    if args.out: args.out.mkdir(parents=True,exist_ok=True)
    asyncio.run(run(args.src.resolve(),args.out,args.sample))
