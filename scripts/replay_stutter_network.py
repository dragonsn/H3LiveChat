"""Real Chrome, fixed production schedule, isolated HTTP, original MP4 bytes.

Run against a selftest folder created by measure_playback_buffer.py. Serve only
the chosen static code and the first answer, never live state or session data.
"""
import argparse
import asyncio
import json
import socket
import sys
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT/'qa-records/long-dialogue'

REPLAY = """async ({direct, profile})=>{
 const {CharacterPlayer}=await import('/static/player.js');
 if(profile.startsWith('badblob-')){
    const create=URL.createObjectURL.bind(URL);
    URL.createObjectURL=x=>create(x instanceof Blob?new Blob(['corrupt']):x);
 }
 const events=[], marks=[], samples=[];
 const p=new CharacterPlayer(document.querySelector('canvas'),(name,d)=>{
    marks.push({...d,name,at:d.at_ms??performance.now(),media:name==='media'?d.name:null});
 });
 p.directAudio=direct;
 p.unlock();
 p.beginRevision(1);
 if(direct&&window.AudioContext){
    const audio=p.audio=new AudioContext();
    const tap=audio.createAnalyser();tap.fftSize=256;
    audio.createMediaElementSource(p.directVideo).connect(tap);tap.connect(audio.destination);
    const preload=p.preload.bind(p);
    p.preload=async (...args)=>{
      const e=await preload(...args);
      if(e.video===p.directVideo){e.analyser=tap;e.audioSamples=new Float32Array(256)}
      return e;
    };
 }
 const tick=p.measure.bind(p);
 p.measure=(t,f)=>{
    tick(t,f);
    const v=p.current.entry.video;
    samples.push([t,p.current.item.sequence,v.currentTime,f,v.getVideoPlaybackQuality?.().droppedVideoFrames||0]);
 };
 const stream=new EventSource('/events/'+profile);
 await new Promise((resolve,reject)=>{stream.onopen=resolve;stream.onerror=reject});
 stream.onmessage=e=>{
    const item=JSON.parse(e.data);
    events.push([item.event,item.sequence,performance.now()]);
    if(item.event==='generating'){
      if(p.prepareSegment)p.prepareSegment(item);
      else if(!direct||item.role==='head')p.preload(item);
    }else{
      if(item.final_segment)stream.close();
      p.enqueue(item);
    }
 };
 const start=p.inputAt=performance.now();
 await fetch('/start/'+profile,{method:'POST',body:'test'});
 window.probe={marks,events,samples,start,p};
}"""


def fixture(folder, *, archive=None, first=1, last=None, continuous=False):
    if archive:
        session=archive
    else:
        assert (folder/'state/selftest.json').exists()
        b = json.loads((folder/'browser.json').read_bytes())
        session = folder/'runtime'/b['sid']
    ev = [json.loads(line) for line in (session/'events.jsonl').read_bytes().splitlines()]
    if archive and (not last or ev[-1]['event']!='session_closed'):
        raise ValueError('Expected a bounded excerpt from a closed session')
    head=next(e for e in ev if e['event']=='segment' and e['sequence']==first)
    assert head['role']=='head'
    zero = next(e['at'] for e in ev if e['event']=='user' and e['revision']==head['revision'])
    schedule, paths = [], {}
    shift=0
    previous=None
    for e in ev:
        if e['event'] not in ('generating', 'segment'):
            continue
        n = e['sequence']
        if n<first:continue
        assert e['revision']==head['revision']
        # Counterfactual with the original render durations. Remove only
        # long gaps before a render, retaining 10 ms of dispatch overhead.
        if continuous and previous and e['event']=='generating':
            shift+=max(0,e['at']-previous-.01)
        item = {k:e[k] for k in ('event','sequence','role','duration','frames','quiet_lead_s',
                'segment_count','segment_index','compact_count','final_segment','audio','native_frames') if k in e}
        item.update(revision=1, text='', character='test')
        schedule.append((e['at']-zero-shift, item))
        if e['event']=='segment':
            previous=e['at']
            paths[n] = session/f'{n:04d}.mp4'
            if n==last:item['final_segment']=True
            if n==last:break
            if e['final_segment']:
                break
    assert len(paths)>1
    for _,item in schedule:
        item['segment_count']=len(paths)
        item['continuous_audio']=True
    return schedule, paths


