"""Real Chrome + real provider + 8870-managed Tela. Run only on an idle host."""
import argparse, asyncio, hashlib, json, os, shutil, subprocess, sys, time
from pathlib import Path
import httpx, uvicorn
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT/'releases/latent-20261214-live'
LAB = ROOT/'qa-records/flow1892'
ANCHOR = 'h3idle/archived-cast/2b47c4d64503eb5cb62faeff.tail'
PROMPTS = [(2.6, '今天想去哪儿散步？'), (2.0, '向我挥一下手，跟我打个招呼。'),
           (5.6, '你最喜欢什么颜色？'), (7.3, '轻轻点一下头，说准备好了。'),
           (3.9, '你最喜欢什么天气？'), (6.2, '给我一句简短的晚安祝福吧。')]
WEB = 'http://127.0.0.1:8870'
GPU = 'http://127.0.0.1:8766'

def setup(out, src):
    out.mkdir(parents=True)
    for d in ('app','static'):
        shutil.copytree(src/d, out/d, ignore=shutil.ignore_patterns('__pycache__','*.bak*'))
    for d in ('characters','runtime/asr'):
        shutil.copytree(LIVE/d, out/d, copy_function=os.link)
    for f in ('runtime/engine.json','runtime/'+ANCHOR+'.png','runtime/'+ANCHOR+'.handoff',
              'handoff-cache/'+ANCHOR+'.safetensors'):
        (out/f).parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(LIVE/f,out/f)
    assert hashlib.sha256((out/f).read_bytes()).hexdigest()=='6f132250f95e44b3308a2a4518593e1ec0f33f39b3b0c4fcee39f6291fab0e68'
    shot=json.loads((LIVE/'state/selftest.json').read_bytes())
    assert shot['fields']['identity']=='Human, Fairy' and 'adult' in shot['fields']['age']
    (out/'state').mkdir()
    (out/'state/selftest.json').write_text(json.dumps(dict(shot,tail=ANCHOR+'.png')),'utf8')
    (out/'evidence').mkdir()
    os.environ.update(H3_SELFTEST='1',H3_CPU_PARTITION='0',H3_HANDOFF='latent',
        H3_EXTERNAL_LLM='1',H3_CONTINUATION_STEPS='4',H3_HEAD_FRAMES='100',H3_MIC_ENABLED='1',
        H3_DIALOGUE_STEPS='3',H3_WINDOW_MODE='chain124',H3_SUBTITLE_REPAIR='0',
        H3_LLM_URL='https://api.deepseek.com/v1',H3_LLM_MODEL='deepseek-chat',
        H3_LLM_KEY_FILE=str(ROOT/'.deepseek_key'),H3_LLM_FALLBACK_URL='https://api.deepseek.com/v1',
        H3_LLM_FALLBACK_MODEL='deepseek-chat',H3_LLM_FALLBACK_KEY=(ROOT/'.deepseek_key').read_text().strip(),
        H3_STEPS='4',H3_WIDTH='320',H3_HEIGHT='512',H3_SAMPLER='euler_ancestral',H3_TELA_URL=GPU)
    sys.path.insert(0,str(out))

def mic_track(folder):
    # A genuine H3 voice from our own fictional self-test, never a user's call.
    baseline=LAB/'before'
    session=json.loads((baseline/'browser.json').read_bytes())['sid']
    args=['ffmpeg','-v','error']
    filters=[]
    for i,n in enumerate([2,1,4]):
        args.extend(['-i',str(baseline/'runtime'/session/f'{n:04}.mp4')])
        filters.append(f'[{i}:a]aresample=48000,adelay={3200+i*19000}:all=1[a{i}]')
    filters.append('[a0][a1][a2]amix=inputs=3:normalize=0,apad=whole_dur=75[out]')
    path=folder/'microphone.wav'
    subprocess.run([*args,'-filter_complex',';'.join(filters),'-map','[out]','-ac','1',str(path)],check=True)
    return ['--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream',
            f'--use-file-for-fake-audio-capture={path}%noloop']

