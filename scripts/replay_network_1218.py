"""Isolated 39-segment real-time replay of sanitized events on 127.0.0.1."""
import asyncio,time,json,sys,socket
from pathlib import Path
import uvicorn
from fastapi import FastAPI,Request
from fastapi.responses import FileResponse,StreamingResponse,Response
from fastapi.staticfiles import StaticFiles
from playwright.async_api import async_playwright
import argparse
root=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--src',type=Path,required=True,help='Extracted release including static and app')
parser.add_argument('--media',type=Path,required=True,help='Directory containing 0533.mp4 through 0571.mp4')
parser.add_argument('--out',type=Path,required=True)
parser.add_argument('--tag',choices=['base','stage'],required=True)
parser.add_argument('--modes',nargs='+',choices=['clean','ack','hole','offline'],default=['clean','ack','hole','offline'])
args=parser.parse_args()
src=args.src.resolve()
w=args.out.resolve()
w.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(src))
from app.media import fragment_mp4
sid='012345abcdef'
api='/api/sessions/'+sid
seq0=533
folder=args.media.resolve()
events=json.loads((root/'docs/stutter-network-20261218/schedule.json').read_text('utf8'))
ready={i['sequence']:t for t,i in events if i['event']=='segment'}
async def test(browser,mode):
    out=w/(args.tag+'-'+mode)
    app=FastAPI()
    app.mount('/static',StaticFiles(directory=src/'static'))
    @app.get('/media/0533.mp4')
    async def preview():
        return FileResponse(folder/'0533.mp4')
    start=0
    requests=[]
    def elapsed(): return round(time.monotonic()-start,3)
    @app.get('/v2/')
    async def v2():return FileResponse(src/'static/v2.html')
    @app.post(api+'/messages')
    async def msg():
        nonlocal start
        start=time.monotonic()
        return dict(revision=1)
    @app.get(api+'/events')
    async def sse(after:int=0):
        async def data():
            yield ': connected\n\n'
            while not start: await asyncio.sleep(.02)
            for n,(t,i) in enumerate(events,1):
                if n<=after:continue
                await asyncio.sleep(max(0,t-elapsed()))
                yield f'id: {n}\ndata: '+json.dumps(i)+'\n\n'
            while True:
                await asyncio.sleep(4)
                yield ': ping\n\n'
        return StreamingResponse(data(),media_type='text/event-stream')
    @app.get(api+'/segments/{seq}.mp4')
    async def media(seq:int,request:Request,fragmented:bool=False,keyframes:bool=False):
        if seq not in ready:return Response(status_code=404)
        r=dict(seq=seq,request=elapsed(),mse=fragmented,byte_range=request.headers.get('range'))
        requests.append(r)
        await asyncio.sleep(max(0,ready[seq]-elapsed()))
        r['send']=elapsed()
        path=folder/f'{seq:04d}.mp4'
        headers={'Cache-Control':'private, max-age=3600'}
        if fragmented:
            data=await asyncio.to_thread(fragment_mp4,path,keyframes)
            return Response(data,media_type='video/mp4',headers=headers)
        if seq==537 and mode in ('hole','offline') and not r['byte_range'] and sum(i['seq']==seq and not i['mse'] for i in requests)==1:
            async def hole():
                data=path.read_bytes()
                yield data[:61440]
                await asyncio.sleep(35)
                yield data[61440:]
            return StreamingResponse(hole(),headers={**headers,'Content-Length':str(path.stat().st_size)},media_type='video/mp4')
        return FileResponse(path,headers=headers,media_type='video/mp4')
    acks=[]
    @app.post(api+'/played/{seq}')
    async def played(seq:int):
        acks.append([seq,elapsed()])
        if mode in ('ack','hole') and seq in [534,545,547] and sum(i[0]==seq for i in acks)==1:await asyncio.sleep(9)
        return {'ok':True}
    @app.api_route('/api/{path:path}',methods=['POST','GET','DELETE'])
    async def mock(path:str,request:Request):
        if path=='characters':return [dict(id='test',name='Test',prompt_name='Test')]
        if path=='assets':return {'test/breathe':dict(character='test',kind='breathe',url='/media/0533.mp4')}
        if path=='health':return dict(microphone_enabled=True)
        if path.endswith('/idle/next'):return Response(status_code=204)
        if path.endswith('telemetry'):
            await request.body()
            return {'ok':True}
        return dict(id=sid,revision=int(bool(start)),drained=False,preset='test',character='test',attachment='mock',turns=[],prompt='',cursor=0,language='zh',language_revision=0)
    sock=socket.socket()
    sock.bind(('127.0.0.1',0))
    base='http://127.0.0.1:'+str(sock.getsockname()[1])
    web=uvicorn.Server(uvicorn.Config(app,log_level='error',access_log=False,timeout_graceful_shutdown=2))
    task=asyncio.create_task(web.serve(sockets=[sock]))
    while not web.started:await asyncio.sleep(.04)
    p=await browser.new_page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,user_agent='Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Version/17.0 Mobile Safari/604.1')
    errors=[]
    p.on('pageerror',lambda e:errors.append(str(e)))
    await p.add_init_script('window.ManagedMediaSource=window.MediaSource;performance.setResourceTimingBufferSize(2000)')
    try:
        await p.goto(base+'/v2/')
        await p.wait_for_function("window.h3?.connection.status==='online' && h3.player.directAudio",timeout=9000)
        cdp=await p.context.new_cdp_session(p)
        await cdp.send('Network.enable')
        await cdp.send('Network.emulateNetworkConditions',dict(offline=False,latency=150,downloadThroughput=87500,uploadThroughput=125000))
        await p.evaluate("""async()=>{window.originTime=performance.now();window.sampling=[];
        setInterval(()=>{const c=h3.player.current;if(c?.item.sequence)sampling.push([performance.now()-originTime,c.item.sequence,c.entry.video.currentTime,c.held||false])},50);
        await h3.submit('test')}""")
        print(mode,'started',errors,flush=True)
        disconnected=False
        for _ in range(158):
            await asyncio.sleep(2)
            data=await p.evaluate("""()=>({marks:callDiagnostics.marks.filter(m=>['clip_start','speech_end','first_frame','stream_fallback','speech_reserve','speech_download','speech_interrupted','speech_resumed','player_error','connection_retry','speech_route','played_retry','played_delayed','speech_fetch_failed','speech_retry'].includes(m.name)||m.name==='media'&&['waiting','stalled','playing'].includes(m.media_event)).map(m=>({...m,at_ms:Math.round(m.at_ms-originTime)})), samples:sampling, network:performance.getEntriesByType('resource').filter(e=>e.name.includes('/segments/')).map(e=>[e.name.split('/segments/')[1],e.startTime-originTime,e.responseStart-originTime,e.responseEnd-originTime,e.encodedBodySize])})""")
            data.update(requests=requests,acks=acks,errors=errors)
            out.with_suffix('.json').write_text(json.dumps(data),'utf8')
            clips=[i['sequence'] for i in data['marks'] if i['name']=='clip_start' and i.get('sequence')]
            if mode=='offline' and not disconnected and 535 in clips:
                disconnected=True
                await p.evaluate("window.dispatchEvent(new Event('offline'))")
            if _%6==4:print(mode,elapsed(),clips[-3:],len(requests),errors[:1],flush=True)
            if any(m.get('final_segment') and m['name']=='speech_end' for m in data['marks']):break
        else:raise RuntimeError('timeout')
        first=next(i for i in data['marks'] if i['name']=='first_frame' and i.get('sequence')==seq0)
        beg=next(i for i in data['marks'] if i['name']=='clip_start' and i.get('sequence')==seq0)
        end=next(i for i in data['marks'] if i['name']=='speech_end' and i.get('final_segment'))
        print(mode,'finished',len(clips),first['at_ms'],end['at_ms']-beg['at_ms']-len(ready)*119000/24,errors,flush=True)
    except:
        print(mode,'ERROR',errors,await p.evaluate("document.body.innerText.slice(-220)"),flush=True)
        raise
    finally:
        await p.close()
        web.should_exit=True
        await task

async def main():
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(channel='chrome',headless=True,args=['--disable-gpu','--autoplay-policy=no-user-gesture-required','--disable-background-timer-throttling','--disable-renderer-backgrounding'])
        print(browser.version,flush=True)
        results=await asyncio.gather(*(test(browser,m) for m in args.modes),return_exceptions=True)
        await browser.close()
        for r in results:
            if isinstance(r,Exception):raise r
if __name__=='__main__':asyncio.run(main())
