"""Exercise the real page against a loopback-only fixture; no production requests.
Test an actual EventSource interruption and an injected gap in video.buffered.
Chrome's MediaSource stands in for MMS for route selection, not decoder behavior.
"""
import argparse
import asyncio
import base64
import json
from pathlib import Path
import socket
import sys

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from playwright.async_api import async_playwright

from replay_stutter_network import LAB, fixture

SID='abcd00000001'
API='/api/sessions/'+SID


class Site:
    def __init__(self,src,mode,schedule,paths):
        from app.media import fragment_mp4
        self.started=asyncio.Event()
        self.cut=asyncio.Event()
        self.later=asyncio.Event()
        self.reconnected=asyncio.Event()
        self.acks=[]
        self.requests=[]
        self.cursors=[]
        self.telemetry=[]
        self.revision=0
        self.app=app=FastAPI()
        app.mount('/static',StaticFiles(directory=src/'static'))

        @app.get('/')
        async def index():return FileResponse(src/'static/index.html')

        @app.get('/api/characters')
        async def characters():return [dict(id='einstein',name='Einstein',prompt_name='Einstein')]

        @app.get('/api/director')
        async def director():return dict(preset='einstein')

        @app.get('/api/assets')
        async def assets():
            return {'einstein/breathe':dict(kind='breathe',character='einstein',url='/static/media-unlock.mp4')}

        @app.post('/api/sessions')
        @app.get(API)
        async def snapshot():
            return dict(id=SID,revision=self.revision,drained=True,pending=len(paths)-len(set(self.acks)),
                        preset='einstein',attachment='fixture',cursor=0,turns=[],prompt='',language='en',
                        ui_language='en',language_revision=0)

        @app.post(API+'/messages')
        async def submit():
            self.revision+=1
            self.started.set()
            return dict(revision=self.revision)

        @app.post(API+'/played/{n}')
        async def played(n:int):
            self.acks.append(n)
            return dict(ok=True)

        @app.get(API+'/events')
        async def events(after:int=0):
            self.cursors.append(after)
            async def stream():
                yield ': online\n\n'
                if after:self.reconnected.set()
                await self.started.wait()
                if mode=='turns':
                    for turn in (1,2,3):
                        await self.started.wait()
                        self.started.clear()
                        for i,(_,item) in enumerate(schedule,1):
                            await asyncio.sleep(.10)
                            n=item['sequence']+2*(turn-1)
                            url=f'{API}/segments/{n}.mp4?revision={turn}'
                            data=dict(item,sequence=n,revision=turn,url=url,text='测试')
                            yield f'id: {i+4*(turn-1)}\ndata: '+json.dumps(data)+'\n\n'
                    await self.cut.wait()
                    return
                for i,(_,item) in enumerate(schedule,1):
                    if i<=after:continue
                    if mode=='series' and i>8 and not after:break
                    if mode.startswith('repair') and i==5:await self.later.wait()
                    await asyncio.sleep(.10)
                    url=f'{API}/segments/{item["sequence"]}.mp4?revision=1'
                    data=dict(item,url=url,text='测试')
                    yield f'id: {i}\ndata: '+json.dumps(data)+'\n\n'
                if not after:
                    await self.cut.wait()
                    return
                while True:
                    await asyncio.sleep(1)
                    yield ': ping\n\n'
            return StreamingResponse(stream(),media_type='text/event-stream')

        @app.get(API+'/segments/{n}.mp4')
        async def media(n:int,fragmented:bool=False,keyframes:bool=False):
            self.requests.append((n,'gop' if keyframes else 'fmp4' if fragmented else 'native'))
            if mode=='turns':n=1+(n-1)%2
            if mode=='loading' and n==1 and fragmented:await self.cut.wait()
            if fragmented:
                data=await asyncio.to_thread(fragment_mp4,paths[n],True) if keyframes else await asyncio.to_thread(fragment_mp4,paths[n])
                return Response(data,media_type='video/mp4')
            return FileResponse(paths[n],media_type='video/mp4')

        @app.post(API+'/telemetry')
        async def telemetry(data:dict):
            self.telemetry.extend(m['name'] for m in data['items'])
            return {}

        @app.post(API+'/cancel')
        async def cancel():
            if mode=='stopped':await asyncio.sleep(1.5)
            self.revision+=1
            return dict(revision=self.revision)

        @app.post(API+'/{path:path}')
        async def ignore(path:str):return Response(status_code=204)


