"""Session-local playout contract. Does not start the server or touch runtime."""
import asyncio
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, os.getenv('H3_TEST_SRC',str(Path(__file__).resolve().parents[1]/'releases/latent-20261214-live')))
from app.motion import Motion

class MotionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.m=Motion()
        self.m.enabled=True
        self.m.reset(4, 'speech:1', 4.1)
        self.s=SimpleNamespace(id='qa',closed=False,track=asyncio.create_task,emit=lambda *a,**k:None)

    async def result(self, session, body, **kw):
        return dict(id=body['parent']+'a',version=4,parent=body['parent'],duration=4.25,
                    audible=False,session=session.id,kind='h3idle')

    def enqueue(self, parent='speech:1', generate=None):
        return self.m.start(self.s,{'parent':parent,'version':4},generate or self.result)

    async def test_reuses_prime_and_bounds_lookahead(self):
        task=self.enqueue()
        self.assertIs(self.enqueue(),task)
        a=await task
        self.assertIs(a,self.enqueue())
        b=await self.enqueue(a['id'])
        self.assertIsNone(self.enqueue(b['id']))
        self.assertIsNone(self.enqueue('other'))
        self.m.position(4,b['id'],1)
        self.assertEqual(self.m.playing,'speech:1')
        self.m.position(4,a['id'],3)
        self.assertEqual(self.m.playing,a['id'])
        self.assertTrue(await self.enqueue(b['id']))

    async def test_no_delay_if_covered(self):
        a=await self.enqueue()
        event=asyncio.Event()
        async def wait(*args,**kwargs):
            await event.wait()
            return await self.result(*args,**kwargs)
        pending=self.enqueue(a['id'],wait)
        endpoint=await asyncio.wait_for(self.m.select(self.s,4,True),.2)
        self.assertEqual(endpoint,a['id'])
        event.set()
        self.assertIsNone(await pending)
        self.assertTrue(self.m.frozen)
        self.assertIsNone(self.enqueue(a['id']))

    async def test_invalidated_job_cannot_advance(self):
        task=self.enqueue()
        self.m.reset(5)
        self.assertIsNone(await task)
        self.assertIsNone(await self.m.select(self.s,4,False))
        self.assertFalse(self.m.children)

    async def test_same_version_reset_drops_old_completion(self):
        old=self.enqueue()
        self.m.reset(4,'speech:1',4.1)
        self.assertIsNone(await old)
        self.assertFalse(self.m.children)
        self.assertTrue(await self.enqueue())

    async def test_anchor_uses_first_sufficient_child(self):
        a=await self.enqueue()
        await self.enqueue(a['id'])
        self.assertEqual(await self.m.select(self.s,4,True),a['id'])

    async def test_hangup_cancels_inflight_generation(self):
        async def until_closed(*args,**kwargs):
            await asyncio.sleep(60)
        task=self.enqueue(generate=until_closed)
        await asyncio.sleep(0)
        self.s.closed=True
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertIsNone(self.m.pending)
        self.assertFalse(self.m.children)

    async def test_stale_clock_and_untrusted_duration(self):
        before=self.m.end
        self.m.position(40,'speech:1',1)
        self.m.position(4,'speech:1',100)
        self.m.position(4,'speech:1',float('nan'))
        self.assertEqual(before,self.m.end)

    async def test_silent_same_chain_only(self):
        for changes in ({'audible':True},{'version':5},{'parent':'other'},
                        {'session':'other'},{'kind':'speech'}):
            async def invalid(*a,**kw):
                return {**(await self.result(*a,**kw)),**changes}
            self.assertIsNone(await self.enqueue(generate=invalid))
            self.assertFalse(self.m.children)

    async def test_needed_clip_can_finish(self):
        task=self.enqueue()
        self.assertEqual(await self.m.select(self.s,4,False),'speech:1a')
        self.assertTrue(task.done())
        self.assertGreater(self.m.tail()[1],8)
        self.assertIsNone(self.m.pending)

if __name__=='__main__':unittest.main()