async def exercise(args,out):
    from app import server, director, lifecycle
    assert director.SELFTEST and director.STATE == out/'state/selftest.json'
    lifecycle.LOCAL=False
    web=uvicorn.Server(uvicorn.Config(server.app,host='127.0.0.1',port=18892,log_level='warning',access_log=False))
    task=asyncio.create_task(web.serve())
    try:
        while not web.started:
            if task.done():return await task
            await asyncio.sleep(.1)
        if args.webkit or args.direct:
            os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(ROOT/'tools/playwright')
        async with async_playwright() as pw:
            if args.webkit:
                assert not args.mobile and not args.voice
                browser=await pw.webkit.launch(headless=True)
                viewport=dict(width=412,height=800)
                ctx=await browser.new_context(viewport=viewport,has_touch=True,is_mobile=True,
                    record_video_dir=str(out/'evidence'),record_video_size=viewport)
            else:
                devices=mic_track(out) if args.voice else []
                browser=await pw.chromium.launch(channel='chrome',headless=True,args=[*devices,
                    '--mute-audio','--autoplay-policy=no-user-gesture-required','--disable-background-timer-throttling'])
                viewport=dict(width=412,height=800)
                direct=dict(user_agent=pw.devices['iPhone 13']['user_agent'],has_touch=True,is_mobile=True,
                            record_video_dir=str(out/'evidence'),record_video_size=viewport) if args.direct else {}
                ctx=await browser.new_context(viewport=viewport,**direct)
            page=await ctx.new_page()
            page.on('pageerror',lambda e:print('pageerror',e))
            if args.mobile:
                cdp=await ctx.new_cdp_session(page)
                await cdp.send('Network.enable')
                await cdp.send('Network.emulateNetworkConditions',dict(offline=False,latency=100,
                               downloadThroughput=500000,uploadThroughput=200000))
            await page.goto('http://127.0.0.1:18892/')
            await page.wait_for_function('window.h3?.player.current?.item.id',timeout=45000)
            print(browser.version, await page.evaluate('[h3.build,h3.session]'))
            assert await page.evaluate('h3.player.directAudio')==bool(args.webkit or args.direct)
            await page.evaluate("""async()=>{
              const p=h3.player;window.samples=[];
              const measure=p.measure.bind(p);
              p.measure=(now,...rest)=>{
                const c=p.current,v=c?.entry.video;
                samples.push([+now.toFixed(1),c?.item.id||c?.item.sequence,c?.item.kind||'speech',
                  !!(c?.held||c?.breath||v?.ended||v?.paused||v?.readyState<2),+v?.currentTime.toFixed(3),
                  v?.getVideoPlaybackQuality?.().droppedVideoFrames,document.getElementById('error').textContent]);
                return measure(now,...rest)
              };
              if(p.directAudio){
                window.recordStart=performance.now();
                p.emit('recording_start',{audio_captured:false});
              }else await p.startRecording()
            }""")
            try:
                if args.voice:
                    await page.evaluate("document.getElementById('join').click()")
                    await page.wait_for_function("h3.active && h3.connection.voice==='open'",timeout=10000)
                for n,(delay,msg) in enumerate(PROMPTS[:3 if args.voice else args.count],1):
                    if not args.voice:
                        await asyncio.sleep(delay)
                        print(time.strftime('%X'),'input',n,msg)
                        await page.locator('#input').fill(msg)
                        await page.locator('#input').press('Enter')
                    await page.wait_for_function("""n=>callDiagnostics.marks.filter(m=>m.name==='speech_end'&&m.sequence).length>=n
                        ||callDiagnostics.marks.some(m=>m.name==='backend_failure')""",arg=n,timeout=65000)
                    print(time.strftime('%X'),await page.evaluate("""()=>callDiagnostics.marks.filter(m=>
                        ['input_submit','first_frame','first_sound','speech_end','backend_failure'].includes(m.name)).slice(-4)
                        .map(m=>[m.name,Math.round(m.at_ms),m.reason])"""))
                    if await page.evaluate("callDiagnostics.marks.some(m=>m.name==='backend_failure')"):break
                await asyncio.sleep(10)
            finally:
                if args.mobile:
                    await cdp.send("Network.emulateNetworkConditions",dict(offline=False,latency=0,
                        downloadThroughput=-1,uploadThroughput=-1))
                if args.webkit or args.direct:
                    duration=await page.evaluate('(performance.now()-window.recordStart)/1000')
                    (out/'evidence/playback.json').write_text(json.dumps(dict(duration_s=duration,source='Playwright direct audio viewport')))
                else:
                    await page.evaluate("h3.player.stopRecording('playback')")
                data=await page.evaluate("""()=>({sid:h3.session,build:h3.build,origin:performance.timeOrigin,
                    prefetch:h3.idlePrefetch,errors:callDiagnostics.errors,marks:callDiagnostics.marks,samples})""")
                data.update(chrome=None if args.webkit else browser.version,webkit=browser.version if args.webkit else None,mobile=args.mobile,voice=args.voice,motion=args.motion,direct=args.direct,rapid=args.rapid)
                (out/'browser.json').write_text(json.dumps(data,ensure_ascii=False),'utf8')
                print('errors',data['errors'])
                await page.evaluate("document.getElementById('hangup').click()")
                await asyncio.sleep(1)
                video=page.video
                await ctx.close()
                if args.webkit or args.direct:
                    await video.save_as(str(out/'evidence/playback.webm'))
                await browser.close()
    finally:
        web.should_exit=True
        await task

