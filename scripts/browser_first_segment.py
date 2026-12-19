"""Fresh local-only Chromium, real UI/voice websocket, synthetic mic (no hardware)."""
import asyncio,json,subprocess,os
from pathlib import Path
from urllib.parse import urlparse
from playwright.async_api import async_playwright

ROOT=Path(__file__).resolve().parents[1];E=ROOT/'evidence/first-segment';E.mkdir(exist_ok=True)
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(ROOT/'tools/playwright')
LONG='请原样说这三句话：今天阳光很好，我们一起去公园走走，看看花朵。路边的小鸟正在唱歌，微风吹过树叶，让人心情放松。等太阳慢慢落下，我们就一起回家，明天还可以再来。'

async def run(kind):
    args=['--mute-audio','--disable-gpu','--disable-background-networking','--disable-sync','--no-first-run']
    if kind=='mic':args += ['--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream',f'--use-file-for-fake-audio-capture={E / "fake-mic.wav"}']
    async with async_playwright() as p:
        b=await p.chromium.launch(channel='chrome',headless=True,args=args)
        c=await b.new_context(viewport={'width':1200,'height':1000},record_video_dir=str(E/'browser'),permissions=['microphone','camera'] if kind=='mic' else [])
        async def route(r):
            u=urlparse(r.request.url)
            if u.hostname!='127.0.0.1' or u.port not in (8870,8871):return await r.abort()
            await r.continue_()
        await c.route('**/*',route)
        if kind!='mic':await c.add_init_script("navigator.mediaDevices.getUserMedia=async()=>{throw Error('No real capture hardware in this test')}")
        page=await c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        await page.goto('http://127.0.0.1:8870')
        await page.wait_for_function('window.h3?.player.current && document.querySelector("#character").options.length===4')
        await page.locator('#record').click()
        if kind=='mic':await page.locator('#join').click()
        else:
            await page.locator('#input').fill(LONG);await page.locator('#send').click()
        try:
            await page.wait_for_function('callDiagnostics.marks.some(m=>m.name==="first_frame")',timeout=90000)
            await page.screenshot(path=str(E/f'{kind}-first-frame.png'),full_page=True)
            if kind=='typed':
                await page.wait_for_function('callDiagnostics.marks.filter(m=>m.name==="first_frame").length>=2',timeout=60000)
                await page.screenshot(path=str(E/'typed-continuation.png'),full_page=True)
            await page.wait_for_function('h3.player.startedReply && h3.player.drained && !h3.player.queue.length && h3.player.state!=="speech"',timeout=60000)
        except Exception as e:errors.append(str(e))
        sid=await page.evaluate('h3.session')
        snapshot=await (await c.request.get('http://127.0.0.1:8870/api/sessions/'+sid)).json() if sid else None
        data=await page.evaluate('({diagnostics:callDiagnostics,max_static_s:h3.player.maxStatic,fallback_s:h3.player.fallbackSeconds,state:h3.player.state})')
        record=await page.evaluate('(kind)=>h3.player.stopRecording("first-segment-"+kind)',kind)
        data.update(session=snapshot,errors=errors,recording=record,mode=kind,
                    microphone='Chromium fake file-backed microphone; no real device' if kind=='mic' else 'not accessed',
                    audio_measurement='WebAudio analyser signal; physical speaker muted, not acoustic measurement')
        (E/f'{kind}.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
        if sid:await c.request.delete('http://127.0.0.1:8870/api/sessions/'+sid)
        video=page.video;await c.close();await video.save_as(str(E/f'{kind}-viewport.webm'));await b.close()
        print(kind,'errors',errors,'marks',[(m['name'],round(m['at_ms'],1),m.get('sequence')) for m in data['diagnostics']['marks'] if m['name'] in ['speech_end','input_submit','segment_received','first_frame','first_sound']],flush=True)

async def main():
    subprocess.run(['ffmpeg','-y','-v','error','-i',str(ROOT/'evidence/stage-profile/before/isolated-1.mp4'),'-vn','-ac','1','-ar','48000','-af','adelay=3000,apad=pad_dur=25','-c:a','pcm_s16le',str(E/'fake-mic.wav')],check=True)
    await run('typed');await run('mic')

if __name__=='__main__':asyncio.run(main())
