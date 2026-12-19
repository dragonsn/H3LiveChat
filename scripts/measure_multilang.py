"""Opt-in isolated H3 call or director test. See docs/multilang.md."""
import argparse
import asyncio
import json
import sys
import time
from types import SimpleNamespace
from pathlib import Path

import measure_playback_buffer as qa

qa.QA = qa.ROOT / 'qa-records/director-lang'
TURNS = ['说普通话，告诉我你是谁，只说一句。', '说英文，用十秒钟讲讲你的翅膀。', '用四川话说，邀我和你一起聊天，只说一句。']


CODES = ['zh','en','sc']
BUTTONS = {'zh':'发送','en':'Send','ja':'送信','ko':'보내기'}
JAPANESE = [
    ('こんにちは','ja'), ('说英文','en'), ('你开始说四川话','sc'),
    ('日本語で話して','ja'), ('换回普通话','zh'), ('说日语','ja'),
]
EXTENDED = [
    ('日本語で10秒間、星の短いお話をして。','ja'),
    ('老友，转返广东话同我打个招呼啦，只讲一句。','yue'),
    ('한국어로 말해 주세요','ko'),
    ('Switch to English and tell me a ten-second story about the stars.','en'),
]


async def director_checks(out):
    from app import conversation, director, language, profiling, providers, server
    assert director.SELFTEST and director.STATE == out/'state/selftest.json'
    initial = director.load()
    cases = [
        ('こんにちは', 'ja', 'keep'),
        ('How are you?', 'en', 'keep'),
        ('说日语', 'ja', 'keep'),
        ('请只把界面换成英文，继续说日语。', 'ja', 'keep', 'en'),
        ('只把界面换回日文。', 'ja', 'keep'),
        ('手を振って', 'ja', 'once'),
        ('踊り始めて', 'ja', 'ongoing'),
        ('動きを止めて', 'ja', 'stop'),
        ('黙って', 'ja', 'silence'),
        ('また話して', 'ja', 'stop'),
        ('说普通话', 'zh', 'keep'),
        ('日本語で話して', 'ja', 'keep'),
        ('「说英文」ってどういう意味？', 'ja', 'keep'),
        ('日本語で10秒間、星の短いお話をして。', 'ja', 'keep'),
        ('改用广东话同我倾偈啦', 'yue', 'keep'),
        ('不如来点东北味儿，咱唠两句', 'dongbei', 'keep'),
        ('한국어로 말해 주세요', 'ko', 'keep'),
        ('How about a British accent from now on?', 'en-GB', 'keep'),
        ('Tell me about your wings, with an American accent.', 'en-US', 'keep'),
        ('说普通话', 'zh', 'keep'),
        ('switch to English', 'en', 'keep'),
        ('告诉我你会什么魔法？', 'en', 'keep'),
        ('你开始说四川话', 'sc', 'keep'),
        ('先别说日语，咱继续聊。', 'sc', 'keep'),
        ('Let’s do the rest of this in English, please.', 'en', 'keep'),
        ('Wave once', 'en', 'once'),
        ('Start dancing', 'en', 'ongoing'),
        ('Stop moving', 'en', 'stop'),
        ('Stay silent', 'en', 'silence'),
        ('用四川话说', 'sc', 'keep'),
        ('接到说', 'sc', 'stop'),
        ('What do you like to do at night?', 'sc', 'keep'),
        ('换回普通话', 'zh', 'keep'),
        ('Switch to English and tell me a 10-second story.', 'en', 'keep'),
        ('Change character to a friendly adult wizard named Rowan.', 'en', 'identity'),
        ('日本語で話して、優しい大人の女性の庭師アキに変身して。', 'ja', 'identity'),
    ]
    s = SimpleNamespace(revision=1,cid=initial['preset'],prompt='',closed=False,
                        history_version=initial['version'],history=[],preference=None,language='zh')
    rows = []
    try:
        for message, code, mode, *ui in cases:
            expected_ui = ui[0] if ui else language.LOCALES[code]
            result = await conversation.prepare(s,message,server.LLM,profiling.Trace())
            decision = result['language']
            if decision['switch_language']:
                s.language = decision['target']
            s.ui_language = decision['ui_language']
            s.preference = s.language if decision['pinned'] else None
            parts = result['parts']
            shot = parts[0]['shot']
            actual = 'identity' if shot['edits'].get('identity') else shot['action_mode']
            match = actual == mode and s.language == code and s.ui_language == expected_ui
            rows.append(dict(input=message,decision=decision,code=s.language,expected_ui=expected_ui,mode=actual,expected_mode=mode,
                             match=match,reply=result['text'],windows=len(parts),calls=result['timing']['model_calls']))
            print(rows[-1],flush=True)
            (out/'director.json').write_text(json.dumps(rows, ensure_ascii=False,indent=2),'utf8')
            if shot['changed']:
                s.history.clear()
            s.history += [dict(role='user',content=message),dict(role='assistant',content=result['text'])]
            record = director.commit(s.history_version,s.cid,parts[-1]['shot']['fields'],None)
            s.history_version = record['version']
    finally:
        await providers.close()
    if not all(row['match'] for row in rows):
        raise SystemExit('Review director.json')


