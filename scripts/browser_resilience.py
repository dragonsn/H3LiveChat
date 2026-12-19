"""Independent Chrome, local-only, fake silent mic; real owned-process faults."""
import asyncio,json,time,wave,subprocess,os
from pathlib import Path
from urllib.parse import urlparse
from playwright.async_api import async_playwright

ROOT=Path(__file__).resolve().parents[1];E=ROOT/'evidence/resilience';E.mkdir(exist_ok=True)
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(ROOT/'tools/playwright')
async def control(script,*args):
    with (E/'process-control.log').open('ab') as log:
        p=await asyncio.create_subprocess_exec('powershell','-NoProfile','-File',str(ROOT/'scripts'/script),*args,
            cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
        await asyncio.wait_for(p.wait(),90)
        if p.returncode:raise RuntimeError(f'{script} failed: {p.returncode}')

async def main():
    with wave.open(str(E/'silent-test-mic.wav'),'wb') as w:
        w.setparams((1,2,48000,0,'NONE','not compressed'));w.writeframes(bytes(48000*2*60))
    timeline=[];results=[]
    def log(event,**data):
        timeline.append({'event':event,'epoch':time.time(),**data})
        (E/'fault-timeline.json').write_text(json.dumps({'timeline':timeline,'results':results},ensure_ascii=False,indent=2),encoding='utf-8')
        print(event,data,flush=True)
    async with async_playwright() as p:
        browser=await p.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--disable-background-networking','--disable-sync','--no-first-run',
            '--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream',f'--use-file-for-fake-audio-capture={E / "silent-test-mic.wav"}'])
        context=await browser.new_context(viewport={'width':1200,'height':1000},record_video_dir=str(E/'browser'),permissions=['microphone','camera'])
        async def local(route):
            u=urlparse(route.request.url)
            if u.hostname!='127.0.0.1' or u.port not in (8870,8871):await route.abort()
            else:await route.continue_()
        await context.route('**/*',local)
        page=await context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        try:
            await page.goto('http://127.0.0.1:8870');await page.wait_for_function('document.querySelector("#character").options.length===4')
            await page.locator('#character').select_option('einstein')
            await page.locator('#join').click()
            await page.wait_for_function('h3.active && callDiagnostics.marks.some(x=>x.name==="ws_open")',timeout=30000)
            sid=await page.evaluate('h3.session');log('call_joined',session=sid)
            async def state():
                return await page.evaluate('({session:h3.session,active:h3.active,connection:h3.connection,joinDisabled:document.querySelector("#join").disabled,transcript:document.querySelector("#transcript").textContent,reply:document.querySelector("#reply").textContent,notice:document.querySelector("#error").textContent,maxStatic:h3.player.maxStatic,marks:callDiagnostics.marks})')
            async def send(text):
                before=await page.evaluate('callDiagnostics.marks.filter(x=>x.name==="first_frame").length')
                await page.locator('#input').fill(text);await page.locator('#send').click()
                return before
            async def played_after(before):
                await page.wait_for_function('(n)=>callDiagnostics.marks.filter(x=>x.name==="first_frame").length>n',arg=before,timeout=45000)
            async def ready_tela():
                for _ in range(240):
                    try:
                        d=await (await context.request.get('http://127.0.0.1:8870/api/health',timeout=5000)).json()
                        if d.get('tela',{}).get('ready'):return
                    except Exception:pass
                    await asyncio.sleep(.5)
                raise RuntimeError('Tela did not recover')
            async def wait_rendering():
                for _ in range(120):
                    d=await (await context.request.get('http://127.0.0.1:8870/api/health')).json()
                    if d.get('tela',{}).get('jobs_in_progress'):return
                    await asyncio.sleep(.1)
                raise RuntimeError('No in-progress render observed')

            before=await send('今天有点累，陪我说说话。');await played_after(before);await asyncio.sleep(5.5)
            # Fault 1: really terminate only the registered Tela process while rendering.
            await send('窗外开始下雨了，你想和我聊些什么？');await wait_rendering()
            log('tela_kill_begin');await control('stop.ps1','-Names','tela');log('tela_killed')
            await asyncio.sleep(3);down=await state();await page.screenshot(path=str(E/'tela-down.png'))
            assert down['active'] and down['session']==sid and down['joinDisabled']
            log('tela_restore_begin');await control('start.ps1');await ready_tela();log('tela_ready')
            before=await send('服务恢复了，我们接着聊今天的晚饭吧。');await played_after(before)
            up=await state();results.append({'fault':'tela_process_killed','down':down,'after':up,'manual_recovery_operations':0,'next_normal_utterance_played':True});log('tela_recovered_without_rejoin')
            await asyncio.sleep(5.5)
            # Fault 2: isolate this browser for ten seconds, not the host/network card.
            old=await state();log('network_offline');await context.set_offline(True);await asyncio.sleep(10)
            down=await state();assert down['active'] and down['session']==sid
            log('network_online');await context.set_offline(False)
            await page.wait_for_function('h3.active && !h3.connection.httpOffline && !h3.connection.voiceOffline',timeout=30000)
            up=await state();assert up['transcript']==old['transcript'] and up['reply']==old['reply']
            before=await send('刚才连接中断了，现在继续说说周末的安排。');await played_after(before)
            results.append({'fault':'browser_network_offline_10s','before':old,'down':down,'after':await state(),'manual_recovery_operations':0,'next_normal_utterance_played':True});log('network_recovered_without_refresh')
            await asyncio.sleep(5.5)
            # Fault 3: really stop/restart 8870; DOM and persisted session survive.
            old=await state();log('web_kill_begin');await control('stop.ps1','-Names','web');log('web_killed');await asyncio.sleep(5)
            down=await state();assert down['active'] and down['session']==sid
            await page.screenshot(path=str(E/'web-down.png'))
            log('web_restart_begin');await control('start.ps1')
            await page.wait_for_function('h3.active && !h3.connection.httpOffline && !h3.connection.voiceOffline && callDiagnostics.marks.some(x=>x.name==="session_resumed")',timeout=45000)
            up=await state();assert up['transcript']==old['transcript'] and up['reply']==old['reply'] and up['session']==sid
            before=await send('我们继续刚才的话题，你还在吗？');await played_after(before)
            results.append({'fault':'web_process_killed','before':old,'down':down,'after':await state(),'manual_recovery_operations':0,'history_preserved':True,'next_normal_utterance_played':True});log('web_recovered_same_session')
            await asyncio.sleep(5.5);await page.screenshot(path=str(E/'recovered.png'))
            (E/'browser-final.json').write_text(json.dumps({'state':await state(),'errors':errors,'capture':'fake silent microphone; no physical audio/video devices','audio_output':'Chromium muted; first_sound measures WebAudio graph, not physical speaker'},ensure_ascii=False,indent=2),encoding='utf-8')
        except Exception as e:
            log('test_failed',error=str(e),page_errors=errors)
            try:await page.screenshot(path=str(E/'failure.png'));(E/'failure-state.json').write_text(json.dumps(await state(),ensure_ascii=False,indent=2),encoding='utf-8')
            except Exception:pass
            raise
        finally:
            # Restore only owned services, including when a test assertion fails.
            await control('start.ps1')
            video=page.video;await context.close();await video.save_as(str(E/'three-faults.webm'));await browser.close()
            log('recording_saved',file=str(E/'three-faults.webm'))

if __name__=='__main__':asyncio.run(main())
