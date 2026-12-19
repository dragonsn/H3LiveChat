"""Opt-in real H3 smoke test. Uses a simulated microphone and the local live GPU."""
import asyncio
import base64
import json
from pathlib import Path
import sys
import subprocess
import httpx
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:8870'
ENGLISH = '--english' in sys.argv
OUT = ROOT / 'docs/role-switch'
if ENGLISH:
    OUT = OUT/'english'
    OUT.mkdir(exist_ok=True)


async def main():
    async with httpx.AsyncClient(base_url=BASE, timeout=15, trust_env=False) as api, async_playwright() as pw:
        health = (await api.get('/api/health')).json()
        assert not health['active_sessions'] and health['tela']['sleeping']
        assert health['microphone_enabled'] and not health['asr_error']
        catalog={c['id']:c for c in (await api.get('/api/characters')).json()}
        assert set(catalog) == {'einstein'}
        assert len(health['conversation']['language_targets'])==9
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
            print('English, Einstein default, no role menu, camera blocked, no device requests at load')
            await page.click('#join')
            await page.wait_for_function('h3.voiceStats.sent>3',timeout=30000)
            print('mic',await page.evaluate('gum'))
            previous='einstein'
            queries = (['Switch to a fictional pilot named Lyra. Speak British English.', 'Switch to a wizard named Rowan. Say hello briefly.',
                        'Who are you? One short sentence.', 'Switch to Einstein.'] if ENGLISH else
                       [None,'Explain gravity in ten seconds.', '换成原创画家林月岚，用普通话问好','Switch to Einstein.', '换成原创厨师吴霖舟，用普通话问好', '换成原创飞行员莱拉，用粤语打个招呼'])
            for i,query in enumerate(queries,1):
                if (await api.get('/api/health')).json()['active_sessions']!=1:
                    raise RuntimeError('Another session is active')
                if query:
                    await page.fill('#input',query)
                    await page.press('#input','Enter')
                else:
                    await page.wait_for_function("callDiagnostics.marks.filter(m=>m.name==='microphone_gate_ack').at(-1)?.blocked===false")
                    if not (OUT/'pilot.wav').exists():
                        subprocess.run(['pwsh','-NoProfile','-Command', '''
                            $ErrorActionPreference='Stop'
                            Add-Type -AssemblyName System.Speech
                            $v=New-Object System.Speech.Synthesis.SpeechSynthesizer
                            try {
                                $v.SelectVoice('Microsoft Huihui Desktop')
                                $v.SetOutputToWaveFile((Join-Path $PWD 'pilot.wav'))
                                $v.Speak('换成原创飞行员莱拉')
                            } finally { $v.Dispose() }
                        '''],cwd=OUT,check=True)
                    wav=(OUT/'pilot.wav').read_bytes()
                    await page.evaluate('data=>speakTest(data)',base64.b64encode(wav).decode())
                print('turn',i,query or 'audio: 换成原创飞行员莱拉')
                await page.wait_for_function("""i=>callDiagnostics.marks.filter(m=>m.name==='speech_end'&&m.sequence&&m.final_segment).length>=i ||
                  callDiagnostics.marks.some(m=>m.name==='backend_failure')""",arg=i,timeout=90000)
                print(await page.evaluate("""()=>[h3.language,document.querySelector('#transcript').textContent,
                  document.querySelector('#reply').textContent,document.querySelector('#error').textContent,
                  callDiagnostics.marks.filter(m=>m.name==='speech_end').map(m=>m.sequence)]"""))
                await page.screenshot(path=OUT/f'turn{i}.png')
                assert not await page.locator('#error').text_content()
                shot=(await api.get('/api/director?sid='+sid)).json()
                snap=(await api.get('/api/sessions/'+sid+'?lite=0')).json()
                current=shot['preset']
                clips=[e for e in snap['events'] if e['event']=='segment' and e['revision']==snap['revision']]
                print('role',previous,'->',current,'language',snap['language'],'clips',[(c['sequence'],c['handoff_input'],c.get('degraded_reason')) for c in clips])
                assert current==snap['character']==await page.evaluate('h3.player.character')
                assert clips and all(c['character']==current and not c.get('degraded_reason') for c in clips)
                assert (await api.get('/api/director')).json()['preset']=='einstein'
                if ENGLISH:
                    if i==1:assert current.startswith('guest-') and snap['language']=='en-GB'
                    if i==2:assert current.startswith('guest-') and 'Rowan' in snap['role_name']
                    if i==3:assert current==previous and clips[0]['handoff_input']=='latent'
                    if i==4:assert current=='einstein' and snap['language']=='en'
                    if previous!=current:assert clips[0]['handoff_input']=='bootstrap'
                    previous=current
                    continue
                if i==3:
                    assert current!=previous and current.startswith('guest-')
                else:
                    assert (current=='einstein' if i==4 else current.startswith('guest-'))
                    assert (current==previous)==(i==2)
                if i in (3,4,5,6):assert snap['language']=={3:'zh',4:'en',5:'zh',6:'yue'}[i]
                if i==2:
                    assert len(clips)>=2 and all(c['handoff_input']=='latent' for c in clips)
                if previous!=current:assert clips[0]['handoff_input']=='bootstrap'
                previous=current
            assert not errors and await page.evaluate("gum.every(c=>c.audio && !('video' in c))")
        finally:
            print('errors',errors,await page.locator('#error').text_content())
            data=await page.evaluate("""()=>({gum, stats:h3.voiceStats,marks:callDiagnostics.marks.filter(m=>
              ['first_frame','first_sound','speech_end','backend_failure','player_error','boundary','role_changed','clip_start'].includes(m.name))})""")
            (OUT/'browser.json').write_text(json.dumps(dict(data,sid=sid,errors=errors),indent=2),'utf8')
            if sid:
                await page.click('#hangup',timeout=5000)
                await page.wait_for_function('!h3.session',timeout=10000)
            await browser.close()


if __name__=='__main__':
    if '--live' not in sys.argv:
        raise SystemExit('Use --live for an idle local 8870 service')
    asyncio.run(main())

