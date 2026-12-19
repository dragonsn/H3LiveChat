"""Offline Chrome tests for the versioned silent reserve. Does not touch live sessions."""
import asyncio
from pathlib import Path
import sys
from urllib.parse import urlsplit

from accept_idle_prefetch import Replay, BASE, CID, SID, async_playwright

class Silent(Replay):
    def __init__(self, mode='on'):
        super().__init__(54,mode,fast=True)
        self.static=(Path(sys.argv[1]) if len(sys.argv)>1 else BASE)/'static'
        self.ids=self.ids[:2]
        self.by_parent={i['parent']:dict(i,fps=16,audible=False) for i in self.items[:2]}

    async def route(self,route):
        if urlsplit(route.request.url).path=='/api/director':
            return await route.fulfill(json={'motion_buffer':True})
        await super().route(route)

async def exercise(browser, mode):
    r=Silent(mode)
    await r.open(browser)
    p=r.page
    await p.wait_for_function("h3.player.dynamicIdle&&h3.player.motionBuffer")
    await p.evaluate("""()=>{const v=h3.player.current.entry.video; v.currentTime=v.duration-.1}""")
    await p.wait_for_function("h3.player.silentShot()&&h3.player.dynamicIdle")
    await p.fill('#input','test')
    await p.evaluate("h3.submit('test')")
    assert not r.interrupts
    assert await p.evaluate("""()=>{
      const p=h3.player;
      return p.silentShot()&&!p.current.entry.video.paused&&!!p.dynamicIdle&&p.thinking;
    }""")
    await p.evaluate("""()=>{const v=h3.player.current.entry.video; v.currentTime=v.duration-.18}""")
    await p.wait_for_function("id=>h3.player.current.item.id===id",arg=r.ids[1])
    await p.evaluate("""()=>{const v=h3.player.current.entry.video; v.currentTime=v.duration-.45}""")
    await p.wait_for_function("h3.player.current.replayAt>0",timeout=3000)
    await p.wait_for_timeout(400)
    if mode=='off':
        # Deliberately delay the test reply past the soft release, without
        # pretending it was a measured network or GPU response.
        await p.wait_for_function("callDiagnostics.marks.some(m=>m.name==='wait_released_12s')",timeout=15000)
        assert not await p.locator('#error').text_content()
        assert await p.evaluate("!h3.player.current.entry.video.paused&&!h3.player.current.breath")
        print('PASS long wait, soft release still live')
    assert await p.evaluate("""()=>{
      const p=h3.player;
      return p.current.entry.video.muted&&p.current.entry.video.currentTime>.25&&!p.current.breath
          &&p.queue.length===0&&!p.current.held&&p.current.item.shot_version===54;
    }""")
    await p.evaluate("d=>sendEvent(d)",r.speech(r.sequence+1,r.sequence+1)|{'shot_version':55,'url':'/dialogue.mp4?2'})
    await p.wait_for_function("h3.player.current.item.shot_version===55&&h3.player.current.firstFrame")
    assert await p.evaluate("!h3.player.current.entry.video.loop&&!h3.player.current.replayAt")
    await p.click('#hangup')
    await p.wait_for_function('h3.player.stopped')
    assert await p.evaluate('h3.player.pool.size===0&&activeBlobs.size===0')
    assert not r.errors,r.errors
    print('PASS input, reserve, loop, speech interruption, hangup',mode)
    await p.close()

async def run():
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(channel='chrome',headless=True,
            args=['--mute-audio','--autoplay-policy=no-user-gesture-required'])
        class Direct:
            async def new_page(self):
                return await browser.new_page(user_agent='iPhone Safari')
        try:
            for mode in ['on','off']:await exercise(browser,mode)
            print('Chrome using the direct media element audio branch')
            await exercise(Direct(),'on')
        finally:await browser.close()
if __name__=='__main__':asyncio.run(run())
