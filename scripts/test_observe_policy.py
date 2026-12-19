import asyncio,json,unittest,time
from unittest.mock import patch,AsyncMock
from app import server,native_worker
from app.gpu_guard import pressure

class ObservePolicy(unittest.IsolatedAsyncioTestCase):
    async def run_worker(self,empty=False):
        s=server.Session('einstein','');s.request_at=server.stamp();s.done=True
        (s.directory/'TEST_FIXTURE').write_text('Mock media; exclude from acceptance statistics')
        sentence='今天阳光很好，我们一起去公园走走，看看花朵。'
        s.texts.append((s.revision,sentence*3));rendered=[];ordered=[];s.step_counts=[]
        original=s.emit
        def emit(kind,**data):
            ordered.append(kind);original(kind,**data)
            if kind=='segment':
                s.pending.pop(data['sequence'],None);s.pipeline_outstanding.discard(data['sequence']);s.pipeline_signal.set()
            if kind=='error' or kind=='segment' and data['sequence']==3:s.closed=True
        s.emit=emit
        async def render(tela,payload,out,on_health=None,**kwargs):
            ordered.append('render');s.step_counts.append(payload['steps']);rendered.append(payload['frames']);out.write_bytes(b'fixture')
            return {'http_wall_s':.01,'job':{'tela':{}},'health_before':{'vram_free_mb':4000,'residency':{}},'health_after':{},'timing':{},'queue_observation':{'samples':[{'status':'in_progress','epoch':time.time()},{'status':'completed','epoch':time.time()}]}}
        with patch.object(native_worker.guard,'ensure',AsyncMock(return_value={'mode':'gpu'})), \
             patch.object(native_worker.media,'render',render), \
             patch.object(native_worker.media,'publish_video',side_effect=lambda src,dst,*args:(dst.write_bytes(b'fixture'),{'native_frames':107})[1]), \
             patch.object(native_worker.idle,'tail',side_effect=lambda src,dst:time.sleep(.02)), \
             patch.object(native_worker.native_asr,'read_audio',AsyncMock(return_value={'audio_empty':empty,'audio_onset_s':.1})), \
             patch.object(native_worker.native_asr,'verify',AsyncMock(return_value={'exact':False,'recognized':'wrong'})), \
             patch.object(native_worker,'inspect_native',return_value={'reasons':['abrupt frame change'],'frame_diff_peak':.5144}):
            await asyncio.wait_for(native_worker.worker(s),3)
            await asyncio.gather(*list(s.diagnostic_tasks))
        return s,rendered,ordered
    async def test_bad_metrics_and_asr_do_not_block_or_retry(self):
        s,rendered,ordered=await self.run_worker()
        self.assertEqual(rendered,[native_worker.latent.head_frames(),124,124])
        # Publication is intentionally not a dependency of the next render.
        self.assertEqual(sum(e['event']=='segment' for e in s.events),3)
        self.assertEqual([e['hold_visual'] for e in s.events if e['event']=='segment'],[True,True,False])
        self.assertFalse(any(e['event']=='quality_retry' for e in s.events))
        q=json.loads((s.directory/'0001.quality.json').read_text('utf-8'))[0]
        self.assertFalse(q['quality']['blocking']);self.assertFalse(q['asr']['exact'])
        (s.directory/'TEST_FIXTURE').write_text('Mock media; exclude from acceptance statistics')
    async def test_short_head_does_not_shorten_continuations(self):
        for count,steps in ((100,3),(124,4)):
            with patch.dict('os.environ',H3_HEAD_FRAMES=str(count),H3_DIALOGUE_STEPS='3'):
                s,frames,_=await self.run_worker()
                self.assertEqual(frames,[count,124,124])
                self.assertEqual(s.step_counts,[steps,4,4])

    async def test_empty_audio_blocks_without_retry(self):
        s,rendered,_=await self.run_worker(empty=True)
        self.assertEqual(rendered,[native_worker.latent.head_frames()]);self.assertFalse(any(e['event']=='segment' for e in s.events))
        self.assertTrue(any(e['event']=='error' and e['stage']=='audio_empty' for e in s.events))
        (s.directory/'TEST_FIXTURE').write_text('Mock media; exclude from acceptance statistics')
    def test_pressure_boundary(self):
        self.assertIsNone(pressure({'tela_free_mb':2200,'driver_free_mb':2400}))
        self.assertTrue(pressure({'tela_free_mb':1800,'driver_free_mb':2400}))
        self.assertTrue(pressure({'tela_free_mb':4000,'degraded_reason':'host_ram_insufficient'}))

if __name__=='__main__':unittest.main()
