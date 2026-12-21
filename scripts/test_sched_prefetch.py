"""Offline scheduler regressions. Synthetic adult, no engine or live session."""
import asyncio
from contextlib import ExitStack
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
import httpx
import numpy as np
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import dialogue, director, engine, handoff, idle, lifecycle, media, native_worker
from app import pipeline, refresh, server, timeline, worldcam


def tensor(value):
    x = np.full((24, 7, 40, 24), value, '<f4')
    header = json.dumps(dict(video=dict(dtype='F32', shape=x.shape, data_offsets=[0, x.nbytes]))).encode()
    return len(header).to_bytes(8, 'little') + header + x.tobytes()


def mission(fields):
    return dict(dialogue.continuation(fields), cutscene=True, action_mode='once',
                action='The lead walks.', camera=worldcam.movement(fields, 'Track right.'),
                sound='Quiet steps.', language='en')


class Boundaries(unittest.TestCase):
    def test_motion_vs_cut(self):
        fields = dict(world='Bridge', camera_mode='Side scrolling', identity='Lin')
        shot = mission(fields)
        self.assertTrue(pipeline.same_shot(shot, shot | dict(action='The lead waves.')))
        for change in (dict(camera='Cut to a different view.'), dict(changed=True),
                       dict(edits={'pose':'Standing'}), dict(reset=True), dict(language='zh'),
                       dict(vocal='sing'), dict(conflicts_active=True), dict(cutscene=False),
                       dict(fields=fields | dict(identity='Another adult')),
                       dict(fields=fields | dict(camera_mode='Chase'))):
            self.assertFalse(pipeline.same_shot(shot, shot | change), change)