def server(src, schedule, paths):
    sys.path.insert(0,str(src.resolve()))
    from app import media  # import before starting the replay clock
    app = FastAPI()
    app.mount('/static', StaticFiles(directory=src/'static'))
    starts = {}

    @app.get('/')
    async def index():
        return HTMLResponse('<canvas width="320" height="512"></canvas>')

    @app.post('/start/{profile}')
    async def begin(profile: str):
        starts[profile] = time.monotonic()
        return {}

    async def wait(profile, t):
        while profile not in starts:
            await asyncio.sleep(.005)
        await asyncio.sleep(max(0, starts[profile]+t-time.monotonic()))

    @app.get('/events/{profile}')
    async def events(profile: str):
        async def push():
            yield ': ready\n\n'
            for at,item in schedule:
                await wait(profile, at)
                url = f'/segments/{profile}/{item["sequence"]}.mp4'
                yield 'data: '+json.dumps(dict(item,url=url))+'\n\n'
            await asyncio.sleep(10)
        return StreamingResponse(push(),media_type='text/event-stream')

    @app.get('/segments/{profile}/{seq}.mp4')
    async def clip(profile: str, seq: int, fragmented:bool=False, keyframes:bool=False):
        await wait(profile, next(t for t,i in schedule if i['sequence']==seq and i['event']=='segment'))
        if fragmented:
            if profile.startswith('badfirst-') or (profile.startswith('badsecond-') and seq==2):
                return Response(status_code=415)
            if profile.startswith('jitter-'):
                await asyncio.sleep({2:.38,3:.18,4:.5}.get(seq,0))
            args=(paths[seq],True) if keyframes else (paths[seq],)
            data=await asyncio.to_thread(media.fragment_mp4,*args)
            if profile.startswith('burst-') and seq==min(paths):
                async def uneven():
                    yield data[:8192]
                    await asyncio.sleep(1.25)
                    yield data[8192:]
                return StreamingResponse(uneven(),media_type='video/mp4',
                                         headers={'Content-Length':str(len(data))})
            return Response(data,media_type='video/mp4')
        return FileResponse(paths[seq],media_type='video/mp4')

    return app


def report(d, paths):
    start = d['start']
    rows = []
    for i in paths:
        marks = [m for m in d['marks'] if m.get('sequence')==i]
        def mark(key):
            return next(m for m in marks if m['name']==key)
        def ms(key):
            return round(mark(key)['at']-start)
        end = mark('speech_end')
        voice=ms('first_sound') if any(m['name']=='first_sound' for m in marks) else None
        duration=mark('clip_start')['duration']*1000
        row = dict(seq=i, bytes=paths[i].stat().st_size, ready=ms('enqueue_received'),
                   prepare=ms('preparing') if any(m['name']=='preparing' for m in marks) else None,
                   stream=mark('clip_start').get('stream',False),play=ms('clip_start'), frame=ms('first_frame'),
                   voice=voice, last=round(end['last_sound_ms']-start) if end.get('last_sound_ms') else None, end=ms('speech_end'),
                   switched=ms('clip_start')-rows[-1]['end'] if rows else None,
                   gap=voice-rows[-1]['last'] if rows and voice and rows[-1]['last'] else None,
                   excess=round(ms('speech_end')-ms('clip_start')-duration),
                   waits=[round(m['at']-start) for m in marks if m['media']=='waiting'],
                   dropped=max((s[4] for s in d['samples'] if s[1]==i), default=0))
        rows.append(row)
    return dict(rows=rows, reserve=[m for m in d['marks'] if m['name']=='speech_reserve'],
                network=[[path,round(t-start),round(first-start),round(end-start),size]
                        for path,t,first,end,size in d['net']],
                fallback_samples=sum(s[3] for s in d['samples']),
                errors=[m for m in d['marks'] if m['name'] in ('player_error','stream_fallback')])