async def main(args):
    out=LAB/args.name
    setup(out,args.src)
    async with httpx.AsyncClient(timeout=12,trust_env=False) as c:
        async def health():
            return (await c.get(WEB+'/api/health')).raise_for_status().json()
        h=await health()
        for _ in range(180):
            if not h['active_sessions'] and h['tela'].get('sleeping'): break
            path=LIVE/"runtime/hangup.jsonl"
            for i in range(35):
                await asyncio.sleep(.12)
                with path.open("rb") as f:
                    f.seek(max(0,path.stat().st_size-200))
                    if b'"released"' in f.readlines()[-1]:break
            h=await health()
        else:
            raise RuntimeError('host in use')
        sid=(await c.post(WEB+'/api/sessions',json={'character':'einstein'})).raise_for_status().json()['id']
        print('no-message lease',sid,flush=True)
        try:
            for i in range(90):
                try:
                    h=(await c.get(GPU+'/health')).json()
                    if h['ready']:
                        assert not h['jobs_in_progress'] and not h['jobs_queued']
                        break
                except httpx.HTTPError:pass
                await asyncio.sleep(1)
            else:raise TimeoutError('8766')
            work=asyncio.create_task(exercise(args,out))
            try:
                while not work.done():
                    if (await health())['active_sessions']!=1:raise RuntimeError('live occupancy changed')
                    await asyncio.wait([work],timeout=3)
                await work
            finally:
                if not work.done():
                    work.cancel()
                    await asyncio.gather(work,return_exceptions=True)
        finally:
            print('release', (await c.delete(WEB+'/api/sessions/'+sid)).status_code)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('name')
    p.add_argument('--src',type=Path,default=LIVE)
    p.add_argument('--mobile',action='store_true')
    p.add_argument('--voice',action='store_true')
    p.add_argument('--webkit',action='store_true')
    p.add_argument('--direct',action='store_true',help='Chrome with iPhone UA, direct audio, silent viewport recording')
    p.add_argument('--motion',action='store_true')
    p.add_argument('--rapid',action='store_true',help='submit 400 ms after each reply')
    p.add_argument('--count',type=int,default=6)
    args=p.parse_args()
    if args.motion:
        PROMPTS=[(2.6,'请展开翅膀，一直向前飞，和我说声出发吧。'),
                 (2.0,'朝我挥一下手，说你好。'),(5.6,'飞到云朵上面能看到什么？'),
                 (7.3,'飞行时抬头看看天空，告诉我你看到了什么。'),
                 (3.9,'最喜欢哪一朵云？'),(6.2,'向我挥手说再见。')]
    if args.rapid:
        assert not args.voice
        PROMPTS=[(.4,text) for _,text in PROMPTS]
    asyncio.run(main(args))



