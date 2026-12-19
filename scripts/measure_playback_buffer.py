"""Opt-in live benchmark. Uses an isolated selftest state, real Chrome, provider and 8766."""
import asyncio, hashlib, json, os, shutil, sys, time, subprocess
from pathlib import Path
import httpx, uvicorn
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / 'releases/latent-20261214-live'
QA = ROOT / 'qa-records/stutter'
ANCHOR = 'h3idle/archived-cast/2b47c4d64503eb5cb62faeff.tail'
WEB = 'http://127.0.0.1:8870'
GPU = 'http://127.0.0.1:8766'
TURNS = [(1.1,'晚上好，你今天过得怎么样？'), (2.4,'向我挥一下手，跟我打个招呼。'),
         (1.4,'你最喜欢什么颜色？'), (3.7,'轻轻点一下头，告诉我为什么。'),
         (0.85,'你喜欢看星星吗？'), (2.2,'那你想去哪里看星星？')]

LONG = '--long-dialogue' in sys.argv
if LONG:
    QA = ROOT / 'qa-records/long-dialogue'
    TURNS = [(1.1,'请一边轻轻摆动手里的星星魔杖，一边用大约二十秒讲一个小星星迷路又回家的温暖故事，要有完整的结尾。')]
    if '--conversation' in sys.argv:
        TURNS += [(1.2,'小星星回家后说了什么？请用一句话告诉我。'),
                  (1.5,'请用大约四十秒讲讲小星星第二天的冒险，边说边轻轻挥动魔杖，讲到故事结束。')]

def prepare(label, source):
    out = QA / label
    assert out.resolve().parent==QA.resolve()
    out.mkdir(parents=True)
    for tree in ['app','static']:
        shutil.copytree(source/tree,out/tree,ignore=shutil.ignore_patterns('__pycache__','*.bak*'))
    for tree in ['characters','runtime/asr']:
        shutil.copytree(LIVE/tree,out/tree,copy_function=os.link)
    for f in ['runtime/'+ANCHOR+'.png','runtime/'+ANCHOR+'.handoff','handoff-cache/'+ANCHOR+'.safetensors']:
        (out/f).parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(LIVE/f,out/f)
    assert hashlib.sha256((out/f).read_bytes()).hexdigest()=='6f132250f95e44b3308a2a4518593e1ec0f33f39b3b0c4fcee39f6291fab0e68'
    shot = json.loads((LIVE/'state/selftest.json').read_bytes())
    assert shot['fields']['identity']=='Human, Fairy' and 'adult' in shot['fields']['age']
    (out/'state').mkdir()
    (out/'state/selftest.json').write_text(json.dumps(dict(shot,tail=ANCHOR+'.png')),'utf8')
    (out/'evidence').mkdir()
    os.environ.update(H3_SELFTEST='1',H3_CPU_PARTITION='0',H3_HANDOFF='latent',H3_EXTERNAL_LLM='1',
        H3_CONTINUATION_STEPS='4',H3_STEPS='4',H3_HEAD_FRAMES='100',H3_SAMPLER='euler_ancestral',
        H3_DIALOGUE_STEPS='3',H3_WINDOW_MODE='chain124',H3_SUBTITLE_REPAIR='0',H3_MIC_ENABLED='1',
        H3_TELA_URL=GPU,H3_LLM_URL='https://api.deepseek.com/v1',H3_LLM_MODEL='deepseek-chat',
        H3_LLM_FALLBACK_URL='https://api.deepseek.com/v1',H3_LLM_FALLBACK_MODEL='deepseek-chat',
        H3_LLM_KEY_FILE=str(ROOT/'.deepseek_key'),H3_LLM_FALLBACK_KEY=(ROOT/'.deepseek_key').read_text().strip(),
        H3_PIPELINE_TIMELINE=str(out/'timeline.jsonl'))
    sys.path.insert(0,str(out))
    return out

