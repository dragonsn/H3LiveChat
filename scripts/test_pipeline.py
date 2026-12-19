import asyncio,unittest,tempfile,threading
from pathlib import Path
from unittest.mock import patch
from app import conversation
from app.profiling import Trace
from app import pipeline,media,storage,timeline

class S:
    revision=1;cid='einstein';prompt='';history=[];direction_state=[];direction_turn=[]
    def __init__(self):self.events=[]
    def emit(self,event,**kw):self.events.append({'event':event,**kw})

# Unified model contract tests live in test_unified_contract.py.

class PipelineSlots(unittest.IsolatedAsyncioTestCase):
    async def test_depth_two_waits_for_played_ack(self):
        s=S();s.pipeline_error=None;s.pipeline_outstanding={1,2};s.pipeline_signal=asyncio.Event();s.closed=False
        task=asyncio.create_task(pipeline.reserve(s,1));await asyncio.sleep(.03)
        self.assertFalse(task.done())
        s.pipeline_outstanding.remove(1);s.pipeline_signal.set()
        self.assertTrue(await asyncio.wait_for(task,.3))

    async def test_supersession_unblocks_full_pipeline(self):
        s=S();s.pipeline_error=None;s.pipeline_outstanding={1,2};s.pipeline_signal=asyncio.Event();s.closed=False
        task=asyncio.create_task(pipeline.reserve(s,1));await asyncio.sleep(.01)
        s.revision=2;s.pipeline_signal.set()
        self.assertFalse(await asyncio.wait_for(task,.3))

    async def test_publication_failure_unblocks_reservation(self):
        s=S();s.pipeline_error=None;s.pipeline_outstanding={1,2};s.pipeline_signal=asyncio.Event();s.closed=False
        task=asyncio.create_task(pipeline.reserve(s,1));await asyncio.sleep(.01)
        s.pipeline_error=ValueError('publish failed');s.pipeline_signal.set()
        with self.assertRaises(ValueError):await asyncio.wait_for(task,.3)

class AtomicPublication(unittest.TestCase):
    def test_final_name_never_exposes_partial_file(self):
        with tempfile.TemporaryDirectory(dir='runtime') as d:
            final=Path(d)/'segment.mp4';final.write_bytes(b'old-complete')
            def render(src,temp):
                temp.write_bytes(b'partial')
                self.assertEqual(final.read_bytes(),b'old-complete')
                temp.write_bytes(b'new-complete');return {'ok':True}
            with patch.object(media,'_publish_video',render):media.publish_video('unused',final)
            self.assertEqual(final.read_bytes(),b'new-complete')
            self.assertEqual(list(Path(d).iterdir()),[final])

    def test_failed_transcode_preserves_previous_file(self):
        with tempfile.TemporaryDirectory(dir='runtime') as d:
            final=Path(d)/'segment.mp4';final.write_bytes(b'old')
            def fail(src,temp):temp.write_bytes(b'partial');raise ValueError('encoder failed')
            with patch.object(media,'_publish_video',fail):
                with self.assertRaises(ValueError):media.publish_video('unused',final)
            self.assertEqual(final.read_bytes(),b'old');self.assertEqual(list(Path(d).iterdir()),[final])
if __name__=='__main__':unittest.main()