SNAPSHOT="""()=>{
 const p=h3.player, marks=callDiagnostics.marks;
 const row=m=>[m.sequence,Math.round(m.at_ms),Math.round(1000*m.media_time)];
 return {build:h3.build,direct:p.directAudio,starts:marks.filter(m=>m.name==='clip_start'&&m.sequence).map(row),
   ends:marks.filter(m=>m.name==='speech_end'&&m.sequence).map(row),
   stalled:marks.filter(m=>m.name==='stream_fallback').map(m=>[m.sequence,m.reason,Math.round(m.at_ms)]),
   repairs:marks.filter(m=>m.name==='stream_repair').map(m=>[m.sequence,m.stage,Math.round(m.at_ms),m.t]),
   routes:marks.filter(m=>m.name==='speech_route').map(m=>[m.sequence,m.route,m.previousStall]),
   recovered:marks.filter(m=>m.media_event==='playing'&&m.sequence===2).map(m=>[Math.round(m.at_ms),m.t]),
   interruptions:marks.filter(m=>['speech_interrupted','speech_resumed','connection_retry','connection_restored'].includes(m.name))
      .map(m=>[m.name,Math.round(m.at_ms)]),
   error:marks.filter(m=>m.name==='player_error').map(m=>m.message),
   queued:p.queue.map(i=>i.sequence),last:p.lastSequence};
}"""


async def tap_output(page):
    # Only the isolated playback element. Never ask for microphone access.
    await page.evaluate("""async()=>{
        const ctx=new AudioContext({sampleRate:16000}),blocks=[];
        const source=ctx.createMediaElementSource(h3.player.directVideo);
        const tap=ctx.createScriptProcessor(1024,1,1);
        tap.onaudioprocess=e=>blocks.push(e.inputBuffer.getChannelData(0).slice());
        source.connect(ctx.destination);source.connect(tap);tap.connect(ctx.destination);
        await ctx.resume();
        window.testPCM={ctx,tap,blocks};
    }""")


async def match_output(page,paths,skipped):
    import numpy as np
    from scipy.signal import correlate
    from analyze_phone_stutter import audio
    encoded=await page.evaluate("""async()=>{
        const {ctx,tap,blocks}=testPCM;
        tap.disconnect();await ctx.close();
        return btoa(blocks.map(b=>String.fromCharCode(...new Uint8Array(b.buffer))).join(''));
    }""")
    out=np.frombuffer(base64.b64decode(encoded),np.float32)
    rows=[]
    last=-1
    for n,path in paths.items():
        original=audio(path)
        for start in (550,2550):
            part=original[start*16:(start+850)*16]
            corr=correlate(out,part,mode='valid',method='fft')
            k=int(np.argmax(corr))
            score=float(corr[k]/max(1e-10,np.linalg.norm(out[k:k+len(part)])*np.linalg.norm(part)))
            row=dict(seq=n,source_ms=start,score=round(score,4),output_ms=round(k/16) if score>.65 else None)
            rows.append(row)
            if skipped and (n in (3,4) or n==2 and start>2000):
                assert score<.45,rows
            else:
                assert score>.65 and k>last,rows
                last=k
    print('PCM',[(x['seq'],x['score']) for x in rows],flush=True)
    return rows


async def turns(page,site,baseline):
    for n in (2,4,6):
        if n>2:
            await page.fill('#input','测试')
            await page.press('#input','Enter')
        if n==2 or (n==4 and not baseline):
            await page.wait_for_function("""n=>h3.player.current?.item.sequence===n-1&&
                h3.player.speechStream?.completed===n""",arg=n,timeout=9000)
            await page.evaluate("""async()=>{
                const p=h3.player,s=p.speechStream,sb=s.buffer,offset=p.queue[0].streamOffset;
                await s.update(()=>sb.remove(offset+.251,offset+.999));
                if(s.source.readyState==='open')s.source.endOfStream()
            }""")
        await page.wait_for_function("""n=>callDiagnostics.marks.some(m=>
            m.name==='speech_end'&&m.sequence===n)""",arg=n,timeout=18000)
    result=await page.evaluate(SNAPSHOT)
    result.update(mode='turns',requests=site.requests)
    assert [m[0] for m in result['ends']]==list(range(1,7)),result
    assert len(result['stalled'])==(1 if baseline else 2),result
    assert not result['error'],result
    if baseline:
        assert all(kind=='native' for n,kind in site.requests if n>2),result
    else:
        assert [m[1] for m in result['routes']]==['keyframes','keyframes','native'],result
    print('turns',result['routes'],site.requests,flush=True)
    await page.click('#hangup')
    return result