async def exercise(out,count):
    from app import server,lifecycle,director,media
    metrics=[]
    if '--delay' in sys.argv:
        from app import conversation
        original = conversation.prepare
        delay = float(sys.argv[sys.argv.index('--delay')+1])
        assert 0 < delay < 30
        async def delayed(*args, **kwargs):
            metrics.append(dict(name='injected_direction_delay', seconds=delay))
            await asyncio.sleep(delay)
            return await original(*args, **kwargs)
        conversation.prepare = delayed
    render=media.render
    async def timed(*a,**kwargs):
        t=time.time()
        data=await render(*a,**kwargs)
        metrics.append(dict(name=a[2].stem,start=t,end=time.time(),steps=a[1]['steps'],
           frames=a[1]['frames'],timing=data['timing'],tela=data['job']['tela']))
        return data
    media.render=timed
    @server.app.middleware('http')
    async def observe(req,call_next):
        t=time.time()
        r=await call_next(req)
        if req.url.path.endswith(('/idle/next','.mp4','/messages')):
            metrics.append(dict(path=req.url.path,start=t,end=time.time(),status=r.status_code,reason=r.headers.get('X-Idle-Reason')))
        return r
    assert director.SELFTEST and director.STATE==out/'state/selftest.json'
    lifecycle.LOCAL=False
    web=uvicorn.Server(uvicorn.Config(server.app,host='127.0.0.1',port=18873,log_level='warning',access_log=False))
    task=asyncio.create_task(web.serve())
    while not web.started:
        if task.done():return await task
        await asyncio.sleep(.1)
    try:
        async with async_playwright() as pw:
            mic=[]
            if '--voice' in sys.argv:
                wav=out/'utterance.wav'
                src=Path(sys.argv[sys.argv.index('--voice')+1]).resolve()
                subprocess.run(['ffmpeg','-v','error','-i',str(src),'-vn','-ar','48000','-ac','1',
                    '-af','adelay=2500:all=1,apad=pad_dur=20',str(wav)],check=True)
                mic=['--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream',
                     '--use-file-for-fake-audio-capture='+str(wav)+'%noloop']
            browser=await pw.chromium.launch(channel='chrome',headless=True,args=[*mic,'--mute-audio',
                '--autoplay-policy=no-user-gesture-required','--disable-background-timer-throttling'])
            page=await browser.new_page(viewport=dict(width=412,height=800))
            page.on('pageerror',lambda e:print('pageerror',e))
            if '--direct' in sys.argv:
                # Chrome emulation of the iOS single-element branch, not WebKit.
                await page.add_init_script("Object.defineProperty(navigator,'platform',{value:'MacIntel'});Object.defineProperty(navigator,'maxTouchPoints',{value:5})")
            latency=int(os.environ.get('QA_LATENCY_MS',100))
            rate=int(os.environ.get('QA_DOWN_BPS',4000000))
            if '--mobile' in sys.argv:
                cdp=await page.context.new_cdp_session(page)
                await cdp.send('Network.enable')
                await cdp.send('Network.emulateNetworkConditions',dict(offline=False,latency=latency,downloadThroughput=rate//8,uploadThroughput=200000))
            await page.goto('http://127.0.0.1:18873/')
            await page.wait_for_function('window.h3?.player.lastEndpoint',timeout=40000)
            print(await page.evaluate('[h3.build,h3.session,h3.player.directAudio]'))
            if '--direct' in sys.argv:
                await page.evaluate("""()=>{
                  const p=h3.player;
                  if(!p.directAudio)throw Error('Expected direct audio');
                  p.unlock();
                  // Analyser tap for the QA recording only. Keep one persistent video.
                  p.audio=new AudioContext();p.master=p.audio.createGain();p.master.connect(p.audio.destination);
                  p.recordDest=p.audio.createMediaStreamDestination();p.master.connect(p.recordDest);
                  const tap=p.audio.createAnalyser();tap.fftSize=256;
                  p.audio.createMediaElementSource(p.directVideo).connect(tap);tap.connect(p.master);
                  const preload=p.preload.bind(p);
                  p.preload=async (...args)=>{
                    const e=await preload(...args);
                    if(e.video===p.directVideo){e.analyser=tap;e.audioSamples=new Float32Array(256)}
                    return e;
                  };
                }""")
            await page.evaluate("""async()=>{
              const p=h3.player;window.samples=[];window.uiChanges=[];
              for(const id of ['phase','error']){
                const el=document.getElementById(id);
                const observe=()=>uiChanges.push({at:performance.now(),id,text:el.textContent,visible:!!el.getClientRects().length});
                observe();
                new MutationObserver(observe).observe(el,{childList:true,subtree:true,characterData:true});
              }
              const measure=p.measure.bind(p);
              p.measure=(now,fb)=>{
                measure(now,fb);
                const cur=p.current,v=cur.entry.video;
                samples.push([Math.round(now),cur.item.sequence||cur.item.id,cur.item.kind||'speech',
                  Math.round(v.currentTime*1000),v.getVideoPlaybackQuality?.().droppedVideoFrames,!!cur.breath||!!cur.held]);
              };
              await p.startRecording();
            }""")
            try:
                for n,(delay,msg) in enumerate(TURNS[:1 if mic else count],1):
                    if mic:
                        await page.locator('#join').click()
                    else:
                        await asyncio.sleep(delay)
                        print(time.strftime('%H:%M:%S'),'input',n,msg)
                        await page.locator('#input').fill(msg)
                        if '--instant' not in sys.argv:await asyncio.sleep(.8)
                        await page.locator('#input').press('Enter')
                    await page.wait_for_function("""([n,waitFinal])=>callDiagnostics.marks.filter(m=>m.name==='speech_end'&&m.sequence&&(!waitFinal||m.final_segment)).length>=n
                        ||callDiagnostics.marks.some(m=>m.name==='backend_failure')""",arg=[n,LONG],timeout=95000 if LONG else 60000)
                    print(time.strftime('%H:%M:%S'),await page.evaluate("""()=>callDiagnostics.marks.filter(m=>
                        ['input_submit','first_frame','first_sound','speech_end','backend_failure'].includes(m.name)).slice(-4)
                        .map(m=>[m.name,Math.round(m.at_ms),m.reason])"""))
                    if await page.evaluate("callDiagnostics.marks.some(m=>m.name==='backend_failure')"):break
                await asyncio.sleep(2 if LONG else 6)
            finally:
                if '--mobile' in sys.argv:
                    # The experiment is over. Don't throttle uploading the recording.
                    await cdp.send('Network.emulateNetworkConditions',dict(offline=False,latency=0,downloadThroughput=-1,uploadThroughput=-1))
                await page.evaluate("h3.player.stopRecording('playback').then(()=>true)")
                data=await page.evaluate("""()=>({sid:h3.session,build:h3.build,origin:performance.timeOrigin,
                    samples,uiChanges,prefetch:h3.idlePrefetch,errors:callDiagnostics.errors,marks:callDiagnostics.marks})""")
                data.update(chrome=browser.version,mobile='--mobile' in sys.argv,voice=bool(mic),
                            direct='--direct' in sys.argv,latency_ms=latency if '--mobile' in sys.argv else 0,
                            down_bps=rate if '--mobile' in sys.argv else None)
                data['network']=await page.evaluate("""()=>performance.getEntriesByType('resource')
                    .filter(r=>r.name.includes('/segments/')||r.name.endsWith('/messages'))
                    .map(r=>[new URL(r.name).pathname,r.startTime,r.responseStart,r.responseEnd,r.encodedBodySize])""")
                (out/'browser.json').write_text(json.dumps(data,indent=1,ensure_ascii=False),'utf8')
                print('errors',data['errors'])
                await page.evaluate("document.getElementById('hangup').click()")
                await asyncio.sleep(.6)
                await browser.close()
    finally:
        for sess in list(server.sessions.values()):await server.close_session(sess.id,'qa_cleanup')
        web.should_exit=True
        await task
        (out/'metrics.json').write_text(json.dumps(metrics,indent=1),'utf8')

async def main():
    label=sys.argv[1]
    source=QA/sys.argv[3] if len(sys.argv)>3 and not sys.argv[3].startswith('--') else LIVE
    out=prepare(label,source)
    async with httpx.AsyncClient(timeout=12,trust_env=False) as c:
        async def active():
            return (await c.get(WEB+'/api/health')).raise_for_status().json()['active_sessions']
        until=time.monotonic()+600
        lifecycle_log=LIVE/'runtime/hangup.jsonl'
        while True:
            if time.monotonic()>until:raise TimeoutError('occupied')
            try:
                if await active()==0:
                    sid=(await c.post(WEB+'/api/sessions',json={'character':'einstein'})).raise_for_status().json()['id']
                    print('no-message lease',sid)
                    try:
                        if await active()==1:break
                    except httpx.HTTPError:
                        pass
                    await c.delete(WEB+'/api/sessions/'+sid)
            except httpx.ConnectError:
                pass
            # Avoid hitting the provider health endpoint in a tight loop.
            # A close only wakes the check. The API must confirm zero users.
            with lifecycle_log.open('rb') as stream:
                stream.seek(0,2)
                for _ in range(100):
                    await asyncio.sleep(.1)
                    if b'"event": "closed"' in stream.read():break
        try:
            for i in range(120):
                try:
                    h=(await c.get(GPU+'/health')).json()
                    if h['ready']:
                        assert not h['jobs_in_progress'] and not h['jobs_queued']
                        break
                except httpx.HTTPError:pass
                await asyncio.sleep(1)
            else:raise TimeoutError('8766')
            work=asyncio.create_task(exercise(out,int(sys.argv[2]) if len(sys.argv)>2 else 6))
            try:
                while not work.done():
                    if await active()!=1:raise RuntimeError('live occupancy changed')
                    await asyncio.wait([work],timeout=3)
                await work
            finally:
                if not work.done():
                    work.cancel()
                    await asyncio.gather(work,return_exceptions=True)
        finally:
            print('release', (await c.delete(WEB+'/api/sessions/'+sid)).status_code)

if __name__=='__main__':
    asyncio.run(main())

