"""Chrome panel and opt-in live playback. All dialogue goes to isolated selftest."""
import asyncio
import json
import os
from pathlib import Path
import sys
import time

from playwright.async_api import async_playwright, expect
import uvicorn

import measure_playback_buffer as qa

PANEL_ONLY = '--panel' in sys.argv
ROOT = qa.ROOT
BASE = 'http://127.0.0.1:18873'
DEFAULT = dict(enabled=False, strength=.25)
TURN = '请保持成年精灵的形象和当前场景，固定镜头看着我，用二十秒讲一个小星星迷路后找到家的故事，讲到结尾。'


async def panel(page, out, errors):
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.on('console', lambda message: errors.append(dict(text=message.text,location=message.location)) if message.type=='error' else None)
    page.on('response',lambda response:print('HTTP',response.status,response.url,flush=True) if response.status>=400 else None)
    await page.goto(BASE+'/')
    await page.wait_for_function('window.h3?.session',timeout=40000)
    if not PANEL_ONLY:await page.wait_for_function('h3.player.lastEndpoint',timeout=40000)
    await page.evaluate('''() => {
        window.dropped = {};
        setInterval(()=>{
            const c=h3.player.current, v=c?.entry?.video, seq=c?.item?.sequence;
            if(seq && v?.getVideoPlaybackQuality)
                dropped[seq]=Math.max(dropped[seq]||0,v.getVideoPlaybackQuality().droppedVideoFrames);
        },100);
    }''')
    await page.locator('#debugPanel summary').click()
    await expect(page.locator('#dbgAnchorState')).to_have_text('当前关闭 · 强度 0.25')
    sid = await page.evaluate('h3.session')
    assert not await page.locator('#dbgAnchor').is_checked()
    assert await page.locator('#dbgAnchorStrength').input_value()=='0.25'
    assert not await page.evaluate("JSON.stringify(localStorage).includes('dbgAnchor')")
    return sid


