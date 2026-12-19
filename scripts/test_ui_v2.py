"""Chrome integration on loopback only. Real player, v1 settings API and temporary engine config."""
import argparse
import asyncio
from contextlib import ExitStack
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from fastapi.testclient import TestClient
from playwright.async_api import async_playwright
import uvicorn
from build_ui_v2 import build, LIVE, ROOT  # LIVE is also imported by test_reserve_toggle.
from test_loudness_route import server as fixture, SID, VOICE

PORTRAIT = ROOT / 'docs/world-state/render/exit-realistic.mp4'
LANDSCAPE = ROOT / 'docs/cw-20261217/terrace-1356-wide/B124_0_5_dense_six.mp4'


async def run(src, out):
    os.environ.update(H3_HANDOFF='latent', H3_TELA_URL='http://127.0.0.1:1', H3_CPU_PARTITION='0')
    sys.path.insert(0, str(src))
    from app import engine, server
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack, socket.socket() as sock:
        # A clean checkout contains no recordings. Keep real decoding and
        # orientation changes in the browser test using temporary CPU clips.
        for name, size in [('PORTRAIT', '384x640'), ('LANDSCAPE', '640x384')]:
            if globals()[name].is_file():
                continue
            path = Path(tmp) / (name + '.mp4')
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                            f'color=c=0x234056:size={size}:rate=24', '-f', 'lavfi', '-i',
                            'anullsrc=r=48000:cl=stereo', '-t', '5.167', '-c:v', 'libx264',
                            '-preset', 'ultrafast', '-c:a', 'aac', '-movflags', '+faststart',
                            str(path)], check=True, timeout=30)
            stack.enter_context(patch.object(sys.modules[__name__], name, path))
        for obj, name, value in [
            (engine, 'CONF', Path(tmp)/'engine.json'), (engine,'health',lambda:{'ready':True}),
            (engine,'pid_on_port',lambda:42), (engine.loras,'suggestions',lambda:[]),
            (server.lifecycle,'LOCAL',True), (server.lifecycle,'KEEP_S',120),
            (server.lifecycle,'stop_owned',lambda:None), (engine,'start',engine.activate),
        ]:
            stack.enter_context(patch.object(obj,name,value))
        (Path(tmp) / 'models/loras').mkdir(parents=True)
        turbo = (Path(tmp) / 'models/loras/turbo.safetensors').resolve()
        turbo.touch()
        stack.enter_context(patch.dict(engine.DEFAULTS, comfyui_path=tmp,
                                       loras=[dict(path=turbo.as_posix(), strength=1, mode='fold')]))
        engine.activate(engine.load())
        assert engine.size() == '384x640' and engine.active_steps == 4
        # No ASGI startup hooks or production requests.
        client = TestClient(server.app)
        assert client.get('/').content == (src/'static/index.html').read_bytes()
        v2 = client.get('/v2/')
        assert v2.status_code == 200 and v2.content == build(src).encode()
        assert v2.headers['permissions-policy']=='camera=()'
        assert client.get('/static/v2.html').status_code==404
        print('PASS v1 bytes, v2 route, camera policy and static allowlist', flush=True)
        app = fixture(src)
        app.add_api_route('/v2/',server.index_v2,methods=['GET'])
        sock.bind(('127.0.0.1',0))
        base = 'http://127.0.0.1:'+str(sock.getsockname()[1])
        web = uvicorn.Server(uvicorn.Config(app, log_level='warning', access_log=False))
        task = asyncio.create_task(web.serve(sockets=[sock]))
        while not web.started:
            await asyncio.sleep(.05)
        try:
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(channel='chrome',headless=True,args=[
                    '--disable-gpu','--use-fake-device-for-media-stream','--use-fake-ui-for-media-stream',
                    '--autoplay-policy=no-user-gesture-required'])
                await exercise(browser, base, client, engine, out)
                await browser.close()
        finally:
            web.should_exit=True
            await task


