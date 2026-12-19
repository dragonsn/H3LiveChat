import asyncio,json,tempfile,time,unittest
from pathlib import Path
from unittest.mock import AsyncMock,patch
import numpy as np
from app import server,media,native_worker
from app.gpu_guard import pressure

class Contracts(unittest.IsolatedAsyncioTestCase):
    async def run_observe(self,empty=False):
        with tempfile.TemporaryDirectory(dir=server.RUN) as temp:
            with patch.object(server,'RUN',Path(temp)):
                s=server.Session('einstein','');s.request_at=time.time();s.texts.append((0,'你好。'))
                original=s.emit
                def emit(kind,**kw):
                    original(kind,**kw)
                    if kind in ('segment','error'):s.closed=True
                s.emit=emit
                async def render(tela,payload,out,*a,**kw):
                    out.write_bytes(b'test-file')
                    return {'http_wall_s':.01,'job':{'tela':{}},'health_before':{'vram_free_mb':3000,'residency':{}},'health_after':{},'timing':{}}
                prepared={'samples':np.ones(16000,dtype=np.float32),'started':time.perf_counter(),'extracted':time.perf_counter(),'audio_empty':empty,'audio_onset_s':0}
                fake=AsyncMock(side_effect=render)
                with patch.object(media,'render',fake),patch.object(native_worker.guard,'ensure',AsyncMock(return_value={'mode':'gpu'})),\
                     patch.object(native_worker.native_asr,'read_audio',AsyncMock(return_value=prepared)),\
                     patch.object(native_worker.native_asr,'verify',AsyncMock(return_value={'exact':False,'expected':'你好。','recognized':'再见'})),\
                     patch.object(native_worker,'inspect_native',return_value={'frame_diff_peak':.5144,'reasons':['abrupt frame change']}):
                    await asyncio.wait_for(native_worker.worker(s),3)
                    await asyncio.gather(*s.diagnostic_tasks)
                self.assertEqual(fake.await_count,1)
                self.assertFalse(any(e['event']=='quality_retry' for e in s.events))
                kinds=[e['event'] for e in s.events]
                if empty:self.assertNotIn('segment',kinds);self.assertIn('error',kinds)
                else:
                    self.assertLess(kinds.index('segment'),kinds.index('quality_diagnostic'))
                    d=next(e for e in s.events if e['event']=='quality_diagnostic')
                    self.assertFalse(d['blocking']);self.assertTrue(d['quality']['accepted']);self.assertFalse(d['asr']['exact'])
    async def test_bad_quality_is_observation_only(self):await self.run_observe()
    async def test_empty_audio_blocks_without_retry(self):await self.run_observe(True)
    async def test_timeout_is_bounded(self):
        async def slow(*a,**k):await asyncio.sleep(10)
        with patch.object(media,'_render',slow):
            with self.assertRaisesRegex(TimeoutError,'放弃等待'):await media.render('',{},Path('unused'),timeout_s=.02)
    def test_head_first(self):
        self.assertEqual(native_worker.batches(['a','b','c']),[['a'],['b','c']])
    def test_pressure(self):
        self.assertIsNotNone(pressure({'tela_free_mb':1800,'driver_free_mb':3000}))
        self.assertIsNotNone(pressure({'degraded_reason':'host_ram_insufficient'}))
        self.assertIsNone(pressure({'tela_free_mb':2300,'driver_free_mb':2600}))
    async def test_stale_request_not_submitted(self):
        with self.assertRaises(media.Superseded):await media.render('http://127.0.0.1:8766',{},Path('unused'),cancelled=lambda:True)

if __name__=='__main__':unittest.main()
