"""Isolated Chrome fixture. No production service requests, GPU or microphone."""
import asyncio
from pathlib import Path
import os
import socket
import uvicorn
from playwright.async_api import async_playwright

from test_loudness_route import server, LIVE, VOICE


async def main():
    app = server(Path(os.environ.get('H3_TEST_RELEASE', LIVE)))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        base = f'http://127.0.0.1:{sock.getsockname()[1]}'
        web = uvicorn.Server(uvicorn.Config(app,log_level='warning',access_log=False))
        task = asyncio.create_task(web.serve(sockets=[sock]))
        while not web.started:
            await asyncio.sleep(.05)
        try:
            async with async_playwright() as pw:
                browser=await pw.chromium.launch(channel='chrome',headless=True,
                    args=['--autoplay-policy=no-user-gesture-required'])
                page=await browser.new_page(viewport=dict(width=375,height=812))
                errors=[]
                page.on('pageerror',lambda e:errors.append(str(e)))
                page.set_default_timeout(8000)
                await page.add_init_script('''window.EventSource=class extends EventSource {
                    constructor(...args){ super(...args); window.fixtureEvents=this; }
                }''')
                revision=0
                async def messages(route):
                    nonlocal revision
                    text=route.request.post_data_json['text']
                    revision+=1
                    code={'Switch to English':'en','用四川话说':'sc','说普通话':'zh','stop':'en',
                          '日本語で話して':'ja','请讲粤语':'yue','说东北话':'dongbei','한국어로 말해 주세요':'ko',
                          'Speak English with a British accent':'en-GB',
                          'Speak English with an American accent':'en-US'}[text]
                    if text=='日本語で話して':
                        # The SSE decision wins even when /messages returns later with
                        # the old speech code and the same turn revision.
                        await page.evaluate('''revision=>fixtureEvents.dispatchEvent(new MessageEvent('message',{
                          data:JSON.stringify({event:'language',revision,code:'ja',ui_language:'ja'})
                        }))''',revision)
                        await route.fulfill(json=dict(language='en',ui_language='en',
                            revision=revision,language_revision=revision-1))
                        return
                    await route.fulfill(json=dict(language=code,revision=revision,
                        control='playback' if text=='stop' else None))
                await page.route(base+VOICE+'/messages',messages)
                # A fresh call now includes an attachment and a transcript snapshot.
                await page.route(base+'/api/sessions',lambda r:r.fulfill(json=dict(
                    id=VOICE.split('/')[-1],revision=0,preset='einstein',attachment='fixture',
                    cursor=0,turns=[],prompt='',language='en',ui_language='en',language_revision=0)))
                await page.route(base+'/api/characters',lambda r:r.fulfill(json=[
                    dict(id='einstein',name='爱因斯坦',prompt_name='Einstein')]))
                await page.goto(base)
                await page.wait_for_function('window.h3?.session && h3.connection.status==="online"')
                assert await page.evaluate("h3.language==='en' && h3.player.character==='einstein'")
                assert not await page.locator('#character,#camera,#switchCamera,#facePreview').count()
                await page.locator('#prompt').fill('挂断')
                for code in ('sc','ja','zh','ko','yue','en-GB','en-US','dongbei','ja','en'):
                    async with page.expect_response(base+VOICE+'/messages') as ack:
                        await page.locator('#language').select_option(code)
                    await (await ack.value).finished()
                    await page.wait_for_function('code=>h3.language===code',arg=code)
                    ui=await page.evaluate("""()=>({
                      lang:document.documentElement.lang,title:document.title,
                      submit:document.querySelector('#send').textContent,
                      prompt:document.querySelector('#prompt').value,
                      transcript:document.querySelector('#transcript').textContent,
                      locale:document.querySelector('#language').getAttribute('aria-label'),
                      placeholder:document.querySelector('#input').placeholder,
                      width:document.body.scrollWidth,
                      untranslated:document.body.innerText.split('\\n').filter(t=>/[一-鿿]/.test(t))
                    })""")
                    print(code,ui,flush=True)
                    assert ui['width']<=375 and ui['prompt']=='挂断'
                    if code=='ja':
                        assert ui['lang']=='ja' and ui['submit']=='送信' and ui['locale']=='会話の言語'
                        assert ui['title']=='H3 キャラクター通話' and ui['transcript']=='日本語で話して'
                        assert ui['placeholder'].startswith('挨拶')
                        assert await page.locator('#stop').text_content()=='再生停止'
                        assert await page.locator('#hangup').text_content()=='通話終了'
                        await page.evaluate("callUI.setLanguage('ja','en')")
                        assert await page.locator('#send').text_content()=='Send'
                        assert await page.evaluate("h3.language")=='ja'
                        await page.evaluate("callUI.setLanguage('ja','ja')")
                    elif code=='ko':
                        assert ui['lang']=='ko' and ui['submit']=='보내기' and ui['locale']=='대화 언어'
                    elif code.startswith('en-'):
                        assert ui['lang']=='en' and ui['submit']=='Send' and 'accent' in ui['transcript']
                    elif code=='en':
                        assert ui['lang']=='en' and ui['submit']=='Send' and ui['locale']=='Spoken language'
                        assert ui['title']=='H3 Live Chat' and ui['transcript']=='Switch to English'
                        assert ui['placeholder'].startswith('Say hello')
                        await page.evaluate("h3.submit('stop')")
                        assert await page.locator('#stop').is_disabled()
                        assert await page.locator('#phase').text_content()=='Listening'
                    else:
                        assert ui['lang']=='zh-CN' and ui['submit']=='发送' and ui['locale']=='对白语言'
                        assert ui['transcript']=={'zh':'说普通话','sc':'用四川话说','yue':'请讲粤语','dongbei':'说东北话'}[code]
                assert not errors,errors
                await browser.close()
        finally:
            web.should_exit=True
            await task


if __name__=='__main__':
    asyncio.run(main())
