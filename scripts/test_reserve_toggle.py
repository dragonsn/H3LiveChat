"""Chrome on the isolated UI fixture. No calls to 8870 or production writes."""
import argparse
import asyncio
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import test_ui_v2 as ui


async def exercise(browser, base, client, engine, out):
    from app.media import fragment_mp4
    data = fragment_mp4(clip)
    errors, writes = [], []
    context = await browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
    await context.add_init_script("""window.EventSource=class extends EventSource {
        constructor(...args){super(...args);window.eventsFixture=this}
    }""")

    async def handle(route):
        req = route.request
        assert req.url.startswith(base + '/')
        path = urlsplit(req.url).path
        if path == '/loop.mp4':
            return await route.fulfill(path=clip, content_type='video/mp4')
        if '/segments/' in path:
            return await route.fulfill(body=data, content_type='video/mp4')
        if path == '/api/engine/loras':
            return await route.fulfill(json=dict(count=0, scanned=[], missing=[], source='test', items=[], total=0))
        if path.startswith('/api/engine'):
            if req.method != 'GET':
                writes.append((path, req.post_data_json))
            res = client.request(req.method, path, content=req.post_data)
            return await route.fulfill(json=res.json(), status=res.status_code)
        if path == '/api/characters':
            return await route.fulfill(json=[dict(id='einstein', name='米拉', prompt_name='Mira')])
        if path in ('/api/sessions', ui.VOICE, ui.VOICE+'/resume', ui.VOICE+'/cancel'):
            return await route.fulfill(json=dict(id=ui.SID, revision=0, preset='einstein',
                prompt='', attachment='fixture', cursor=0, turns=[], language='zh', language_revision=0))
        await route.continue_()

    await context.route('**/*', handle)

    async def open_settings(version, page=None):
        if page is None:
            page = await context.new_page()
            page.on('pageerror', lambda e: errors.append(str(e)))
            await page.goto(base + ('/v2/' if version == 2 else '/'))
        else:
            await page.reload()
        await page.wait_for_function("window.h3?.connection.status==='online' && window.eventsFixture && !engSize.disabled")
        await page.evaluate("callUI.setLanguage('zh')")
        if version == 2:
            await page.click('#gear')
        if not await page.locator('#debugPanel').evaluate('x=>x.open'):
            await page.click('#debugPanel summary')
        await page.locator('#debugPanel summary').evaluate("n=>n.scrollIntoView({block:'start',behavior:'instant'})")
        await page.wait_for_timeout(250)
        assert await page.get_by_role('switch', name='长回复先攒几段再开播').is_visible()
        return page

    async def capture(page, name):
        if out:
            await page.screenshot(path=out/(name+'.png'))

    async def check_timing(page, version, count, adaptive):
        if version == 2:
            await page.click('#closeSettings')
        else:
            await page.click('#debugPanel summary')
        await page.evaluate("""async count=>{
            await h3.player.unlock();
            for(const event of ['generating','segment']){
                const data={event,at:event==='generating'?1000:1006.07,sequence:1,role:'head',
                    revision:h3.player.revision,segment_index:1,segment_count:count,
                    text:'海风吹过清晨的屋顶',character:'einstein',role_name:'Mira',
                    url:'/api/sessions/'+h3.session+'/segments/1.mp4?revision='+h3.player.revision,
                    duration:119/24,frames:119,continuous_audio:true,final_segment:false};
                eventsFixture.dispatchEvent(new MessageEvent('message',{data:JSON.stringify(data)}));
            }
        }""", count)
        await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='speech_reserve')",timeout=6000)
        mark = await page.evaluate("callDiagnostics.marks.find(m=>m.name==='speech_reserve')")
        assert bool(mark.get('approved')) == adaptive, mark
        if adaptive:
            assert mark['extra_ms'] > 10000, mark
            assert '正在缓冲长回复' in await page.inner_text('#phase')
        else:
            assert mark['extra_ms'] <= 1100, mark
            await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='first_frame'&&m.sequence===1)",timeout=4000)
        print(f"PASS v{version} {count} segments adaptive={adaptive} reserve={mark['extra_ms']} ms", flush=True)
        await page.close()

    try:
        for version in (1,2):
            p = await open_settings(version)
            assert not await p.is_checked('#dbgReserve')
            await capture(p, f'v{version}-off')
            await check_timing(p,version,18,False)
        one = await open_settings(1)
        two = await open_settings(2)
        await one.check('#dbgReserve')
        await two.wait_for_function("document.getElementById('dbgReserve').checked")
        await capture(one, 'v1-on')
        await open_settings(2,two)
        assert await two.is_checked('#dbgReserve')
        await capture(two, 'v2-on')
        print('PASS v1 to v2 across tabs and reload')
        await check_timing(two,2,18,True)
        await check_timing(one,1,18,True)
        short = await open_settings(2)
        assert await short.is_checked('#dbgReserve')
        await check_timing(short,2,4,False)
        two = await open_settings(2)
        await two.uncheck('#dbgReserve')
        one = await open_settings(1)
        assert not await one.is_checked('#dbgReserve')
        await two.check('#dbgReserve')
        await one.wait_for_function("document.getElementById('dbgReserve').checked")
        assert not writes, writes
        print('PASS v2 to v1, explicit off, no engine mutations')
        await one.click('#dbgReset')
        await two.wait_for_function("!document.getElementById('dbgReserve').checked")
        assert len(writes)==1 and writes[0][1]=={'debug':{}}, writes
        assert not errors, errors
        print('PASS reset and no browser errors')
    finally:
        await context.close()


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--src', type=Path, default=ui.LIVE)
    parser.add_argument('--clip', type=Path, default=ui.PORTRAIT)
    parser.add_argument('--out', type=Path)
    args=parser.parse_args()
    clip=args.clip.resolve()
    if args.out:
        args.out.mkdir(parents=True,exist_ok=True)
    with patch.object(ui,'exercise',exercise):
        asyncio.run(ui.run(args.src.resolve(),args.out))
