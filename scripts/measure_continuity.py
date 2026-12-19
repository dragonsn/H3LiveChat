"""Opt-in live benchmark. Uses an isolated selftest state, real Chrome, provider and 8766."""
import asyncio, hashlib, json, os, shutil, sys, time, subprocess
from pathlib import Path
import httpx, uvicorn
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / 'releases/latent-20261214-live'
QA = ROOT / 'qa-records/continuity'
ANCHOR = 'h3idle/archived-cast/2b47c4d64503eb5cb62faeff.tail'
WEB = 'http://127.0.0.1:8870'
GPU = 'http://127.0.0.1:8766'
TURNS = [(1.1,'晚上好，你今天过得怎么样？'), (2.4,'向我挥一下手，跟我打个招呼。'),
         (1.4,'你最喜欢什么颜色？'), (3.7,'轻轻点一下头，告诉我为什么。'),
         (0.85,'你喜欢看星星吗？'), (2.2,'那你想去哪里看星星？')]
if '--motion' in sys.argv:
    TURNS=[(2.3,'一直轻轻地左右摆动身体，跟我打招呼。'),
           (4.1,'保持节奏，向我挥一下手。'),(3.2,'你最喜欢什么颜色？'),
           (2.7,'停下动作，说一句晚安。')]

def prepare(label, source):
    out = QA / label
    assert out.resolve().parent == QA.resolve()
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
    from app import server,lifecycle,director
    assert director.SELFTEST and director.STATE==out/'state/selftest.json'
    # Measure connection setup vs waiting on upstream without logging any headers or content.
    from app import providers
    async def timing(request):
        if request.method!='POST':return
        start=time.perf_counter()
        async def trace(name,info):
            if name.endswith(('.complete','.failed')):
                with (out/'network.jsonl').open('a') as f:
                    print(json.dumps(dict(at=time.time(),event=name,elapsed=time.perf_counter()-start)),file=f)
        request.extensions['trace']=trace
    providers.client(providers.configuration()[0]).event_hooks['request'].append(timing)
    lifecycle.LOCAL=False
    web=uvicorn.Server(uvicorn.Config(server.app,host='127.0.0.1',port=18885,log_level='warning',access_log=False))
    task=asyncio.create_task(web.serve())
    while not web.started:
        if task.done():return await task
        await asyncio.sleep(.1)
    try:
        async with async_playwright() as pw:
            mic='--mic' in sys.argv
            args=['--mute-audio','--autoplay-policy=no-user-gesture-required','--disable-background-timer-throttling']
            if mic:
                base=QA/'baseline'
                src=base/'runtime'/json.loads((base/'browser.json').read_bytes())['sid']
                with (out/'input.pcm').open('wb') as pcm:
                    pcm.write(bytes(2*48000*2))
                    for n in range(count):
                        raw=subprocess.check_output(['ffmpeg','-v','error','-i',str(src/f'{n+1:04d}.mp4'),
                            '-vn','-ac','1','-ar','48000','-f','s16le','-'])
                        pcm.write(raw)
                        pcm.write(bytes(2*48000*17-len(raw)))
                subprocess.run(['ffmpeg','-v','error','-ar','48000','-ac','1','-f','s16le','-i',
                                str(out/'input.pcm'),str(out/'input.wav')],check=True)
                args+=['--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream',
                       '--use-file-for-fake-audio-capture='+str(out/'input.wav')+'%noloop']
            browser=await pw.chromium.launch(channel='chrome',headless=True,args=args)
            page=await browser.new_page(viewport=dict(width=412,height=800))
            cdp=await page.context.new_cdp_session(page)
            async def network(slow):
                await cdp.send('Network.enable')
                await cdp.send('Network.emulateNetworkConditions',dict(offline=False,
                  latency=120 if slow else 0,downloadThroughput=312500 if slow else -1,
                  uploadThroughput=156250 if slow else -1))
            if '--mobile' in sys.argv:await network(True)
            page.on('pageerror',lambda e:print('pageerror',e))
            await page.goto('http://127.0.0.1:18885/')
            await page.wait_for_function('window.h3?.player.lastEndpoint',timeout=40000)
            print(await page.evaluate('[h3.build,h3.session]'))
            await page.evaluate('h3.player.startRecording()')
            try:
                if mic:
                    await page.evaluate("document.getElementById('join').click()")
                    await page.wait_for_function("h3.active",timeout=15000)
                for n,(delay,msg) in enumerate(TURNS[:count],1):
                    if not mic:
                        await asyncio.sleep(delay)
                        print(time.strftime('%H:%M:%S'),'input',n,msg)
                        await page.locator('#input').fill(msg)
                        await page.locator('#input').press('Enter')
                    await page.wait_for_function("""n=>callDiagnostics.marks.filter(m=>m.name==='speech_end'&&m.sequence).length>=n
                        ||callDiagnostics.marks.some(m=>m.name==='backend_failure')""",arg=n,timeout=60000)
                    print(time.strftime('%H:%M:%S'),await page.evaluate("""()=>callDiagnostics.marks.filter(m=>
                        ['input_submit','first_frame','first_sound','speech_end','backend_failure'].includes(m.name)).slice(-4)
                        .map(m=>[m.name,Math.round(m.at_ms),m.reason])"""))
                    if await page.evaluate("callDiagnostics.marks.some(m=>m.name==='backend_failure')"):break
                await asyncio.sleep(6)
            finally:
                if '--mobile' in sys.argv:await network(False)
                data=await page.evaluate("""()=>({sid:h3.session,build:h3.build,origin:performance.timeOrigin,
                    prefetch:h3.idlePrefetch,errors:callDiagnostics.errors,marks:callDiagnostics.marks})""")
                data.update(chrome=browser.version,throttled='--mobile' in sys.argv,microphone=mic)
                (out/'browser.json').write_text(json.dumps(data,indent=1,ensure_ascii=False),'utf8')
                print('errors',data['errors'])
                await page.evaluate("""async()=>{const r=h3.player.recording;
                  await new Promise(done=>{r.recorder.onstop=done;r.recorder.stop()});
                  window.recorded=new Blob(r.chunks,{type:r.recorder.mimeType});
                  h3.player.recording=null}""")
                # Read the completed MediaRecorder data directly, avoiding a large HTTP upload.
                import base64
                with (out/'evidence/playback.webm').open('wb') as f:
                    for i in range(0,await page.evaluate('recorded.size'),524288):
                        encoded=await page.evaluate("""offset=>new Promise(resolve=>{
                           const reader=new FileReader();reader.onload=()=>resolve(reader.result.split(',')[1]);
                           reader.readAsDataURL(recorded.slice(offset,offset+524288))})""",i)
                        f.write(base64.b64decode(encoded))
                await page.evaluate("document.getElementById('hangup').click()")
                await asyncio.sleep(.6)
                await browser.close()
    finally:
        web.should_exit=True
        await task

async def main():
    label=sys.argv[1]
    source=QA/sys.argv[3] if len(sys.argv)>3 else LIVE
    out=prepare(label,source)
    async with httpx.AsyncClient(timeout=12,trust_env=False) as c:
        async def health():
            return (await c.get(WEB+'/api/health')).raise_for_status().json()
        for _ in range(215):
            h=await health()
            if not h['active_sessions'] and h['tela'].get('sleeping'):
                sid=(await c.post(WEB+'/api/sessions',json={'character':'einstein'})).raise_for_status().json()['id']
                if (await health())['active_sessions']==1:break
                await c.delete(WEB+'/api/sessions/'+sid)
                await asyncio.sleep(4)
            await asyncio.sleep(2.1)
        else:raise RuntimeError('busy')
        print('no-message lease',sid)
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
    asyncio.run(main())

