"""Offline regression for the release and the 18892 isolated build."""
import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import numpy as np
import cv2

ROOT=Path(__file__).resolve().parents[1]
LIVE=ROOT/'releases/latent-20261214-live'
parser=argparse.ArgumentParser()
parser.add_argument('--src',type=Path,default=LIVE)
parser.add_argument('--chrome',action='store_true')
args=parser.parse_args()
sys.path.insert(0,str(args.src.resolve()))
from app import server, handoff, media, native_asr, playout
assert server.ROOT==args.src.resolve()

class Timing(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.flow=playout.Playout()
        self.session=SimpleNamespace(closed=False,playout=self.flow,track=asyncio.create_task,
                                     id='example',emit=lambda *a,**kw:None)
        self.result=dict(record={'version':1},parts=[dict(text='hi',shot=dict(
            action='',camera='',changed=False,action_mode='keep'))])
        self.body=dict(version=1,lead=1.0,parent='old')

    async def child(self,s,body,flow):
        await asyncio.sleep(.025)
        return dict(audible=False,session=s.id,version=body['version'],duration=85/16,
                    id='new',parent=body['parent'])

    async def test_needed(self):
        task=self.flow.launch(self.session,self.body,self.child)
        result=await self.flow.reserve(self.session,self.result)
        self.assertTrue(task.done())
        self.assertEqual(result,'new')
        self.assertIsNone(self.flow.finish)

    async def test_settings(self):
        task=self.flow.launch(self.session,self.body,self.child)
        self.session.playout=playout.Playout()
        self.assertIsNone(await self.flow.reserve(self.session,self.result))
        await task

    async def test_already_covered(self):
        self.flow.version=1
        self.flow.ready.append(('old',time.monotonic()+6.1))
        task=self.flow.launch(self.session,self.body,self.child)
        self.assertEqual(await self.flow.reserve(self.session,self.result),'old')
        self.assertFalse(task.done())
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)

    async def test_preempt_even_without_surplus(self):
        self.flow.version=1
        self.flow.ready.append(('old',time.monotonic()+1))
        task=self.flow.launch(self.session,self.body,self.child)
        self.flow.on_input(1)
        self.assertIs(self.flow.preempt,task)
        self.assertEqual(await self.flow.reserve(self.session,self.result),'old')
        self.assertFalse(task.done())
        self.flow.confirm('old',2)
        self.assertAlmostEqual(self.flow.ready[-1][1]-time.monotonic(),2,places=1)
        task.cancel()
        await asyncio.gather(task,return_exceptions=True)

    async def test_wrong_version(self):
        task=self.flow.launch(self.session,self.body,self.child)
        self.result['record']['version']=2
        self.assertIsNone(await self.flow.reserve(self.session,self.result))
        self.assertFalse(task.done())
        await task

    async def test_no_cross_session(self):
        async def wrong(*a,**kw):
            d=await self.child(*a,**kw)
            d['session']='other'
            return d
        await self.flow.launch(self.session,self.body,wrong)
        self.assertFalse(self.flow.ready)

    async def test_timeout_cancels_warm_successor(self):
        from app import lifecycle
        async def waiting(*a,**kw):
            await asyncio.sleep(90)
        with tempfile.TemporaryDirectory() as tmp, patch.object(server,'RUN',Path(tmp)), \
             patch.object(server,'sessions',{}), patch.object(lifecycle,'log'), \
             patch.object(lifecycle,'release') as release:
            s=server.Session('selftest','')
            server.sessions[s.id]=s
            s.signal.clear()
            s.last_seen=time.monotonic()-lifecycle.TIMEOUT-.01
            task=s.playout.launch(s,self.body,waiting)
            watch=asyncio.create_task(lifecycle.watch(server.sessions,server.close_session))
            try:
                await asyncio.wait_for(s.signal.wait(),3)
                for _ in range(50):
                    if release.await_count:break
                    await asyncio.sleep(.01)
                self.assertTrue(task.cancelled())
                self.assertEqual(s.events[-1]['reason'],'timeout')
                self.assertFalse(server.sessions)
                release.assert_awaited_once()
            finally:
                watch.cancel()
                await asyncio.gather(watch,return_exceptions=True)

    async def test_sse_direction_category_without_trace(self):
        async def online():return False
        meaning=dict(event='direction',revision=2,at=1.23,intent='camera')
        session=SimpleNamespace(signal=asyncio.Event(),closed=True,
            events=[dict(event='gpu_guard'),dict(meaning,calls=['private'],parse_s=1)])
        with patch.object(server,'get_session',return_value=session):
            response=await server.events('test',SimpleNamespace(headers={},is_disconnected=online))
            events=[item async for item in response.body_iterator]
        self.assertEqual(len(events),2)
        self.assertEqual(events[0],': connected\n\n')
        self.assertEqual(json.loads(events[1].split('data: ',1)[1]),meaning)

    async def test_publish_all_fresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            src=Path(tmp)/'raw.mp4'
            dst=Path(tmp)/'out.mp4'
            frames=np.broadcast_to(np.arange(107,dtype=np.uint8)[:,None,None]*2+20,(107,512,320))
            subprocess.run(['ffmpeg','-v','error','-f','rawvideo','-s','320x512','-pix_fmt','gray',
                            '-r','24','-i','-','-c:v','libx264','-crf','0',str(src)],input=frames.tobytes(),check=True)
            media.publish_video(src,dst,85,skip=22,fps=16)
            cap=cv2.VideoCapture(str(dst))
            self.assertEqual(cap.get(cv2.CAP_PROP_FPS),16)
            self.assertEqual(cap.get(cv2.CAP_PROP_FRAME_COUNT),85)
            luma=[]
            while True:
                ok,frame=cap.read()
                if not ok:break
                luma.append(frame[:,:,0].mean())
            cap.release()
            self.assertEqual(len(luma),85)
            self.assertTrue(np.all(np.diff(luma)>0))
            self.assertLess(abs(luma[0]-64),6)
            self.assertLess(abs(luma[-1]-232),6)

