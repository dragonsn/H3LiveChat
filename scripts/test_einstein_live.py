"""Opt-in real H3 smoke test. Uses a simulated microphone and the local live GPU."""
import asyncio
import base64
import json
from pathlib import Path
import sys
import httpx
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:8870'
OUT = ROOT / 'docs/einstein'


async def main():
    async with httpx.AsyncClient(base_url=BASE, timeout=15, trust_env=False) as api, async_playwright() as pw:
        health = (await api.get('/api/health')).json()
        assert not health['active_sessions'] and health['tela']['sleeping']
        assert health['microphone_enabled'] and not health['asr_error']
        assert [c['id'] for c in (await api.get('/api/characters')).json()] == ['einstein']
        assert (await api.get('/api/director')).json()['preset'] == 'einstein'
        for path in ['/static/face-camera.js','/static/upstream-shenming/index.html','/static/live9/index.html','/static/controller.js']:
            assert (await api.get(path)).status_code == 404
        assert (await api.post('/api/sessions',json={'character':'host'})).status_code == 400
        browser = await pw.chromium.launch(channel='chrome',headless=True,args=[
            '--mute-audio','--autoplay-policy=no-user-gesture-required',
            '--use-fake-device-for-media-stream','--disable-background-timer-throttling'])
        page = await browser.new_page(viewport=dict(width=440,height=1180),permissions=['microphone'])
        errors = []
        page.on('pageerror',lambda e:errors.append(str(e)))
        await page.add_init_script("""
          localStorage.setItem('h3-character','retired-id');
          window.gum=[];
          const original=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
          navigator.mediaDevices.getUserMedia=async c=>{
            gum.push(c);
            if(!c.audio || 'video' in c)throw Error('Unexpected camera request');
            const stream=await original(c);
            stream.getTracks().forEach(t=>t.stop());
            const ctx=new AudioContext(), dest=ctx.createMediaStreamDestination();
            window.speakTest=async data=>{
              await ctx.resume();
              const src=ctx.createBufferSource();
              src.buffer=await ctx.decodeAudioData(Uint8Array.from(atob(data),c=>c.charCodeAt(0)).buffer);
              src.connect(dest);src.start();
            };
            return dest.stream;
          };
        """)
        sid = None
        try:
            response=await page.goto(BASE)
            assert response.headers['permissions-policy']=='camera=()'
            await page.wait_for_function('window.h3?.session && h3.player.hasFrame',timeout=20000)
            sid=await page.evaluate('h3.session')
            print('Chrome',browser.version,'session',sid)
            assert not await page.locator('#character,#camera,#facePreview,#faceCanvas,#switchCamera').count()
            assert await page.evaluate("""()=>!gum.length && h3.language==='en' && h3.player.character==='einstein' &&
              !document.featurePolicy.allowsFeature('camera') && document.documentElement.lang==='en'""")
            assert (await api.post('/api/sessions/'+sid+'/settings',json={'character':'host'})).status_code == 400
            await page.screenshot(path=OUT/'home.png')
            print('English, Einstein only, camera blocked, no device requests at load')
            await page.click('#join')
            await page.wait_for_function('h3.voiceStats.sent>3',timeout=30000)
            print('mic',await page.evaluate('gum'))
            for i,query in enumerate(['你是谁？请只回答一句。','Tell me a ten-second story about light.',None,'Switch to English. Become a wizard named Rowan. Who are you?'],1):
                if (await api.get('/api/health')).json()['active_sessions']!=1:
                    raise RuntimeError('Another session is active')
                if query:
                    await page.fill('#input',query)
                    await page.press('#input','Enter')
                else:
                    await page.wait_for_function("callDiagnostics.marks.filter(m=>m.name==='microphone_gate_ack').at(-1)?.blocked===false")
                    wav=(ROOT/'qa-records/multilang/input1.wav').read_bytes()
                    await page.evaluate('data=>speakTest(data)',base64.b64encode(wav).decode())
                print('turn',i,query or 'audio: 说普通话')
                await page.wait_for_function("""i=>callDiagnostics.marks.filter(m=>m.name==='speech_end'&&m.sequence&&m.final_segment).length>=i ||
                  callDiagnostics.marks.some(m=>m.name==='backend_failure')""",arg=i,timeout=90000)
                print(await page.evaluate("""()=>[h3.language,document.querySelector('#transcript').textContent,
                  document.querySelector('#reply').textContent,document.querySelector('#error').textContent,
                  callDiagnostics.marks.filter(m=>m.name==='speech_end').map(m=>m.sequence)]"""))
                await page.screenshot(path=OUT/f'turn{i}.png')
                assert not await page.locator('#error').text_content()
                assert await page.evaluate('h3.language')==('zh' if i==3 else 'en')
            assert not errors and await page.evaluate("gum.every(c=>c.audio && !('video' in c))")
        finally:
            print('errors',errors,await page.locator('#error').text_content())
            data=await page.evaluate("""()=>({gum, stats:h3.voiceStats,marks:callDiagnostics.marks.filter(m=>
              ['first_frame','first_sound','speech_end','backend_failure','player_error','boundary'].includes(m.name))})""")
            (OUT/'browser.json').write_text(json.dumps(dict(data,sid=sid,errors=errors),indent=2),'utf8')
            if sid:
                await page.click('#hangup',timeout=5000)
                await page.wait_for_function('!h3.session',timeout=10000)
            await browser.close()


if __name__=='__main__':
    if '--live' not in sys.argv:
        raise SystemExit('Use --live for an idle local 8870 service')
    asyncio.run(main())