async def exercise(out,count):
    from app import server,lifecycle,director,postprocess
    assert director.SELFTEST and director.STATE==out/'state/selftest.json' and postprocess.enabled()
    assert server.ROOT==out
    lifecycle.LOCAL=False
    if PANEL_ONLY:
        from fastapi.responses import Response
        @server.app.middleware('http')
        async def no_render(request, call_next):
            if request.url.path.endswith('/idle/next'):return Response(status_code=204)
            return await call_next(request)
    web=uvicorn.Server(uvicorn.Config(server.app,host='127.0.0.1',port=18873,log_level='warning',access_log=False))
    task=asyncio.create_task(web.serve())
    errors=[]
    reports=[]
    try:
        while not web.started:
            if task.done():return await task
            await asyncio.sleep(.1)
        async with async_playwright() as pw:
            browser=await pw.chromium.launch(channel='chrome',headless=True,args=['--mute-audio',
                '--autoplay-policy=no-user-gesture-required','--disable-background-timer-throttling'])
            context=await browser.new_context(viewport=dict(width=412,height=844),device_scale_factor=2)
            page=await context.new_page()
            sid=await panel(page,out,errors)
            url=BASE+'/api/sessions/'+sid+'/debug'
            async def read():
                return (await (await context.request.get(url)).json())['anchor']
            async def set_value(enabled,value):
                await page.locator('#dbgAnchor').set_checked(enabled)
                await page.locator('#dbgAnchorStrength').fill(f'{value:.2f}')
                await page.locator('#dbgApply').click()
                await expect(page.locator('#dbgStatus')).to_contain_text('已应用')
                assert await read()==dict(enabled=enabled,strength=value)
            await set_value(True,.37)
            assert 'anchor' not in await page.evaluate("localStorage.getItem('h3debug.v1')||''")
            assert await page.evaluate("document.body.scrollWidth<=innerWidth")
            assert (await context.request.post(url,data={'anchor':dict(enabled=True,strength=1.1)})).status==422
            assert (await context.request.post(url,data={'anchor':dict(enabled='false')})).status==422
            await context.request.post(url,data=dict(anchor=DEFAULT),headers={'X-H3-Background':'1'})
            assert await read()==dict(enabled=True,strength=.37)
            if PANEL_ONLY:
                other=await context.new_page()
                sid2=await panel(other,out,errors)
                assert sid!=sid2 and (await read())['enabled']
                await other.locator('#hangup').click()
                await other.close()
            await page.locator('#dbgAnchorReset').click()
            await expect(page.locator('#dbgAnchorState')).to_have_text('当前关闭 · 强度 0.25')
            assert await read()==DEFAULT
            for i,enabled in enumerate((False,True),1):
                label='on' if enabled else 'off'
                await set_value(enabled,.25)
                await page.locator('#debugPanel').screenshot(path=out/(label+'.png'))
                print(label,sid,await read(),flush=True)
                if PANEL_ONLY:continue
                await page.locator('#input').fill(TURN)
                await page.locator('#input').press('Enter')
                await page.wait_for_function("""n=>callDiagnostics.marks.filter(m=>m.name==='speech_end'
                    &&m.sequence&&m.final_segment).length>=n ||
                    callDiagnostics.marks.some(m=>m.name==='backend_failure')""",arg=i,timeout=130000)
                data=await page.evaluate("""()=>({errors:callDiagnostics.errors,dropped,
                    marks:callDiagnostics.marks.filter(m=>['input_submit','speech_end','backend_failure',
                    'first_sound','first_frame'].includes(m.name))})""")
                events=server.sessions[sid].events
                rev=server.sessions[sid].revision
                segments=[e for e in events if e['event']=='segment' and e['revision']==rev]
                report=dict(enabled=enabled,revision=rev,**data,segments=[])
                for e in segments:
                    stem=out/'runtime'/sid/f"{e['sequence']:04d}.attempt0.h3"
                    submitted=json.loads(Path(str(stem)+'.submitted.json').read_bytes())
                    report['segments'].append(dict(sequence=e['sequence'],render_s=e['render_s'],total_s=e['total_s'],
                        attempts=e['attempts'],frames=e['frames'],job=submitted['job_id'],anchor=submitted.get('anchor'),
                        parent=submitted.get('parent_sha256'),postprocess=e.get('postprocess')))
                reports.append(report)
                (out/'browser.json').write_text(json.dumps(dict(chrome=browser.version,sid=sid,rounds=reports,
                                       errors=errors),ensure_ascii=False,indent=2),'utf8')
                print(label,[(item['sequence'],item['anchor']) for item in report['segments']],data['errors'],errors,flush=True)
                assert not data['errors'] and not any(e['event']=='error' for e in events)
                assert len(segments)>=2 and segments[-1]['final_segment']
                assert sum(m['name']=='speech_end' and bool(m.get('sequence')) for m in data['marks'])==sum(len(r['segments']) for r in reports)
                for k,item in enumerate(report['segments']):
                    assert item['attempts']==1 and item['postprocess']
                    expected=dict(mode='capture' if not k else 'apply',strength=.25) if enabled else None
                    assert item['anchor']==expected
            if not PANEL_ONLY:
                await asyncio.sleep(4)
            await page.locator('#dbgAnchorReset').click()
            await expect(page.locator('#dbgAnchorState')).to_have_text('当前关闭 · 强度 0.25')
            assert await read()==DEFAULT
            await page.locator('#hangup').click()
            await asyncio.sleep(.6)
            await browser.close()
            print('Chrome',browser.version,'errors',errors,flush=True)
            assert not errors,errors
    finally:
        for sess in list(server.sessions.values()):await server.close_session(sess.id,'qa_cleanup')
        web.should_exit=True
        await task


if __name__=='__main__':
    qa.QA=ROOT/'qa-records/anchor-toggle'
    label=('panel-' if PANEL_ONLY else 'chrome-')+time.strftime('%Y%m%d-%H%M%S')
    print(qa.QA/label,flush=True)
    if PANEL_ONLY:
        qa.GPU='http://127.0.0.1:18974'
        source=Path(os.environ.get('H3_TEST_RELEASE',qa.LIVE)).resolve()
        out=qa.prepare(label,source)
        asyncio.run(exercise(out,0))
    else:
        assert '--live' in sys.argv, 'Use --panel for CPU-only or --live for real 8766'
        sys.argv[:]=[sys.argv[0],label,'2']
        qa.exercise=exercise
        asyncio.run(qa.main())
