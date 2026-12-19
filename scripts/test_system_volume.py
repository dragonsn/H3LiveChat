"""Replay real MP4s in installed Chrome. No live API, renderer or system mixer changes."""
import argparse
import asyncio
import json
import socket
from pathlib import Path

import uvicorn
from fastapi.responses import FileResponse
from playwright.async_api import async_playwright

from replay_stutter_network import LAB, ROOT, fixture, server

LIVE = ROOT / 'releases/latent-20261214-live'
QA = LAB / 'net-base'

# Install before any page code runs. Count setter calls even if the value is unchanged.
AUDIT = """
window.audit={writes:[],events:[],gains:0,started:false};
const proto=HTMLMediaElement.prototype;
for(const key of ['volume','muted','defaultMuted']){
  const desc=Object.getOwnPropertyDescriptor(proto,key);
  Object.defineProperty(proto,key,{...desc,set(value){
    audit.writes.push([key,value,audit.started,this.dataset.mediaId]);
    desc.set.call(this,value);
  }});
}
document.addEventListener('volumechange',e=>{
  audit.events.push([audit.started,e.target.dataset.mediaId,e.target.volume,e.target.muted]);
},true);
const create=AudioContext.prototype.createGain;
AudioContext.prototype.createGain=function(){audit.gains++;return create.call(this)};
"""

# Start the idle preview from document load, without Playwright's implicit activation.
PAGE = """<link rel="icon" href="data:,"><button>Start</button><canvas width="320" height="512"></canvas>
<script type="module">
import {CharacterPlayer} from '/static/player.js';
const marks=window.marks=[];
const p=window.p=new CharacterPlayer(document.querySelector('canvas'),(event,d)=>{
  marks.push({...d,event,t:performance.now()});
});
const idle=(id,audible,parent)=>({character:'test',kind:'h3idle',id,parent,audible,
  continuous:!audible,url:audible?'/hum.mp4':'/silent.mp4?'+id,duration:audible?5.18:4.25});
await p.setup([],{ 'test/breathe':{kind:'breathe',character:'test',url:'/loop.mp4'} });
await p.setCharacter('test');
document.querySelector('button').onclick=()=>{
  audit.started=true;
  p.unlock();
};
const preview=setInterval(()=>{
  if(!p.current||p.switching||p.current.entry.video.currentTime<.15)return;
  clearInterval(preview);
  p.dynamicIdle=idle('preview',false,p.lastEndpoint);
},40);
window.dialogue=async items=>{
  p.beginRevision(1);
  for(const item of items){
    if(item.event==='generating')p.prepareSegment(item);
    else await p.enqueue(item);
  }
  const silent=idle('silent',false,'speech:4');
  silent.afterIdle=idle('hum',true,'silent');
  await Promise.all([p.preload(silent),p.preload(silent.afterIdle)]);
  p.dynamicIdle=silent;
};
</script>"""


async def trial(browser, base, schedule, direct, stream, baseline):
    opts = dict(is_mobile=True, has_touch=True, viewport={'width': 390, 'height': 844},
                user_agent='Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) '
                           'AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1') if direct else {}
    page = await browser.new_page(**opts)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('console', lambda msg: errors.append(msg.text) if msg.type == 'error' else None)
    await page.add_init_script(AUDIT)
    await page.route('**/test*', lambda r: r.fulfill(content_type='text/html', body=PAGE))
    mode = ('direct' if direct else 'web') + ('-mse' if stream else '-mp4')
    try:
        await page.goto(base + '/test?speechStream=' + str(int(stream)))
        await page.wait_for_function("window.p?.current?.item.id==='preview' && p.current.entry.video.currentTime>.2",
                                     timeout=8000)
        assert await page.evaluate('p.directAudio') == direct
        await page.locator('button').click()
        await page.request.post(base + '/start/' + mode)
        items = [dict(row, url=f'/segments/{mode}/{row["sequence"]}.mp4') for _, row in schedule]
        await page.evaluate('items=>dialogue(items)', items)
        await page.wait_for_function("p.current?.item.id==='hum' && p.current.entry.video.currentTime>.5",
                                     timeout=38000)
        await page.wait_for_function("p.current?.breath && p.lastEndpoint==='hum'", timeout=8000)
        # Start a second answer after the audible idle, disconnect, resume and hang up.
        await page.evaluate("""async url=>{
          p.unlock();p.beginRevision(2);
          await p.enqueue({url,sequence:5,revision:2,role:'head',final_segment:true,text:'',duration:5.17});
        }""", f'/segments/{mode}/1.mp4?next')
        await page.wait_for_function("p.current?.firstFrame && p.current.entry.video.currentTime>.5")
        await page.evaluate("""()=>{
          p.setDisconnected(true);
          if(!p.current.entry.video.paused)throw Error('disconnect did not pause');
          p.setDisconnected(false);
        }""")
        await page.wait_for_function("p.current?.firstFrame && p.current.entry.video.currentTime>1")
        await page.evaluate("p.hangup()")
        await page.wait_for_timeout(200)
        data = await page.evaluate("""()=>{
          const select=e=>marks.filter(x=>x.event===e);
          const starts=select('clip_start').filter(m=>m.sequence<=4);
          const ends=select('speech_end');
          return {mode:null, starts:starts.map(x=>x.sequence),ends:ends.map(x=>x.sequence),
            frames:select('first_frame').map(x=>x.sequence), sounds:select('first_sound').map(x=>x.sequence),
            switch_ms:starts.slice(1).map((x,i)=>Math.round(x.t-ends[i].t)),
            streamed:starts.filter(x=>x.stream).length,
            writes:audit.writes.length,after:audit.writes.filter(x=>x[2]).length,
            volume_writes:audit.writes.filter(x=>x[0]==='volume').map(x=>x[1]),
            muted_writes:audit.writes.filter(x=>x[0]==='muted').map(x=>x[1]),
            change_events_after:audit.events.filter(x=>x[0]).length,gains:audit.gains,
            decoded:select('media').some(x=>x.audio_decoded_bytes>0 && x.sequence<=4),
            errors:marks.filter(x=>['player_error','stream_fallback','buffer_slow','asset_error',
              'audio_route'].includes(x.event)||x.event==='media'&&x.name==='error'),
            playing:[...document.querySelectorAll('video')].filter(v=>!v.paused).length};
        }""")
        data['mode'] = mode
        data['errors'].extend(errors)
        print(json.dumps(data), flush=True)
        assert not data['errors'] and not data['playing']
        assert data['starts'] == data['ends'] == data['frames'][:4] == [1, 2, 3, 4]
        assert data['streamed'] == (3 if stream else 0) and data['decoded']
        assert max(data['switch_ms']) < 250 and data['frames'][-2:] == [5, 5]
        if not direct:
            assert data['sounds'][:4] == [1, 2, 3, 4]
        if not baseline:
            assert data['writes'] <= 1 and data['muted_writes'] in ([], [True])
            assert not any(data[k] for k in ('after', 'change_events_after', 'gains', 'volume_writes'))
    except Exception:
        print(mode, errors, await page.evaluate('window.marks?.slice(-5)'), flush=True)
        raise
    finally:
        await page.close()


