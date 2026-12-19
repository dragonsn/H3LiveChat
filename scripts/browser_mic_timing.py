"""Real browser capture/VAD/ASR path using a file-backed fake microphone."""
import asyncio,json,subprocess,os
from pathlib import Path
from urllib.parse import urlparse
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1];E=ROOT/'evidence/resilience/microphone';E.mkdir(parents=True,exist_ok=True)
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(ROOT/'tools/playwright')

async def main():
    source=ROOT/'evidence/stage-profile/before/isolated-0.mp4'
    subprocess.run(['ffmpeg','-v','error','-y','-i',str(source),'-vn','-af','adelay=4000:all=1,apad=pad_dur=45','-ac','1','-ar','48000','-c:a','pcm_s16le',str(E/'input.wav')],check=True)
    async with async_playwright() as p:
        b=await p.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--disable-background-networking','--disable-sync','--no-first-run',
            '--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream',f'--use-file-for-fake-audio-capture={E / "input.wav"}'])
        c=await b.new_context(viewport={'width':1200,'height':1000},record_video_dir=str(E/'browser'),permissions=['microphone','camera'])
        async def route(r):
            u=urlparse(r.request.url)
            if u.hostname!='127.0.0.1' or u.port not in (8870,8871):await r.abort()
            else:await r.continue_()
        await c.route('**/*',route);page=await c.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        try:
            await page.goto('http://127.0.0.1:8870');await page.wait_for_function('document.querySelector("#character").options.length===4')
            await page.locator('#character').select_option('einstein');await page.locator('#join').click()
            await page.wait_for_function('h3.active',timeout=20000)
            await page.evaluate('h3.player.startRecording()')
            await page.wait_for_function('callDiagnostics.marks.some(x=>x.name==="speech_end")',timeout=35000)
            await page.screenshot(path=str(E/'waiting.png'))
            await page.wait_for_function('callDiagnostics.marks.some(x=>x.name==="first_sound")',timeout=45000)
            await asyncio.sleep(5.7)
            state=await page.evaluate('({diagnostics:callDiagnostics,maxStatic:h3.player.maxStatic,active:h3.active,session:h3.session})')
            await page.evaluate('h3.player.stopRecording("mic-observe-live")')
            session=await (await c.request.get('http://127.0.0.1:8870/api/sessions/'+state['session'])).json()
            marks=state['diagnostics']['marks'];end=next(x['at_ms'] for x in marks if x['name']=='speech_end')
            frames=[x for x in marks if x['name']=='first_frame' and x['at_ms']>=end];sounds=[x for x in marks if x['name']=='first_sound' and x['at_ms']>=end]
            result={'source':'H3 audio fixture -> file-backed fake Chrome microphone -> AudioWorklet -> WebSocket -> VAD -> local ASR -> LLM -> H3 -> browser',
                'physical_microphone_tested':False,'physical_speaker_tested':False,'browser_speech_end_ms':end,
                'browser_first_frame_ms':frames[0]['at_ms'],'browser_first_sound_ms':sounds[0]['at_ms'],
                'speech_end_to_first_frame_s':(frames[0]['at_ms']-end)/1000,'speech_end_to_first_sound_s':(sounds[0]['at_ms']-end)/1000,
                'state':state,'session':session,'page_errors':errors}
            (E/'timing.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            print({k:v for k,v in result.items() if k not in ['state','session']},flush=True)
        except Exception as e:
            (E/'failure.json').write_text(json.dumps({'error':str(e),'state':await page.evaluate('({diagnostics:callDiagnostics,active:h3.active,session:h3.session})')},ensure_ascii=False,indent=2),encoding='utf-8');raise
        finally:
            video=page.video;await c.close();await video.save_as(str(E/'microphone-browser.webm'));await b.close()

if __name__=='__main__':asyncio.run(main())