async def exercise(browser, base, client, engine, out):
    from app import server
    errors, writes, messages = [], [], []
    loading = dict(elapsed_s=0, estimate_s=34)
    busy = SimpleNamespace(closed=False, active_render=True, texts=[], reply_task=None)
    revision = 0
    language = 'zh'
    clip = PORTRAIT
    turns = [dict(user='今晚想去哪里？',reply='去海边吧，听说今晚能看到星星。'),
             dict(user='怎么去？',reply='坐末班渡轮，赶得上日落。')]
    async def handle(route):
        nonlocal revision, language
        req = route.request
        path = urlsplit(req.url).path
        assert req.url.startswith(base+'/')
        if path=='/loop.mp4':
            return await route.fulfill(path=clip,content_type='video/mp4')
        if path in ('/portrait.mp4','/landscape.mp4'):
            return await route.fulfill(path=PORTRAIT if path=='/portrait.mp4' else LANDSCAPE,
                                       content_type='video/mp4')
        if path=='/api/engine/loras':
            return await route.fulfill(json=dict(count=0,scanned=[],missing=[],source='test',items=[],total=0))
        if path.startswith('/api/engine'):
            if req.method=='POST':
                writes.append((path,req.post_data_json))
                resp=client.post(path,json=req.post_data_json)
            else:
                resp=client.get(path)
            if path=='/api/engine/restart' and resp.status_code==409:
                return await route.fulfill(status=409,json=resp.json())
            assert resp.is_success,resp.text
            return await route.fulfill(json=resp.json())
        if path=='/api/characters':
            return await route.fulfill(json=[dict(id='einstein',name='岚',prompt_name='Lan')])
        if path==VOICE+'/messages':
            message=req.post_data_json['text']
            messages.append(message)
            revision+=1
            language={'Switch to English':'en','说普通话':'zh'}.get(message,language)
            return await route.fulfill(json=dict(language=language,revision=revision))
        if path==VOICE+'/redraw':
            assert 'attachment=fixture' in req.url
            return await route.fulfill(json=dict(queued=True))
        if path==VOICE+'/prompt':
            return await route.fulfill(json=dict(sequence=1,prompt='Daylight',state=dict(scene='Studio')))
        if path==VOICE+'/settings':
            return await route.fulfill(json=dict(revision=revision,prompt=req.post_data_json['prompt']))
        if path in ('/api/sessions',VOICE,VOICE+'/resume',VOICE+'/cancel'):
            if path.endswith('/cancel'):
                revision+=1
            return await route.fulfill(json=dict(id=SID,revision=revision,preset='einstein',
                prompt='',attachment='fixture',cursor=0,turns=turns,language=language,language_revision=revision,
                engine_loading=loading, restart_blocked=server.restart_blocked(),drained=not server.restart_blocked()))
        return await route.continue_()

    async def open_page(w,h,mobile):
        page=await browser.new_page(viewport=dict(width=w,height=h),is_mobile=mobile,has_touch=mobile)
        page.set_default_timeout(6000)
        page.on('pageerror',lambda e:errors.append(str(e)))
        await page.add_init_script("""window.EventSource=class extends EventSource {
          constructor(...args){super(...args);window.testEvents=this}
        }""")
        await page.route('**/*',handle)
        await page.goto(base+'/v2/')
        await page.wait_for_function('window.h3?.connection.status==="online" && h3.player.hasFrame && !engSize.disabled')
        await page.wait_for_timeout(120)
        assert await page.locator('[id]').evaluate_all('nodes=>new Set(nodes.map(n=>n.id)).size===nodes.length')
        assert not await page.locator('#join,#joinForm,#joinHint').count()
        assert await page.locator('#input').is_editable()
        return page

    async def shot(name):
        if out:
            await page.screenshot(path=out/(name+'.jpg'),type='jpeg',quality=88)
    async def geometry(mode):
        await page.wait_for_function('mode=>document.documentElement.dataset.layout===mode',arg=mode)
        await page.mouse.wheel(0,800)
        await page.wait_for_timeout(80)
        state=await page.evaluate("""() => {
            const r = scene.getBoundingClientRect(), doc = document.documentElement;
            const visible = ['gear','redraw','mute','hangup','stop','input','send']
              .map(id=>document.getElementById(id)).filter(n=>n.offsetWidth);
            return [scrollX,scrollY,doc.scrollWidth-innerWidth,doc.scrollHeight-innerHeight,
              r.left,r.top,r.width-innerWidth,r.height-innerHeight,getComputedStyle(scene).objectFit,
              visible.filter(n=>{
                const b=n.getBoundingClientRect();
                return b.left<0 || b.right>innerWidth+1 || b.bottom>innerHeight || b.top<0 ||
                  !n.contains(document.elementFromPoint(b.x+b.width/2,b.y+b.height/2));
              }).map(n=>n.id)];
        }""")
        assert state==[0]*8+['contain',[]],state

    async def play_segment(seq, mode, text, final=True):
        await page.evaluate("""async item=>{
          await h3.player.unlock();
          for (const event of ['reply_delta','segment']) {
            testEvents.dispatchEvent(new MessageEvent('message',{
              data:JSON.stringify({...item,event,revision:h3.player.revision})
            }));
          }
        }""",dict(sequence=seq,role='head' if seq==1 else 'continuation',
                  final_segment=final,url='/'+mode+'.mp4',duration=124/24,text=text))

    async def caption(mode, text):
        await page.wait_for_function("s=>h3.player.current?.firstFrame && dialogue.innerText===s",arg=text,timeout=14000)
        await geometry(mode)
        assert await page.evaluate("""() => {
          const r=dialogue.getBoundingClientRect(), lines=dialogue.firstElementChild;
          return r.width>0 && r.top>0 && r.bottom<chat.getBoundingClientRect().top &&
            r.bottom<document.querySelector('.controls').getBoundingClientRect().top &&
            lines.clientHeight<=2*parseFloat(getComputedStyle(lines).lineHeight)+1 &&
            !document.querySelector('#conversation').offsetWidth;
        }""")

    page=await open_page(390,844,True)
    await page.wait_for_function("!engineWait.hidden && engineWait.textContent.includes('引擎加载中 ≈34s')")
    assert not await page.is_visible('#phase')
    await shot('engine-loading')
    await page.wait_for_function("engineWait.textContent.includes('≈33s')")
    loading=dict(elapsed_s=37, estimate_s=34)
    await page.wait_for_function("engineWait.textContent.includes('已等 37s')")
    loading=None
    await page.wait_for_function("engineWait.hidden && !document.getElementById('phase').hidden")
    print('PASS v2 cold start countdown and ready transition',flush=True)
    first='风有点凉，记得带件外套。'
    second='等太阳落下去，我们就沿着海边慢慢走回去，好不好？'
    assert await page.is_checked('#showCaptions')
    await play_segment(1,'portrait',first,False)
    await caption('portrait',first)
    await play_segment(2,'portrait',second)
    await page.wait_for_timeout(400)
    assert await page.inner_text('#dialogue')==first
    await shot('caption-portrait')
    await caption('portrait',second)
    await shot('caption-next')
    await page.wait_for_function("dialogue.hidden && !dialogue.textContent && h3.player.state!=='speech'",timeout=9000)
    await play_segment(3,'portrait',second*5)
    await caption('portrait',second*5)
    await page.wait_for_function('dialogue.firstElementChild.scrollTop>0')
    await page.click('#stop')
    assert not await page.is_visible('#dialogue')
    await page.close()

    clip=LANDSCAPE
    engine.activate(engine.save(dict(width=640,height=384)))
    page=await open_page(844,390,True)
    cue='等他靠近一点，再往后退一步。'
    await play_segment(1,'landscape',cue)
    await caption('landscape',cue)
    await shot('caption-landscape')
    await page.click('#gear')
    await page.uncheck('#showCaptions')
    assert await page.evaluate("dialogue.hidden && !dialogue.textContent && h3.player.state==='speech'")
    await shot('caption-setting-off')
    await page.click('#closeSettings')
    await geometry('landscape')
    assert await page.evaluate("dialogue.hidden && h3.player.state==='speech'")
    await shot('caption-off')
    await page.reload()
    await page.wait_for_function('window.h3?.connection.status==="online" && h3.player.hasFrame')
    assert not await page.is_checked('#showCaptions')
    await play_segment(1,'landscape',first)
    await page.wait_for_function("h3.player.current?.firstFrame && h3.player.state==='speech'")
    assert not await page.is_visible('#dialogue')
    await page.click('#gear')
    await page.check('#showCaptions')
    await page.click('#closeSettings')
    await caption('landscape',first)
    await page.click('#hangup')
    assert not await page.is_visible('#dialogue')
    await page.close()
    clip=PORTRAIT
    revision=0
    engine.activate(engine.save(dict(width=384,height=640)))
    print('PASS playback captions, advance, paging, idle, stop, setting, reload, hangup',flush=True)

    page=await open_page(390,844,True)
    await geometry('portrait')
    assert not await page.locator('#conversation').is_visible()
    assert turns[-1]['reply'] not in await page.locator('body').inner_text()
    await page.evaluate("""testEvents.dispatchEvent(new MessageEvent('message',{
        data:JSON.stringify({event:'reply_delta',revision:0,text:'记得带件外套。'})
    }))""")
    await page.wait_for_function("reply.textContent.endsWith('记得带件外套。')")
    assert '记得带件外套' not in await page.locator('body').inner_text()
    await shot('portrait')
    await page.click('#gear')
    await page.click('#historyPanel summary')
    history=await page.locator('#settings #conversation').inner_text()
    assert history.index(turns[-1]['user']) < history.index(turns[0]['user'])
    assert '记得带件外套' in history and turns[0]['reply'] in history
    await shot('history')
    await page.click('#closeSettings')
    assert '记得带件外套' not in await page.locator('body').inner_text()
    await geometry('portrait')
    await page.click('#gear')
    await page.click('#historyPanel summary')
    await page.click('#closeSettings')
    print('PASS restored and streaming messages only visible inside gear > chat history',flush=True)
    for w,h in [(360,800),(390,844)]:
        await page.set_viewport_size(dict(width=w,height=h))
        await geometry('portrait')
        await page.click('#gear')
        if w==360:
            await shot('menu')
        await page.click('#debugPanel summary')
        await page.wait_for_timeout(100)
        if w==390:
            await shot('settings')
        for lang in ['en','ja','ko','zh']:
            await page.evaluate("lang=>callUI.setLanguage(lang)",lang)
            assert await page.locator('.sheet-body').evaluate('n=>n.scrollWidth<=n.clientWidth+1'),(w,lang)
        await page.click('#closeSettings')
        await geometry('portrait')
        if w==360:
            await page.click('#gear')
            await page.click('#debugPanel summary')
            await page.keyboard.press('Escape')
    print('PASS 360/390 portrait, no scroll, panel open/close and four locales',flush=True)

    await page.fill('#input','今天想去哪里？')
    stage=await page.locator('#scene').bounding_box()
    await page.evaluate("""() => {
      Object.defineProperty(visualViewport,'height',{value:500,configurable:true});
      visualViewport.dispatchEvent(new Event('resize'));
      const keyboard=document.createElement('aside');
      keyboard.id='mock-ime';
      keyboard.style.cssText='position:fixed;inset:500px 0 0;background:#24272c;color:#ddd;display:grid;place-content:center;font-size:14px';
      keyboard.textContent='模拟软键盘区域 · 344 px';
      document.body.append(keyboard);
    }""")
    assert await page.locator('#scene').bounding_box()==stage
    assert await page.locator('#chat').evaluate('el=>el.getBoundingClientRect().bottom<=500')
    await shot('keyboard')
    await page.evaluate("""() => {
        document.querySelector('#mock-ime').remove();
        delete visualViewport.height;
        visualViewport.dispatchEvent(new Event('resize'));
    }""")
    for height in (804,754,694,492):
        await page.set_viewport_size(dict(width=390,height=height))
        await page.wait_for_timeout(80)
        assert await page.locator('#scene').bounding_box()==stage
    assert await page.evaluate('scrollY===0 && chat.getBoundingClientRect().bottom<=492')
    await page.set_viewport_size(dict(width=390,height=844))
    await page.click('#send')
    await page.wait_for_function("!document.getElementById('stop').disabled")
    await page.click('#stop')
    assert messages[-1]=='今天想去哪里？'
    print('PASS visual and layout viewport keyboard simulations, send and stop',flush=True)
    await page.click('#gear')
    await page.select_option('#language','en')
    await page.wait_for_function("h3.language==='en'")
    await page.select_option('#language','zh')
    await page.wait_for_function("h3.language==='zh'")
    await page.click('#livePrompt summary')
    await page.fill('#prompt','Studio')
    await page.click('#apply')
    await page.wait_for_function("document.getElementById('after').textContent==='Studio'")
    await page.click('#promptPanel summary')
    await page.wait_for_function("lastPrompt.value==='Daylight'")
    await page.click('#debugPanel summary')
    async def write(selector, value=None):
        async with page.expect_response(base+'/api/engine/config'):
            if value is None: await page.click(selector)
            else: await page.select_option(selector,value)
    await write('#dbgSampler','piflow')
    await write('#dbgAnchor')
    assert engine.load()['anchor']['enabled']
    await write('#dbgAnchorReset')
    assert not engine.load()['anchor']['enabled']
    await write('#dbgReset')
    assert engine.load()['debug']=={}
    await page.click('#enginePanel summary')
    assert await page.is_checked('#engKeep') and '120' in await page.inner_text('#engKeepLabel')
    await write('#engKeep')
    assert engine.load()['keep_warm_enabled'] is False
    await page.wait_for_function("engStatus.textContent==='保温设置已生效'")
    assert not any(path.endswith('/restart') for path,body in writes)
    print('PASS disable warm standby without restart',flush=True)
    await page.click('#loraAdd')
    await page.wait_for_selector('.lora-menu:not([hidden])')
    await page.click('.lora-row:not([data-path]) .remove-layer')
    assert not await page.locator('.lora-row:not([data-path])').count()
    await write('#engSize','640x384')
    await page.wait_for_function("document.documentElement.dataset.layout==='landscape'")
    with patch.dict(server.sessions, {'busy':busy}, clear=True):
        async with page.expect_response(base+'/api/engine/restart') as response:
            await page.click('#engRestart')
        assert (await response.value).status==409
        await page.wait_for_function("engStatus.textContent.includes('回复正在生成')")
        await page.wait_for_function("engStatus.getBoundingClientRect().bottom<=innerHeight+1")
        await shot('restart-blocked')
        busy.active_render=False
        await page.wait_for_function("!engStatus.textContent && !engRestart.disabled",timeout=8000)
    assert sum(path.endswith('/restart') for path,body in writes)==1
    print('PASS restart 409 cleared on drain without auto-restarting',flush=True)
    await page.click('#engRestart')
    await page.wait_for_function("engStatus.textContent==='已重启'")
    assert engine.size()=='640x384'
    await page.click('#closeSettings')
    await geometry('landscape')
    await page.click('#gear')
    await page.locator('#enginePanel summary').evaluate("n=>n.scrollIntoView({block:'start'})")
    await shot('engine')
    await page.click('#engReset')
    await page.wait_for_function("engStatus.textContent.includes('已重置')")
    assert engine.size()=='384x640' and engine.active_steps==4
    await page.click('#closeSettings')
    await geometry('portrait')
    print('PASS language, live/director prompts, generation, Anchor, landscape restart and both resets',flush=True)
    await page.click('#redraw')
    await page.wait_for_function("redraw.disabled && redraw.textContent==='已排队'")
    await page.click('#mute')
    await page.wait_for_function("h3.active && h3.connection.voice==='open'")
    await shot('microphone')
    assert await page.locator('#mute').get_attribute('aria-pressed')=='true'
    assert not await page.locator('#input').is_editable()
    await page.click('#mute')
    assert await page.locator('#mute').get_attribute('aria-pressed')=='false'
    assert await page.locator('#input').is_editable()
    await page.click('#mute')
    await page.wait_for_function("h3.active && h3.connection.voice==='open'")
    await page.click('#gear')
    await page.wait_for_selector('#audioOptions')
    await page.click('#callInfo summary')
    await page.click('#record')
    await page.wait_for_function('h3.player.recording?.recorder.state==="recording"')
    await page.wait_for_timeout(300)
    await page.click('#record')
    await page.wait_for_function('recordStatus.textContent.includes("已保存")')
    await page.click('#closeSettings')
    await page.click('#hangup')
    await page.wait_for_function("!h3.session && !h3.active")
    assert await page.locator('#input').is_editable()
    await page.close()
    print('PASS redraw queue, microphone on/off, recording and hangup restores typing',flush=True)

    for w,h,mobile in [(1366,768,False),(844,390,True),(800,360,True)]:
        clip=LANDSCAPE
        engine.activate(engine.save(dict(width=640,height=384)))
        page=await open_page(w,h,mobile)
        await geometry('landscape')
        if w==844: await shot('landscape')
        if not mobile: await shot('desktop')
        await page.click('#gear')
        await page.click('#enginePanel summary')
        await page.wait_for_timeout(80)
        assert await page.locator('.sheet-body').evaluate('n=>n.scrollWidth<=n.clientWidth+1')
        await page.click('#closeSettings')
        if w==844:
            await page.fill('#input','向左走')
            await page.set_viewport_size(dict(width=w,height=148))
            await page.wait_for_timeout(100)
            assert await page.evaluate("scene.getBoundingClientRect().height===390 && chat.getBoundingClientRect().bottom<=148 && scrollY===0")
            await page.set_viewport_size(dict(width=w,height=h))
        # Decode real successive geometries without touching settings.
        for seq,mode in enumerate(('portrait','landscape'),1):
            await page.evaluate("""async ([sequence,mode])=>{
              const p=h3.player;
              await p.unlock();
              await p.enqueue({sequence,revision:p.revision,role:sequence===1?'head':'continuation',
                final_segment:sequence===2,url:'/'+mode+'.mp4',duration:5.167,audible:false,text:''});
            }""",[seq,mode])
            await page.wait_for_function("n=>h3.player.current?.item.sequence===n && h3.player.current.firstFrame",arg=seq,timeout=14000)
            await geometry(mode)
        await page.close()
    assert not errors,errors
    print('PASS 1366/844/800, decoded geometry switches, no browser errors',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--src',type=Path,default=ROOT)
    parser.add_argument('--out',type=Path)
    args=parser.parse_args()
    if args.out: args.out.mkdir(parents=True,exist_ok=True)
    asyncio.run(run(args.src.resolve(),args.out))
