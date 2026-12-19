"""No Web, GPU or director state needed. Exercise actual release code."""
import asyncio
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
LIVE = Path(os.environ.get('H3_TEST_RELEASE', ROOT/'releases/latent-20261214-live')).resolve()
sys.path.insert(0, str(LIVE))
from app import idle, playout, postprocess as pp


def flat(value):
    return np.full((96, 96, 3), value, np.uint8)


class TestPost(unittest.TestCase):
    def test_fork_and_cut(self):
        shot = pp.Shot()
        for i in range(12):
            self.assertIsNone(shot.measure(flat(200))[0])
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)/'a.npz'
            shot.save(state)
            for _ in range(2):
                child = pp.Shot(state)
                frame = flat(220)
                self.assertEqual(pp.transform(frame, *child.measure(frame)).mean(), 210)
                self.assertEqual(child.count, 13)
                self.assertIsNone(child.measure(flat(80))[0])
                self.assertEqual((child.cuts, child.count), (1, 1))
                self.assertEqual(pp.Shot(state).count, 12)

    def test_ramp_and_bright(self):
        shot = pp.Shot()
        for i in range(953):
            frame = flat(241)
            # A sustained 12 pp increase leaves the original ramp unmodified.
            lut, w = shot.advance(flat(241)[:48,:48], 12. if i >= 12 else 0.)
            if i in (118, 119, 950, 951, 952):
                self.assertAlmostEqual(w, min(.2, .2*(i-118)/833))
                np.testing.assert_array_equal(pp.transform(frame, lut, w), frame)
        self.assertIsNone(shot.measure(flat(150))[0])
        self.assertEqual(shot.count, 1)

    def test_no_extra_blur_when_already_soft(self):
        shot = pp.Shot()
        for i in range(960):
            _, w = shot.measure(flat(120))
            self.assertEqual(w, 0)

    def test_gradual_light_and_colour_change(self):
        for channel in (slice(None),0,2):
            shot = pp.Shot()
            for _ in range(12):
                shot.measure(flat(170))
            for change in range(1,61):
                bgr = flat(170)
                bgr[:,:,channel] += change
                result = pp.transform(bgr,*shot.measure(bgr))
                self.assertLessEqual(int(bgr.max())-int(result.max()),10)
                if change >= 40:
                    np.testing.assert_array_equal(result,bgr)
            self.assertEqual(shot.cuts,0)
            self.assertEqual(shot.light_guard,40)

    def test_selected_parent_persists_across_partial_reference_and_cut(self):
        rng = np.random.default_rng(153)
        base = rng.integers(88,163,(96,96,3),dtype='uint8')
        whole = pp.Shot()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'current.npz'
            split = pp.Shot()
            for i in range(250):
                if i in (8,80,147,202):
                    split.save(path)
                    split = pp.Shot(path)
                frame = base + (i//30 if i<200 else 80)
                np.testing.assert_array_equal(pp.transform(frame,*whole.measure(frame)),
                                              pp.transform(frame,*split.measure(frame)))
                self.assertEqual(whole.count,split.count)
            self.assertEqual(whole.cuts,1)
            self.assertEqual(split.count,50)

    def test_v1_parent(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'old.npz'
            np.savez(path,count=960,previous=flat(120)[:48,:48],
                     reference=np.array([[120.]*3,[0.]*3]))
            shot = pp.Shot(path)
            self.assertAlmostEqual(shot.measure(flat(120))[1],.2)
            self.assertEqual(shot.count,961)

    def test_routes(self):
        tail = LIVE/'runtime/x/0001.tail.png'
        payload = {'_handoff':'latent'}
        with patch.dict(os.environ, {}, clear=True):
            self.assertTrue(pp.enabled())
            self.assertIsNone(pp.paths(payload,tail)[0])
            parent = LIVE/'handoff-cache/y/0002.tail.safetensors'
            payload['_context'] = str(parent)
            self.assertEqual(pp.paths(payload,tail), (parent.with_suffix('.soft.npz'),
                             LIVE/'handoff-cache/x/0001.tail.soft.npz'))
            os.environ['H3_POSTPROCESS'] = '0'
            self.assertIsNone(pp.paths(payload, tail))
            pp.start()
            self.assertIsNone(pp._worker)


class WaitForPlan(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.flow = playout.Playout()
        self.flow.version = 41
        self.flow.ready.append(('current',time.monotonic()+6.15))
        self.flow.on_input(7)
        self.s = SimpleNamespace(revision=7,playout=self.flow,closed=False)
        for ctx in (patch.object(idle,'log'),patch.dict(os.environ,H3_POSTPROCESS='1')):
            ctx.start()
            self.addCleanup(ctx.stop)

    async def test_no_hold_when_disabled_unrelated_or_needed(self):
        for kind,token in [('image','current'),('latent','other')]:
            self.assertFalse(await idle.wait_for_reply_plan(self.s,self.flow,token,kind))
        with patch.dict(os.environ,H3_POSTPROCESS='0'):
            self.assertFalse(await idle.wait_for_reply_plan(self.s,self.flow,'current','latent'))
        self.flow.confirm('current',5.5)
        self.assertFalse(await idle.wait_for_reply_plan(self.s,self.flow,'current','latent'))
        idle.log.assert_not_called()

    async def test_plan_returns_before_spare_time_runs_out(self):
        task = asyncio.create_task(idle.wait_for_reply_plan(self.s,self.flow,'current','latent'))
        await asyncio.sleep(.01)
        self.assertFalse(task.done())
        self.flow.planning = None
        self.assertTrue(await asyncio.wait_for(task,.25))
        idle.log.assert_called_once()

    async def test_bounded_by_long_reply_budget(self):
        self.flow.confirm('current',5.76)
        self.assertTrue(await asyncio.wait_for(
            idle.wait_for_reply_plan(self.s,self.flow,'current','latent'),.3))
        self.assertLessEqual(self.flow.ready[-1][1]-time.monotonic(),5.681)
        self.assertEqual(self.flow.planning,7)

    async def test_hangup_unblocks(self):
        task = asyncio.create_task(idle.wait_for_reply_plan(self.s,self.flow,'current','latent'))
        await asyncio.sleep(.01)
        self.s.closed = True
        self.assertTrue(await asyncio.wait_for(task,.25))


if __name__=='__main__':
    unittest.main()