async def trial(browser, base, profile, paths):
    mode,latency,rate = profile.split('-')
    page = await browser.new_page()
    try:
        if mode in ('managed','burst'):
            # Route emulation only. The underlying engine is still Chromium.
            await page.add_init_script('window.ManagedMediaSource=window.MediaSource')
        page.on('pageerror', lambda error: print(profile, error))
        await page.goto(base+('/?speechStream=0' if mode in ('blob','badblob') else ''))
        if browser.browser_type.name=='chromium':
            cdp = await page.context.new_cdp_session(page)
            await cdp.send('Network.enable')
            await cdp.send('Network.emulateNetworkConditions',dict(offline=False,latency=int(latency),
                           downloadThroughput=int(rate)*125 or -1, uploadThroughput=200000))
        else:
            assert latency==rate=='0'
        await page.evaluate(REPLAY,dict(direct=mode!='web',profile=profile))
        try:
            await page.wait_for_function("probe.marks.some(m=>m.name==='speech_end'&&m.final_segment)",
                                         timeout=max(60000,20000+len(paths)*7000))
        except Exception:
            print(profile,await page.evaluate("probe.marks.filter(m=>m.name!=='heartbeat').slice(-5)"))
            raise
        data = await page.evaluate("""()=>{const {marks,start,samples}=probe;
            const net=performance.getEntriesByType('resource').filter(e=>e.name.includes('/segments/'))
                .map(e=>[new URL(e.name).pathname,e.startTime,e.responseStart,e.responseEnd,e.encodedBodySize]);
            return {marks,samples,start,net}}""")
        result = report(data, paths)
        print(profile, result['rows'][0]['voice'], [r['switched'] for r in result['rows']],
              [r['gap'] for r in result['rows']],result['fallback_samples'],flush=True)
        return result
    finally:
        await page.close()


async def main(args):
    schedule, paths = fixture(LAB/args.fixture,archive=args.archive,first=args.first,last=args.last,
                              continuous=args.continuous)
    web = server(args.src, schedule, paths)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        base = 'http://127.0.0.1:'+str(sock.getsockname()[1])
        srv = uvicorn.Server(uvicorn.Config(web, log_level='warning', access_log=False,timeout_graceful_shutdown=1))
        task = asyncio.create_task(srv.serve(sockets=[sock]))
        while not srv.started:
            await asyncio.sleep(.02)
        try:
            async with async_playwright() as pw:
                browser = await pw.webkit.launch(headless=True) if args.webkit else await pw.chromium.launch(channel='chrome', headless=True,
                    args=['--mute-audio','--autoplay-policy=no-user-gesture-required',
                          '--disable-background-timer-throttling','--disable-renderer-backgrounding',
                          '--disable-backgrounding-occluded-windows'])
                results = dict(engine=browser.browser_type.name,version=browser.version,
                               source='closed-excerpt' if args.archive else args.fixture,
                               continuous_schedule=args.continuous,
                               publish_ms=[round(t*1000) for t,i in schedule if i['event']=='segment'])
                for pos in range(0,len(args.profiles),4):
                    group = args.profiles[pos:pos+4]
                    trials = await asyncio.gather(*(trial(browser,base,k,paths) for k in group))
                    results.update(zip(group,trials))
                    args.out.write_text(json.dumps(results,indent=2)+'\n','utf8')
                await browser.close()
        finally:
            srv.should_exit=True
            await task


if __name__ == '__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('src',type=Path)
    ap.add_argument('out',type=Path)
    ap.add_argument('--fixture',default='net-base')
    ap.add_argument('--archive',type=Path,help='Read only a closed local recording. No transcript exported.')
    ap.add_argument('--first',type=int,default=1)
    ap.add_argument('--last',type=int)
    ap.add_argument('--continuous',action='store_true',help='Simulate immediate dispatch after publication')
    ap.add_argument('--webkit',action='store_true')
    ap.add_argument('--profiles',nargs='+',default=['direct-0-0','direct-180-0','direct-0-2000',
                    'direct-180-2000','direct-300-1000','web-180-2000','direct-100-4000','direct-180-400'])
    asyncio.run(main(ap.parse_args()))