async def trial(browser,args,mode,schedule,paths):
    site=Site(args.src,mode,schedule,paths)
    errors=[]
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        url='http://127.0.0.1:'+str(sock.getsockname()[1])
        server=uvicorn.Server(uvicorn.Config(site.app,log_level='warning',access_log=False,
                                             timeout_graceful_shutdown=1))
        task=asyncio.create_task(server.serve(sockets=[sock]))
        page=await browser.new_page(viewport={'width':412,'height':800})
        page.on('pageerror',lambda exc:errors.append(str(exc)))
        try:
            while not server.started:
                if task.done():await task
                await asyncio.sleep(.01)
            if mode!='web':
                await page.add_init_script("""Object.defineProperty(navigator,'platform',{value:'MacIntel'});
                    Object.defineProperty(navigator,'maxTouchPoints',{value:5});
                    window.ManagedMediaSource=window.MediaSource;""")
            query='?idlePrefetch=0'
            if mode in ('gap','hole','both','series'):query+='&speechStream=1'
            await page.goto(url+query)
            await page.wait_for_function("window.h3?.connection.status==='online' && h3.player.current",timeout=8000)
            if mode=='fallback':
                await page.evaluate("h3.player.streamStalled=true")
            await page.fill('#input','测试')
            await page.press('#input','Enter')
            if args.pcm:await tap_output(page)
            if mode=='turns':
                result=await turns(page,site,args.baseline)
                assert not errors,errors
                return result
            removed=None
            cut_at=None
            repair=mode.startswith('repair')
            if mode in ('hole','both','series','boundary') or repair:
                # Remove 750 ms from the real SourceBuffer, not the source MP4
                # or the backup. No clock override, fake ranges or synthetic event.
                await page.wait_for_function("""n=>h3.player.current?.item.sequence===1&&
                  h3.player.speechStream?.completed===n""",arg=2 if repair else 4,timeout=9000)
                removed=await page.evaluate("""async mode=>{
                  const p=h3.player,s=p.speechStream,sb=s.buffer;
                  const offset=p.queue.find(x=>x.sequence===2).streamOffset;
                  await s.update(()=>sb.remove(offset+(mode==='boundary' ? .001 : .251),offset+.999));
                  if(!mode.startsWith('repair')&&s.source.readyState==='open')s.source.endOfStream();
                  if(mode==='repair_fail'){
                    const update=s.update.bind(s);
                    s.update=f=>{s.update=update;return Promise.reject(Error('injected append failure'))};
                  }
                  const b=p.current.entry.video.buffered;
                  return {offset,ranges:Array.from({length:b.length},(_,i)=>[b.start(i),b.end(i)])}
                }""",mode)
                assert len(removed['ranges'])>=2,removed
                if args.throttle:
                    cdp=await page.context.new_cdp_session(page)
                    await cdp.send('Network.enable')
                    await cdp.send('Network.emulateNetworkConditions',dict(offline=False,latency=180,
                                   downloadThroughput=150000,uploadThroughput=200000))
            elif mode=='loading':
                await page.wait_for_function("""()=>h3.player.buffering?.item.sequence===1&&
                  h3.player.queue.length===4""",timeout=6000)
            else:
                await page.wait_for_function("""()=>{
                  const p=h3.player,c=p.current;
                  return c?.item.sequence===2&&p.mediaTime(c)>.25&&p.queue.length===2
                }""",timeout=15000)
            if mode=='boundary':
                await page.wait_for_function("""()=>callDiagnostics.marks.some(m=>
                  m.media_event==='waiting'&&m.t>4)""",timeout=11000)
                position=await page.evaluate("""()=>{
                    const m=callDiagnostics.marks.find(x=>x.media_event==='waiting'&&x.t>4);
                    return [m.at_ms,m.t]
                }""")
            elif mode in ('hole','both','series') or repair:
                await page.wait_for_function("""()=>callDiagnostics.marks.some(m=>
                  m.media_event==='waiting'&&m.sequence===2)""",timeout=10000)
                position=await page.evaluate("""offset=>{
                    const m=callDiagnostics.marks.find(x=>x.media_event==='waiting'&&x.sequence===2);
                    return [m.at_ms,m.t-offset]
                }""",removed['offset'])
                if repair:
                    await asyncio.sleep(.85)
                    site.later.set()
                if mode in ('both','series'):
                    await page.wait_for_function("""()=>{const p=h3.player,c=p.current;
                      return !p.speechStream&&!p.switching&&c.item.sequence===2&&p.mediaTime(c)>1.92
                    }""",timeout=12000)
                    cut_at=await page.evaluate("()=>[performance.now(),h3.player.mediaTime(h3.player.current)]")
                    site.cut.set()
                    await asyncio.wait_for(site.reconnected.wait(),6)
                    assert site.cursors==[0,8],site.cursors
            elif mode=='gap':
                # Expose the observed split TimeRanges without removing any media frames.
                position=await page.evaluate("""()=>{
                  const p=h3.player,c=p.current,v=c.entry.video,t=v.currentTime;
                  if(!c.entry.stream)throw Error('Expected stream');
                  Object.defineProperty(v,'buffered',{configurable:true,value:{
                    length:2,start:i=>i?t+.75:0,end:i=>i?c.item.streamOffset+c.item.duration:t}});
                  v.playbackRate=0; v.dispatchEvent(new Event('waiting'));
                  return [performance.now(),p.mediaTime(c)]
                }""")
                await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='stream_fallback')",timeout=5000)
                await page.evaluate("""()=>{
                  const v=h3.player.directVideo;
                  delete v.buffered;v.playbackRate=1;
                }""")
            elif mode=='clean':
                position=None
            else:
                position=await page.evaluate("()=>[performance.now(),h3.player.mediaTime(h3.player.current)]")
                if mode=='stale':site.revision=2
                site.cut.set()
                if mode in ('hung','stopped'):
                    await page.wait_for_function('!!h3.player.interrupted')
                    await page.click('#hangup' if mode=='hung' else '#stop',timeout=1500)
                if mode!='hung':
                    await asyncio.wait_for(site.reconnected.wait(),6)
                    assert site.cursors==[0,8],site.cursors
            truncated=mode in ('stale','hung','stopped') or args.baseline and mode not in ('gap','clean','hole','repair','series')
            if truncated:
                await page.wait_for_timeout(2500)
            else:
                await page.wait_for_function("n=>callDiagnostics.marks.some(m=>m.name==='speech_end'&&m.sequence===n)",
                                             arg=len(paths),timeout=34000)
            result=await page.evaluate(SNAPSHOT)
            result.update(mode=mode,cursors=site.cursors,acks=site.acks,position=position,removed=removed,cut_at=cut_at,
                          requests=site.requests,page_errors=errors,
                          telemetry=sorted(set(site.telemetry)&{'speech_interrupted','speech_resumed',
                            'connection_retry','input_submit','speech_route','connection_restored'}))
            starts=[x[0] for x in result['starts']]
            ends=[x[0] for x in result['ends']]
            print(mode,'starts',starts,'ends',ends,'fallback',result['stalled'],flush=True)
            assert not errors and not result['error'],result
            if mode=='boundary' and args.baseline:
                assert starts==[1] and not ends and result['queued']==[2,3,4],result
            elif mode=='series' and args.baseline:
                assert starts==[1,2,2,5] and ends==[1,2,5] and result['ends'][1][2]<2500,result
                result['resume_ms']=round(result['starts'][2][1]-position[0])
            elif truncated:
                assert starts==([1,2,2] if mode in ('both','series') else [1,2]) and not result['queued'],result
                if not args.baseline:
                    assert ends==[1] and 'speech_resumed' not in [m[0] for m in result['interruptions']],result
            else:
                assert ends==list(paths),result
                if mode=='boundary':
                    # With a WebAudio tap the audio clock can reach the first
                    # 32 ms of clip 2. Direct audio may stop just before it.
                    n=1 if position[1]<removed['offset'] else 2
                    result['resume_ms']=round(result['starts'][n][1]-position[0])
                    assert starts==list(range(1,n+1))+list(range(n,5)),result
                    assert 140<=result['resume_ms']<1000,result
                    local=position[1]-(removed['offset'] if n==2 else 0)
                    assert abs(result['starts'][n][2]-local*1000)<120,result
                elif mode=='repair' and not args.baseline:
                    assert starts==[1,2,3,4] and not result['stalled'],result
                    assert [x[1] for x in result['repairs']]==['append','progress'],result
                    result['resume_ms']=round(result['repairs'][-1][2]-position[0])
                    assert 140<=result['resume_ms']<700,result
                    assert 0<result['repairs'][1][3]-result['repairs'][0][3]<.15,result
                elif mode in ('clean','loading'):
                    assert starts==[1,2,3,4],result
                else:
                    assert starts==([1,2,2,2] if mode in ('both','series') else [1,2,2])+list(paths)[2:],result
                    resumed=result['starts'][2]
                    assert abs(resumed[2]-position[1]*1000)<180,result
                    result['resume_ms']=round(resumed[1]-position[0])
                    if cut_at:
                        again=result['starts'][3]
                        assert abs(again[2]-cut_at[1]*1000)<180,result
                        result['reconnect_ms']=round(again[1]-cut_at[0])
                    if mode in ('gap','hole','both','series','repair_fail') and not args.baseline:
                        assert len(result['stalled'])==1 and result['resume_ms']<1400,result
                expected={item['sequence']:item['duration'] for _,item in schedule if item['event']=='segment'}
                assert all(abs(x[2]-1000*expected[x[0]])<130 for x in result['ends']),result
            if not args.baseline and mode=='fallback':
                assert all(route=='native' for _,route in site.requests),result
            if not args.baseline and mode in ('clean','gap','hole','both','series','repair','repair_fail'):
                assert site.requests.count((2,'gop'))==1 and (2,'native') not in site.requests,result
            if args.pcm:
                result['pcm']=await match_output(page,paths,mode=='series' and args.baseline)
            if mode!='hung':await page.click('#hangup')
            return result
        except Exception:
            print(mode,errors,await page.evaluate("window.h3?("+SNAPSHOT+")():null"),flush=True)
            raise
        finally:
            await page.close()
            server.should_exit=True
            await task


