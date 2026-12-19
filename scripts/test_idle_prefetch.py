"""Exercise the release player and app together against controlled responses."""
import asyncio
import time

from playwright.async_api import async_playwright

from accept_idle_prefetch import Replay


async def wait(page, condition):
    await page.wait_for_function(condition, timeout=5500)


async def end_speech(page):
    await page.evaluate("""()=>{
      const v=h3.player.current.entry.video;
      v.currentTime=v.duration-0.1;
    }""")


async def check_depth(browser, mode):
    r = Replay(54, mode, fast=True)
    await r.open(browser)
    p = r.page
    await wait(p, 'h3.player.dynamicIdle')
    await p.wait_for_timeout(600)
    expected = 2 if mode == 'on' else 1
    assert len(r.requests) == expected and r.downloads == r.ids[:1]
    assert await p.evaluate("h3.player.lastEndpoint==='speech:2'")
    assert await p.evaluate("h3.player.dynamicIdle.id") == r.ids[0]
    if mode == 'on':
        # Both JSONs arrived during speech. The child download started first.
        marks = await p.evaluate("callDiagnostics.marks.filter(m=>m.name.startsWith('idle_')).map(m=>m.name)")
        assert marks[:5] == ['idle_request', 'idle_json', 'idle_request', 'idle_json', 'idle_ready'], marks
    await end_speech(p)
    await wait(p, "h3.player.current.item.kind==='h3idle'&&h3.player.dynamicIdle")
    await p.wait_for_timeout(300)
    assert r.requests == [r.items[0]['parent']] + r.ids[:expected], r.requests
    assert r.downloads == r.ids[:2]
    assert await p.evaluate("h3.player.dynamicIdle.parent===h3.player.lastEndpoint")
    assert not r.errors, r.errors
    await p.close()


async def invalid_and_retry(browser):
    r = Replay(54, 'on', fast=True)
    times = []
    variants = [None, {'version': 55}, {'audible': True}, {'parent': 'wrong'},
                {'character': 'other'}, {'kind': 'speech'}, {'id': 'speech:2'}, {}]

    async def serve(route, body):
        times.append(time.perf_counter())
        if body['parent'] == 'speech:2':
            change = variants.pop(0)
            if change is None:
                return await route.fulfill(status=204)
            return await route.fulfill(json=r.items[0] | change)
        return await route.fulfill(json=r.items[1] | {'version': 50})

    r.override = serve
    await r.open(browser)
    await wait(r.page, "h3.player.dynamicIdle")
    assert min(b-a for a, b in zip(times[:7], times[1:8])) > .22
    assert r.requests[:8] == ['speech:2'] * 8 and r.requests[8] == r.ids[0]
    assert r.downloads == r.ids[:1] and not r.errors
    await r.page.close()


async def failed_download(browser):
    r = Replay(54, 'on', fast=True)
    release = asyncio.Event()

    async def serve(route, body):
        if body['parent'] == 'speech:2':
            await release.wait()
            return await route.fulfill(json=r.items[0] | dict(url='/failed.mp4'))
        await r.blocked.wait()
        await route.fulfill(status=204)

    async def failed(route):
        await asyncio.sleep(.1)
        await route.fulfill(status=500)

    r.override = serve
    await r.open(browser)
    await r.page.route('**/failed.mp4', failed)
    release.set()
    await asyncio.wait_for(r.blocked.wait(), 3)
    assert r.requests == ['speech:2', r.ids[0]] and not r.errors
    assert await r.page.evaluate("""!h3.player.dynamicIdle&&!h3.player.pool.has('/failed.mp4')
        &&aborts.some(u=>u.endsWith('/idle/next'))&&h3.player.lastEndpoint==='speech:2'""")
    await r.page.close()