async def browser_call(out, count):
    """Play local test utterances through the browser's real PCM and WebSocket path."""
    import base64
    import uvicorn
    from playwright.async_api import async_playwright
    from app import director, lifecycle, server
    assert director.SELFTEST and director.STATE == out/'state/selftest.json'
    lifecycle.LOCAL=False
    web=uvicorn.Server(uvicorn.Config(server.app,host='127.0.0.1',port=18873,log_level='warning',access_log=False))
    task=asyncio.create_task(web.serve())
    while not web.started:
        if task.done():return await task
        await asyncio.sleep(.1)
    try:
        async with async_playwright() as pw:
            browser=await pw.chromium.launch(channel='chrome',headless=True,args=[
                '--mute-audio','--autoplay-policy=no-user-gesture-required',
                '--use-fake-device-for-media-stream','--disable-background-timer-throttling'])
            size=dict(width=464,height=1192)
            context=await browser.new_context(viewport=size,record_video_dir=str(out/'evidence'),record_video_size=size)
            page=await context.new_page()
            errors=[]
            page.on('pageerror',lambda e:errors.append(str(e)))
            await page.add_init_script("""
              navigator.mediaDevices.getUserMedia=async constraints=>{
                if(!constraints.audio)throw new DOMException('Test camera disabled','NotAllowedError');
                const ctx=new AudioContext(),dest=ctx.createMediaStreamDestination();
                window.speakTest=async data=>{
                  await ctx.resume();
                  const src=ctx.createBufferSource();
                  src.buffer=await ctx.decodeAudioData(Uint8Array.from(atob(data),c=>c.charCodeAt(0)).buffer);
                  src.connect(dest);src.start();
                };
                return dest.stream;
              };
            """)
            rows=[]
            try:
                await page.goto('http://127.0.0.1:18873/')
                await page.wait_for_function('window.h3?.player.lastEndpoint',timeout=30000)
                if opt.voice:
                    await page.locator('#join').click()
                    await page.wait_for_function("h3.voiceStats.sent>3",timeout=15000)
                sid=await page.evaluate('h3.session')
                print('session',sid,flush=True)
                # Flash is outside the delivered interval. Match its disappearance to
                # the start of the independent player audio capture in the screen video.
                await page.evaluate("""()=>{
                  const el=document.createElement('div');el.id='syncFlash';
                  el.style='position:fixed;inset:0;background:magenta;z-index:99999';
                  document.body.append(el)
                }""")
                await asyncio.sleep(.5)
                await page.evaluate("""async()=>{
                  await h3.player.startRecording();
                  document.getElementById('syncFlash').remove();
                  window.started=h3.player.recording.started;
                }""")
                for n,(msg,code) in enumerate(zip(TURNS,CODES,strict=True),1):
                    await asyncio.sleep(1.3)
                    if opt.voice:
                        await page.wait_for_function("callDiagnostics.marks.filter(m=>m.name==='microphone_gate_ack').at(-1)?.blocked===false")
                        wav=(INPUTS/f'input{voice_ids[n-1]}.wav').read_bytes()
                        await page.evaluate('data=>speakTest(data)',base64.b64encode(wav).decode())
                    else:
                        await page.locator('#input').fill(msg)
                        await asyncio.sleep(.6)
                        await page.locator('#input').press('Enter')
                    print('input',msg,flush=True)
                    await page.wait_for_function("""n=>callDiagnostics.marks.filter(m=>m.name==='first_frame'&&m.sequence).length>=n ||
                        callDiagnostics.marks.some(m=>m.name==='backend_failure')""",arg=1+sum(r['clips'] for r in rows),timeout=60000)
                    await asyncio.sleep(.9)
                    ui=await page.evaluate("""()=>({
                        at:(performance.now()-started)/1000,
                        locale:document.documentElement.lang, language:h3.language,
                        button:document.querySelector('#send').textContent, phase:document.querySelector('#phase').textContent,
                        stop:document.querySelector('#stop').textContent,hangup:document.querySelector('#hangup').textContent,
                        transcript:document.querySelector('#transcript').textContent,
                        error:document.querySelector('#error').textContent,
                        canvas:document.querySelector('#scene').getBoundingClientRect().toJSON(),
                        overflow:document.documentElement.scrollWidth-innerWidth
                    })""")
                    print(ui,flush=True)
                    await page.screenshot(path=str(out/f'{n}-{code}.png'))
                    assert not ui['error'], ui
                    locale = 'zh' if code in ('sc','yue','dongbei') else code.split('-')[0]
                    assert ui['language']==code and ui['button']==BUTTONS[locale] and not ui['overflow']
                    assert ui['locale']==('zh-CN' if locale=='zh' else locale)
                    await page.wait_for_function("""n=>callDiagnostics.marks.filter(m=>m.name==='speech_end'&&m.sequence&&m.final_segment).length>=n
                        || callDiagnostics.marks.some(m=>m.name==='backend_failure')""",arg=n,timeout=90000)
                    s=server.sessions[sid]
                    segments=[e for e in s.events if e['event']=='segment' and e['revision']==s.revision]
                    assert segments
                    decision=next(e for e in s.events if e['event']=='language' and e['revision']==s.revision)
                    assert decision['target']==code and decision['ui_language']==locale
                    row=dict(ui=ui,decision=decision,clips=len(segments),sequences=[e['sequence'] for e in segments])
                    rows.append(row)
                    print(row['sequences'],await page.locator('#reply').text_content(),flush=True)
                await asyncio.sleep(1)
                await page.evaluate("h3.player.stopRecording('player').then(()=>true)")
                data=await page.evaluate("""()=>({sid:h3.session,build:h3.build,started,
                   marks:callDiagnostics.marks,errors:callDiagnostics.errors})""")
                data.update(turns=rows,chrome=browser.version,voice=opt.voice,jsErrors=errors)
                (out/'browser.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
                if opt.voice:
                    wav=(INPUTS/'input9.wav').read_bytes()
                    await page.evaluate('data=>speakTest(data)',base64.b64encode(wav).decode())
                else:
                    await page.locator('#input').fill('通話を終了して' if opt.japanese else 'hang up')
                    await page.locator('#input').press('Enter')
                await page.wait_for_function('!h3.session',timeout=12000)
                for _ in range(150):
                    if sid not in server.sessions:break
                    await asyncio.sleep(.05)
                assert sid not in server.sessions, 'Hangup cleanup did not finish'
                print('hangup confirmed',flush=True)
            finally:
                print('page errors',errors,flush=True)
                await context.close()
                await page.video.save_as(str(out/'screen.webm'))
                await browser.close()
    finally:
        for sess in list(server.sessions.values()):await server.close_session(sess.id,'qa_cleanup')
        web.should_exit=True
        await task


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', required=True)
    parser.add_argument('--candidate', action='store_true')
    parser.add_argument('--director', action='store_true')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--voice', action='store_true')
    mode.add_argument('--japanese', action='store_true')
    mode.add_argument('--extended', action='store_true')
    mode.add_argument('--japanese-voice', action='store_true')
    opt = parser.parse_args()
    label = ('director-' if opt.director else 'browser-') + time.strftime('%Y%m%d-%H%M%S')
    print(label, flush=True)
    source = qa.QA/'candidate' if opt.candidate else qa.LIVE
    if opt.japanese or opt.extended:
        TURNS,CODES = zip(*(JAPANESE if opt.japanese else EXTENDED))
    if opt.voice or opt.japanese_voice:
        import subprocess
        opt.voice = True
        INPUTS = qa.QA / ('inputs-' + label)
        subprocess.run(['pwsh','-NoProfile','-File',str(qa.ROOT/'scripts/multilang_inputs.ps1'),
                        '-Folder',str(INPUTS)],check=True)
        TURNS = ['说普通话','Switch to English','用四川话说']
        voice_ids = [1,2,3]
        if opt.japanese_voice:
            # Replay the first H3 greeting from our isolated Japanese test as microphone input.
            clip = qa.ROOT/'docs/multilang/director-v2/japanese.webm'
            start = json.loads(clip.with_suffix('.json').read_bytes())['turns'][0]['audio_s']
            subprocess.run(['ffmpeg','-v','error','-n','-i',str(clip),'-ss',str(start),'-t','1.35',
                            '-vn','-ar','48000','-ac','1',str(INPUTS/'input0.wav')],check=True)
            voice_ids = [0,2,3,13]
            TURNS = ['こんにちは','Switch to English','用四川话说','说日语']
            CODES = ['ja','en','sc','ja']
    if opt.director:
        asyncio.run(director_checks(qa.prepare(label,source)))
    else:
        qa.exercise = browser_call
        qa.TURNS = [(1.1, msg) for msg in TURNS]
        sys.argv[:] = [sys.argv[0],label,str(len(TURNS)),str(source)]
        asyncio.run(qa.main())