class Schedule(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.real_render = media.render
        ctx = ExitStack()
        self.addCleanup(ctx.close)
        root = self.root = Path(ctx.enter_context(tempfile.TemporaryDirectory()))
        run = root/'runtime'
        cache = run/'einstein-idle'
        cache.mkdir(parents=True)
        ctx.enter_context(patch.dict(os.environ, H3_HANDOFF='latent', H3_PUBLISH_OVERLAP='1',
                                     H3_POSTPROCESS='0', H3_PREFIX_REFRESH='pulse', H3_SPLIT_HISTORY='1',
                                     H3_EARLY_TAIL='1'))
        self.lock = asyncio.Lock()
        self.log = []
        for module, name, value in [
            (director,'ROOT',root),(server,'ROOT',root),(server,'RUN',run),(server,'gpu_lock',self.lock),
            (idle,'ROOT',root),(idle,'CACHE',cache),(idle,'epoch',0),(idle,'active',False),
            (idle,'log',lambda name,**kw:self.log.append(name)),(idle,'render_ahead',None),
            (idle,'api_idle_runner',None),(idle,'tail',lambda src,dst:dst.write_bytes(b'png')),
            (idle.guard,'ensure',AsyncMock(return_value={})),(native_worker,'record_diagnostics',AsyncMock()),
            (engine,'CONF',run/'engine.json'),(engine,'resolution',(384,640)),(lifecycle,'LOCAL',False),
            (handoff,'__file__',str(root/'app/handoff.py')),(refresh,'__file__',str(root/'app/refresh.py')),
            (timeline,'emit',lambda *a,**kw:None),(timeline,'append',lambda *a:None),
            (media,'render',self.render),(pipeline,'publish',self.publish),(media,'publish_video',self.video)]:
            ctx.enter_context(patch.object(module,name,value))
        guest = director.guest_profile(dict(name='Lin', identity='A fictional adult aged 32',
                                            persona='Guide', visual='Blue jacket'))
        self.s = s = server.Session(guest['id'],'')
        self.sessions = {s.id:s}
        idle.install(FastAPI(),server.get_session,server.character,self.sessions,self.lock,'http://tela.test')
        self.fields = fields = director.initial_fields(guest)
        self.first = first = s.directory/'0000.tail.png'
        first.write_bytes(b'png')
        handoff.save(first,'latent',None,dict(tail_bytes=tensor(0)),engine.size())
        s.shot_record = director.commit(s,0,s.cid,fields,first,guest)
        s.playout.version = 1
        s.anchor = {'enabled':False}
        s.directed_parts = [dict(text='Hello.',shot=dict(dialogue.continuation(fields),language='en'))]
        s.texts.append((s.revision,'test'))
        self.calls = []
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.case = ''

        self.addAsyncCleanup(self.shutdown)

    async def shutdown(self):
        self.s.closed = True
        tasks = list(self.s.background_tasks)
        for t in tasks:t.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        self.assertFalse(self.lock.locked())
        self.assertFalse(list((self.root/'handoff-cache').glob('idle-*')))

    async def render(self,url,p,out,*args,**kw):
        index = len(self.calls)
        self.calls.append((p['frames'],kw.get('early',False),p.get('_digest')))
        if index:
            self.started.set()
            if self.case == 'http':
                return await self.real_render(url,p,out,*args,**kw)
            if self.case in ('idle_failure','chain') and index==1:
                await self.release.wait()
            if self.case=='speech_failure' or (index==2 and self.case=='idle_failure'):
                await asyncio.sleep(5)
        out.write_bytes(b'raw')
        return dict(tail_bytes=tensor(index+1),job=dict(id=str(index),tela={}),http_wall_s=.1,
                    health_before={},health_after={},queue_observation=dict(samples=[dict(epoch=time.time(),status='completed')]))

    async def publish(self,s,trace,seq,revision,out,final,**kw):
        if seq==1:
            await asyncio.wait_for(self.started.wait(),1)
            if self.case=='speech_failure':raise pipeline.EmptyAudio('empty')
            if self.case=='revision':s.new_revision(s.cid,'')
            if self.case=='changed_request':s.debug={'steps':8}
            self.assertFalse(s.playout.ready)
        final.write_bytes(b'clip')
        return dict(audio_onset_s=.1)

    def video(self,src,dst,**kw):
        if self.case=='idle_failure':
            until=time.monotonic()+1
            while len(self.calls)<3 and time.monotonic()<until:time.sleep(.005)
            raise ValueError('failed idle publication')
        dst.write_bytes(b'clip')
        return {}

    async def execute(self):
        s = self.s
        task = asyncio.create_task(native_worker.worker(s))
        try:
            async with asyncio.timeout(3):
                while s.texts or s.active_render:
                    if task.done():await task
                    await asyncio.sleep(.005)
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
        return [e for e in s.events if e['event']=='segment']

    async def test_low_lead_and_parent_order(self):
        self.case='chain'
        self.assertEqual(len(await self.execute()),1)
        flow=self.s.playout
        task=flow.pending
        flow.deadline=time.monotonic()
        self.release.set()
        first=await task
        second=await flow.pending
        self.assertEqual([x[0] for x in self.calls],[124,90,107])
        self.assertEqual([x[2] for x in self.calls],[refresh.digest(tensor(i)) for i in range(3)])
        self.assertEqual((first['parent'],second['parent']),('speech:1',first['id']))
        self.assertEqual([x[0] for x in flow.ready],[first['id'],second['id']])
        self.assertNotIn('_successor',first)

    async def test_covered_lead(self):
        self.assertEqual(len(await self.execute()),1)
        self.assertEqual((await self.s.playout.pending)['frames'],68)
        self.assertEqual(len(self.calls),2)

    async def test_changed_request(self):
        self.case='changed_request'
        self.assertEqual(len(await self.execute()),1)
        self.assertEqual((await self.s.playout.pending).status_code,204)
        self.assertFalse(self.s.playout.ready)

    async def test_speech_failure(self):
        self.case='speech_failure'
        self.assertFalse(await self.execute())
        self.assertEqual(len(self.calls),2)
        self.assertEqual(director.load(self.s)['version'],1)
        self.assertFalse(self.s.playout.warm)
        self.assertIn('idle_yielded',self.log)

    async def test_fast_child_then_revision(self):
        self.case='revision'
        self.assertFalse(await self.execute())
        self.assertFalse(list(idle.CACHE.rglob('*.json')))
        self.assertEqual(director.load(self.s)['version'],1)

    async def test_foreground_arrives(self):
        self.sessions['other'] = type('Foreground', (), dict(closed=False,active_render=True))()
        # The busy check must return before creating files or taking the GPU.
        s=self.s
        s.texts.clear()
        child=idle.prefetch(s,dict(s.shot_record,version=2),'speech:1',self.first,
                            dict(_handoff='latent'),dict(tail_bytes=tensor(1)),4,speech=True)
        self.assertIsNone(await child.task)
        await child.discard()
        self.assertFalse(self.calls)
        self.assertIn('idle_yielded',self.log)

    async def test_idle_failure(self):
        self.case='idle_failure'
        self.assertEqual(len(await self.execute()),1)
        flow=self.s.playout
        flow.deadline=time.monotonic()
        self.release.set()
        self.assertEqual((await flow.pending).status_code,204)
        self.assertEqual(len(self.calls),3)
        self.assertFalse(flow.ready)
        self.assertIn('idle_yielded',self.log)

    async def test_yield_deletes_only_own_job(self):
        self.case='http'
        posted=asyncio.Event()
        deleted=[]
        def handler(req):
            if req.url.path=='/health':return httpx.Response(200,json={'ready':True})
            if req.method=='DELETE':deleted.append(req.url.path)
            if req.method=='POST':posted.set()
            return httpx.Response(200,json=dict(status='in_progress',id='candidate'))
        client=httpx.AsyncClient
        with patch.object(httpx,'AsyncClient',lambda **kw:client(transport=httpx.MockTransport(handler))):
            self.assertEqual(len(await self.execute()),1)
            await asyncio.wait_for(posted.wait(),1)
            idle.interrupt('browser_input')
            self.assertEqual((await asyncio.wait_for(self.s.playout.pending,1)).status_code,204)
        self.assertEqual(deleted,['/v1/videos/candidate'])
        self.assertIn('idle_yielded',self.log)
        self.assertFalse(self.s.playout.ready)

    async def test_wait_for_dependencies(self):
        s=self.s
        def attempt(**overrides):
            p=dict(_handoff='latent',**overrides)
            return idle.prefetch(s,s.shot_record,'speech:1',self.first,p,dict(tail_bytes=tensor(0)),4,speech=True)
        s.shot_record['version']=2
        self.assertIsNone(attempt(_anchor={'reference':None}))
        self.assertIsNone(attempt(_refresh={'n':7}))
        s.redraw_pending='manual'
        self.assertIsNone(attempt())
        s.redraw_pending=None
        s.shot_record['fields']['framing']='Locked portrait.'
        self.assertIsNone(attempt())

    async def test_world_cut_stops_one_boundary(self):
        s=self.s
        s.playout.version=None
        fields=dict(self.fields,world='Bridge',world_rules='Gravity',world_return={},camera_mode='Side scrolling',style='Watercolor',scene='Bridge')
        a=mission(fields)
        b=mission(dict(fields,scene='Park')) | dict(changed=True,edits={'scene':'Park'})
        s.directed_parts=[dict(text='Hello.',shot=x) for x in (a,a,b,mission(b['fields']))]
        events=await self.execute()
        self.assertEqual([e['prefetched'] for e in events],[False,True,False,True])
        self.assertEqual([c[1] for c in self.calls],[True,False,True,False])
        self.assertIsNone(self.calls[2][2])
        decisions=[e['blocked'] for e in s.events if e['event']=='prefetch_decision']
        self.assertIn('changed',decisions[1])


if __name__=='__main__':unittest.main()