async def unversioned(browser):
    r = Replay(54, 'on', fast=True)
    original = r.speech
    r.speech = lambda seq, rev: original(seq, rev) | dict(shot_version=None)
    await r.open(browser)
    await r.page.wait_for_function("h3.player.current.item.kind==='h3idle'", timeout=14000)
    await r.page.wait_for_timeout(500)
    assert r.requests == ['speech:2'] and r.downloads == r.ids[:1] and not r.errors
    await r.page.close()


ACTIONS = {
    'input': "document.getElementById('input').dispatchEvent(new Event('input'))",
    'hidden': "Object.defineProperty(document,'hidden',{value:true});document.dispatchEvent(new Event('visibilitychange'))",
    'offline': "window.dispatchEvent(new Event('offline'))",
    'pagehide': "window.dispatchEvent(new Event('pagehide'))",
    'revision': "sendEvent({event:'settings',revision:3})",
    'version': "h3.player.current.item.shot_version=55",
    'character': "const c=document.getElementById('character');c.value='other';c.onchange()",
    'foreground': "sendEvent({event:'generating',revision:2,role:'continuation',sequence:3})",
}


async def cancel(browser, action, phase):
    r = Replay(54, 'on', fast=True)
    posted, finish = asyncio.Event(), asyncio.Event()

    async def serve(route, body):
        if body['parent'] == 'speech:2':
            return await route.fulfill(json=r.items[0])
        posted.set()
        await finish.wait()
        return await route.fulfill(json=r.items[1])

    r.override = serve
    await r.open(browser)
    p = r.page
    await asyncio.wait_for(posted.wait(), 4)
    if phase == 'playing':
        await wait(p, 'h3.player.dynamicIdle')
        await p.evaluate("""()=>{
          const v=h3.player.pool.get(h3.player.dynamicIdle.url).video;
          v.play=()=>new Promise(()=>{});
        }""")
        await end_speech(p)
        await wait(p, '!!h3.player.loadingEntry&&!!h3.player.startingIdle')
    elif phase == 'ready':
        await wait(p, 'h3.player.dynamicIdle')
    await p.evaluate('()=>{' + ACTIONS[action] + '}')
    if action == 'version':
        await wait(p, "aborts.some(u=>u.endsWith('/idle/next'))")
    finish.set()
    await p.wait_for_timeout(140)
    status = await p.evaluate("""()=>{
        const pl=h3.player;
        return {aborts,queued:!!pl.dynamicIdle,starting:!!pl.startingIdle,
                leaked:[...pl.pool.values()].some(e=>e.item.kind==='h3idle'),
                blobs:activeBlobs.size,owned:[...pl.pool.values()].filter(e=>e.blobUrl).length,
                endpoint:pl.lastEndpoint}
    }""")
    assert any(u.endswith('/idle/next') for u in status['aborts']), (action, phase, status)
    if phase == 'loading':
        assert any(u.endswith('.mp4') for u in status['aborts']), status
    assert not any(status[k] for k in ('queued', 'starting', 'leaked')), (action, phase, status)
    assert status['blobs'] == status['owned'] and status['endpoint'] in (None, 'speech:2'), status
    assert r.downloads == r.ids[:1] and not r.errors, (r.downloads, r.errors)
    await p.close()


async def main():
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True,
                                          args=['--mute-audio', '--autoplay-policy=no-user-gesture-required'])
        for mode in ['off', 'on']:
            await check_depth(browser, mode)
            print('PASS depth, promotion, deduplication', mode)
        await invalid_and_retry(browser)
        print('PASS 204 backoff, parent, version, character, kind, cycle and audio rejection')
        await failed_download(browser)
        print('PASS failed download drops branch and interrupts successor')
        for action in ACTIONS:
            await cancel(browser, action, 'ready')
            print('PASS cancellation while ready:', action)
        for phase in ['loading', 'playing']:
            await cancel(browser, 'input', phase)
            print('PASS input during', phase)
        await unversioned(browser)
        print('PASS no speculation for unversioned opening beat')
        await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