async def main(args):
    sys.path.insert(0,str(args.src.resolve()))
    last=5 if args.modes==['series'] else 2 if args.modes==['turns'] else 4
    if 'turns' in args.modes:assert last==2
    if 'series' in args.modes:assert last==5
    schedule,paths=fixture(LAB/'net-release',archive=args.archive,last=last)
    assert list(paths)==list(range(1,last+1))
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(channel='chrome',headless=True,args=['--mute-audio',
            '--autoplay-policy=no-user-gesture-required','--disable-renderer-backgrounding',
            '--disable-backgrounding-occluded-windows'])
        try:
            results=await asyncio.gather(*(trial(browser,args,m,schedule,paths) for m in args.modes))
            args.out.write_text(json.dumps(dict(chrome=browser.version,trials=results,
                source='closed-excerpt' if args.archive else 'net-release',
                after_append_throttle=args.throttle),indent=2)+'\n','utf8')
        finally:await browser.close()

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('src',type=Path)
    ap.add_argument('out',type=Path)
    ap.add_argument('--baseline',action='store_true')
    ap.add_argument('--pcm',action='store_true',help='Match 850 ms excerpts of element audio in series or repair trials')
    ap.add_argument('--archive',type=Path)
    ap.add_argument('--throttle',action='store_true',help='After append only, 180 ms and 1.2 Mbps')
    ap.add_argument('--modes',nargs='+',default=['fallback','web','gap','hole','stale','clean'])
    asyncio.run(main(ap.parse_args()))