def stage_director_test(dest):
    # Use the actual candidate. The 20261213 lab normally applies a historical patch.
    for name in ('app','static'):
        shutil.copytree(server.ROOT/name,dest/name)
    (dest/'runtime').mkdir()
    (dest/'characters/motion').mkdir(parents=True)
    shutil.copy2(LIVE/'characters/idle-beats.json',dest/'characters/idle-beats.json')

async def continuous_replay(replay):
    from urllib.parse import urlsplit

    class Enabled(replay.Replay):
        async def route(self, route):
            path=urlsplit(route.request.url).path
            if path=='/api/director':
                return await route.fulfill(json=dict(continuous_idle=True))
            if path=='/next.mp4':
                return await route.fulfill(path=replay.BASE/f'runtime/{replay.SID}/{self.sequence:04}.mp4')
            return await super().route(route)

    async with replay.async_playwright() as pw:
        browser=await pw.chromium.launch(channel='chrome',headless=True,args=[
            '--mute-audio','--autoplay-policy=no-user-gesture-required'])
        test=Enabled(54,'on',fast=True)
        await test.open(browser)
        p=test.page
        await p.wait_for_function('h3.player.dynamicIdle?.continuous',timeout=6500)
        await p.evaluate("h3.submit('测试输入')")
        assert not test.interrupts
        assert await p.evaluate('h3.player.revision===3 && !!h3.player.dynamicIdle')
        if await p.evaluate("Number(h3.build.split('flow')[1])>=7"):
            await p.evaluate("d=>sendEvent(d)",dict(event='direction',revision=3,intent='action'))
            await p.wait_for_function("document.getElementById('phase').textContent==='正在准备动作'",timeout=2000)
            await p.evaluate("d=>sendEvent(d)",dict(event='direction',revision=2,intent='reply'))
            assert await p.evaluate("document.getElementById('phase').textContent==='正在准备动作'")
        await p.evaluate('()=>{const v=h3.player.current.entry.video;v.currentTime=v.duration-.1}')
        await p.wait_for_function('id=>h3.player.lastEndpoint===id',arg=test.ids[0],timeout=6000)
        await p.wait_for_function('!!h3.player.dynamicIdle',timeout=6000)
        await p.evaluate('h3.player.acknowledge()')
        await p.wait_for_timeout(250)
        assert await p.evaluate('id=>h3.player.lastEndpoint===id&&!h3.player.current.held',test.ids[0])
        await p.evaluate('d=>sendEvent(d)',dict(test.speech(3,3),url='/next.mp4',shot_version=55))
        await p.wait_for_function("h3.player.lastEndpoint==='speech:3'",timeout=5000)
        assert await p.evaluate('!h3.player.dynamicIdle&&!h3.player.startingIdle')
        await p.evaluate("document.getElementById('hangup').click()")
        assert await p.evaluate("!h3.session&&!h3.player.pool.size&&!activeBlobs.size")
        assert not test.errors,test.errors
        print('PASS real MP4 carry, input, voice acknowledgement, new shot, disposal')
        await browser.close()


def run():
    import test_hangup,test_live_latent_7,test_director_state as director_tests
    director_tests.copy_source=stage_director_test
    original=director_tests.PublishingTests.test_cached_idle_has_prompt_without_rendering
    async def legacy_cache(test):
        # The fixture has a PNG but no latent and predates lifecycle.Session.closed.
        def fixture(**kw):
            return SimpleNamespace(**({'closed':False,'debug':{}}|kw))
        with patch.object(director_tests,'SimpleNamespace',fixture), \
             patch.object(director_tests.idle.lifecycle,'LOCAL',False), \
             patch.dict(os.environ,H3_HANDOFF='off'):
            await original(test)
    director_tests.PublishingTests.test_cached_idle_has_prompt_without_rendering=legacy_cache
    suite=unittest.TestSuite()
    for mod in (test_hangup,test_live_latent_7,director_tests,sys.modules[__name__]):
        suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(mod))
    r=unittest.TextTestRunner(verbosity=1).run(suite)
    if args.chrome:
        import accept_idle_prefetch as replay
        import test_idle_prefetch
        replay.CANDIDATE=server.ROOT
        asyncio.run(continuous_replay(replay))
        asyncio.run(test_idle_prefetch.main())
    if not r.wasSuccessful():sys.exit(1)

if __name__=='__main__':run()
