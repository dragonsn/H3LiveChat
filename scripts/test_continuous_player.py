"""Opt-in path: silent video should survive input and SSE ordering. No live requests."""
import asyncio
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from playwright.async_api import async_playwright
import accept_idle_prefetch as replay

class TestPage(replay.Replay):
    async def route(self, route):
        path=urlsplit(route.request.url).path
        if path=='/api/director':
            return await route.fulfill(json={'continuous_idle':True})
        if path.endswith('/idle/next'):
            data=route.request.post_data_json
            if data['parent']=='speech:2':
                assert data.get('include_mp4') and data.get('continuous')
                item=self.items[0]
                meta=json.dumps(item,ensure_ascii=False).encode()
                raw=(replay.MEDIA / f"{item['id']}.mp4").read_bytes()
                return await route.fulfill(body=meta+raw,headers={'X-H3-JSON-Bytes':str(len(meta))},
                                           content_type='application/octet-stream')
            await self.blocked.wait()
            return await route.fulfill(status=204)
        return await super().route(route)

async def scenario(browser, direct=False):
    r=TestPage(54,'on',fast=True)
    await r.open(browser)
    p=r.page
    try:
        assert await p.evaluate("!!h3.player.directAudio")==direct
        await p.wait_for_function('h3.player.dynamicIdle',timeout=5000)
        assert not r.downloads
        await p.wait_for_function("h3.player.current.item.id",timeout=9500)
        # A prepared child must wait for the parent to *end*. Both of these
        # events may call playIdle without the parent having reached its tail.
        assert await p.evaluate("""async()=>{
          const player=h3.player, current=player.current;
          const saved=player.dynamicIdle;
          const original=player.play;
          let premature=0;
          player.dynamicIdle={...current.item,id:'next',parent:player.lastEndpoint,audible:false};
          player.play=async()=>{premature++};
          try{
            player.setListening(true);
            player.setListening(false);
            await player.acknowledge();
            return !premature&&player.current===current&&player.dynamicIdle?.id==='next';
          }finally{
            player.thinking=false;
            player.dynamicIdle=saved;
            player.play=original;
          }
        }""")
        print('PASS VAD and voice acknowledgement preserve the unplayed parent and its successor')
        await p.locator('#input').fill('今天天气怎么样')
        await p.evaluate("""async()=>{
          await h3.submit('今天天气怎么样');
          sendEvent({event:'settings',continuous:true,revision:3});
          sendEvent({event:'direction_ready',action:'keep',revision:3});
          sendEvent({event:'generating',revision:3,sequence:3,role:'head'});
        }""")
        pos=await p.evaluate("h3.player.current.entry.video.currentTime")
        await p.wait_for_timeout(360)
        assert await p.evaluate("""t=>h3.player.current.entry.video.currentTime>t+.18
              && !h3.player.current.held && h3.player.revision===3""",pos)
        assert not r.interrupts and not r.errors,(r.interrupts,r.errors)
        await p.evaluate("document.getElementById('hangup').click()")
        await p.wait_for_timeout(100)
        assert await p.evaluate("h3.player.stopped&&h3.player.pool.size===0&&activeBlobs.size===0")
        print('PASS inline first idle, continued input, SSE acknowledgement, hangup cleanup')
    finally:
        r.blocked.set()
        await p.close()

async def main():
    replay.CANDIDATE=Path(os.getenv('H3_TEST_SRC',str(replay.BASE))).resolve()
    async with async_playwright() as p:
        b=await p.chromium.launch(channel='chrome',headless=True,args=[
            '--mute-audio','--autoplay-policy=no-user-gesture-required'])
        try:
            await scenario(b)
            context=await b.new_context(
                user_agent='Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1',
                has_touch=True, is_mobile=True, viewport={'width':390,'height':844})
            try:
                await scenario(context, direct=True)
                print('PASS Chrome direct audio branch, mobile viewport and touch')
            finally:
                await context.close()
        finally:await b.close()

if __name__=='__main__':asyncio.run(main())