async def native_controls(browser, base):
    # Chrome's own controls can change the media element without using a JS setter.
    # Exercise the persistent direct route, without touching host or phone volume.
    page = await browser.new_page(user_agent='Mozilla/5.0 (Macintosh) AppleWebKit/605.1.15 Safari/605.1.15')
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    await page.add_init_script(AUDIT)
    await page.route('**/test*', lambda r: r.fulfill(content_type='text/html', body=PAGE))
    try:
        await page.goto(base + '/test?speechStream=0')
        await page.wait_for_function("window.p?.current?.item.id==='preview'", timeout=8000)
        await page.locator('button').click()
        await page.request.post(base + '/start/controls')
        await page.evaluate("""async ()=>{
          window.speak=async n=>{
            p.beginRevision(n);
            await p.enqueue({revision:n,sequence:n,url:'/segments/controls/'+n+'.mp4',
              text:'',duration:5,role:'head',final_segment:true});
          };
          await speak(1);
          const v=window.original=p.directVideo;
          v.controls=true;v.style.cssText='width:480px;height:320px';v.focus();
        }""")
        for _ in range(21):
            await page.keyboard.press('ArrowDown')
        levels = []

        async def check():
            await page.wait_for_function("p.current?.entry.video===original && !original.paused && original.currentTime>.25",
                                         timeout=5000)
            levels.append(await page.evaluate('original.volume'))
            assert levels[-1] == 0, levels

        await check()
        await page.evaluate("""async ()=>{
          p.hold();
          await p.play({kind:'h3idle',id:'hum',audible:true,url:'/hum.mp4'},'idle');
        }""")
        await check()
        await page.evaluate('speak(2)')
        await check()
        await page.evaluate('p.setDisconnected(true);p.setDisconnected(false)')
        await check()
        await page.evaluate('p.hangup();p.resumeCall()')
        await page.locator('button').click()
        await page.wait_for_function('p.current && !p.switching')
        await page.evaluate('speak(3)')
        await check()
        await page.evaluate('original.focus()')
        await page.keyboard.press('ArrowUp')
        restored = await page.evaluate('original.volume')
        assert 0 < restored < 1, restored
        await page.evaluate("""async ()=>{
          p.hangup();
        }""")
        assert not errors and await page.evaluate("""!audit.writes.some(w=>w[2]) &&
            !marks.some(m=>m.event==='player_error')"""), errors
        print('PASS Chrome controls (direct): speech / hum / speech / reconnect / rejoin',
              levels, 'one step up', restored, flush=True)
    finally:
        await page.close()


async def main(args):
    schedule, paths = fixture(QA)
    app = server(args.src, [(0, item) for _, item in schedule], paths)
    files = {'loop': LIVE/'characters/motion/einstein/breathe.mp4',
             'silent': QA/'runtime/h3idle/archived-cast/0836f30264bd2c32cc91ae24.mp4',
             'hum': LIVE/'runtime/h3idle/archived-cast/2dbc741acda55d594dfa0b8c.mp4'}

    @app.get('/{name}.mp4')
    async def clip(name: str):
        return FileResponse(files[name], media_type='video/mp4')

    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        base = 'http://127.0.0.1:' + str(sock.getsockname()[1])
        srv = uvicorn.Server(uvicorn.Config(app, log_level='warning', access_log=False))
        task = asyncio.create_task(srv.serve(sockets=[sock]))
        while not srv.started:
            await asyncio.sleep(.02)
        try:
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(channel='chrome', headless=True,
                    args=['--autoplay-policy=document-user-activation-required',
                          '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'])
                print('Chrome', browser.version, 'baseline' if args.baseline else 'candidate', flush=True)
                if not args.baseline:
                    await native_controls(browser, base)
                for stream in (True, False):
                    await asyncio.gather(*(trial(browser, base, schedule, direct, stream, args.baseline)
                                           for direct in (True, False)))
                await browser.close()
        finally:
            srv.should_exit = True
            await task


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', type=Path, default=LIVE)
    ap.add_argument('--baseline', action='store_true')
    asyncio.run(main(ap.parse_args()))
