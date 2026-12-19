"""Offline release regressions. No live sessions, network or GPU."""
import asyncio
from contextlib import ExitStack
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

LIVE = Path(os.environ.get('H3_TEST_RELEASE',Path(__file__).resolve().parents[1]/'releases/latent-20261214-live'))
sys.path.insert(0,str(LIVE))
from app import director, dialogue, engine, handoff, idle, latent, media, native_worker, pipeline, playout, server, timeline


class Settings(unittest.TestCase):
    def test_spark_is_startup_only(self):
        cfg=dict(engine.DEFAULTS,spark='off',spark_topk=.15)
        args=engine.args(cfg)
        self.assertEqual(args[args.index('--spark-min-rows')+1],'4096')
        expected={k:cfg[k] for k in engine.SPARK_KEYS}
        with patch.object(engine,'active_spark',expected):
            self.assertEqual(engine.validate_debug(dict(spark='on',spark_topk=.1,steps=8)),dict(steps=8))
            self.assertEqual(engine.resolve_spark(dict(spark='on',spark_warmup=0)),expected)
            next_cfg=dict(cfg,spark='on')
            running=engine.generation_status(True,next_cfg)['spark']
            self.assertEqual(running,dict(source='startup',values=expected,pending=True))
            self.assertEqual(engine.generation_status(False,next_cfg)['spark']['values']['spark'],'on')

    def test_legacy_settings_preserved(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(engine,'CONF',Path(tmp)/'engine.json'):
            legacy=dict(spark='off',spark_min_rows=1,spark_topk=.1,spark_warmup=0)
            engine.CONF.write_text(json.dumps(dict(debug=dict(legacy,steps=8))))
            cfg=engine.save(dict(debug=dict(spark='on')))
            self.assertEqual(cfg['debug'],dict(legacy,steps=8))
            cfg=engine.save(dict(debug=dict(steps='6',spark='on')))
            self.assertEqual(engine.load()['debug'],dict(legacy,steps=6))
            self.assertEqual(engine.public_config(cfg)['debug'],dict(steps=6))
            self.assertEqual(engine.save(dict(debug={}))['debug'],legacy)

    def test_steps_each_path(self):
        cast=director.CATALOG['einstein']
        record=dict(fields=director.initial_fields(cast))
        silent=dialogue.continuation(dict(active_action_silent=True))
        old=dict(H3_STEPS='4',H3_DIALOGUE_STEPS='3',H3_CONTINUATION_STEPS='3')
        with patch.dict(os.environ,old), patch.object(engine,'active_steps',7):
            for debug,expected in [({},7),({'steps':8,'spark':'off'},8),({'steps':'1'},1)]:
                for req in (latent.request(['Hi'],None,debug=debug),
                            latent.request([''],None,directions=[silent],debug=debug),
                            idle.idle_request(record,cast,'tail.png','breathe',debug=debug)[2],
                            idle.idle_request(dict(record,tail='yes'),cast,'tail.png',None,debug=debug)[2]):
                    self.assertEqual(req['steps'],expected)
                    self.assertEqual({k:req[k] for k in engine.SPARK_KEYS},engine.active_spark)

    def test_budget(self):
        check=playout.wait_policy
        self.assertEqual(check(2,4.55,True,3,.45),('too_late',0))
        self.assertEqual(check(2,4.55,False,1,.45),('unavailable',0))
        self.assertEqual(check(6,4.55,True,1,.45),('covered',0))
        self.assertEqual(check(2,4.55,True,2.2,.45),('bridge',2.1))
        self.assertEqual(check(5,5.68,True,None,0),('bridge',3.85))

    def test_shot_boundary(self):
        a=dialogue.continuation({})
        self.assertTrue(pipeline.same_shot(a,a))
        for change in [dict(camera='Zoom'),dict(action='Walk'),dict(reset=True),
                       dict(changed=True),dict(fields={'hat':'new'}),dict(vocal='sing')]:
            self.assertFalse(pipeline.same_shot(a,a|change))

    def test_estimate_by_layout(self):
        p=playout.Playout()
        key=('384x640',90,4,'on')
        p.candidate=(key,10.,True)
        eta,slack,available=p.estimate(11.)
        self.assertAlmostEqual(eta,3.78)
        self.assertEqual((slack,available),(1.1,True))
        p.samples[key]=[4.,4.2,15.]
        p.samples[('384x640',90,4,'off')]=[8.,9.]
        eta,slack,available=p.estimate(11.)
        self.assertAlmostEqual(eta,3.2)
        self.assertEqual((slack,available),(.45,True))
        p.candidate=(('384x640',90,3,'on'),10.,False)
        self.assertEqual(p.estimate(11.),(None,0.,False))


class Worker(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        ctx=ExitStack()
        self.addCleanup(ctx.close)
        root=Path(ctx.enter_context(tempfile.TemporaryDirectory()))
        (root/'runtime').mkdir()
        self.root=root
        def replace(module,key,value):
            ctx.enter_context(patch.object(module,key,value))
        for m in (director,server):
            replace(m,'ROOT',root)
        replace(server,'RUN',root/'runtime')
        replace(handoff,'__file__',str(root/'app/handoff.py'))
        replace(timeline,'emit',lambda *a,**kw:None)
        replace(timeline,'append',lambda *a,**kw:None)
        replace(native_worker,'record_diagnostics',AsyncMock())
        replace(native_worker.guard,'ensure',AsyncMock(return_value={}))
        replace(native_worker.idle,'tail',lambda src,dst:dst.write_bytes(b'image'))
        replace(engine,'resolution',(320,512))
        ctx.enter_context(patch.dict(os.environ,H3_HANDOFF='latent',H3_PUBLISH_OVERLAP='1',H3_POSTPROCESS='1'))
        guest=director.guest_profile(dict(name='Lan',identity='A fictional adult host',visual='Blue jacket',persona='A host'))
        s=self.s=server.Session(guest['id'],'')
        s.anchor={'enabled':True,'strength':.25}
        s.debug={'steps':8,'spark':'off'}
        fields=director.initial_fields(guest)
        s.shot_record=dict(version=0,preset=s.cid,fields=fields,guest=guest)
        s.directed_parts=[dict(text=t,shot=dialogue.continuation(fields)) for t in ('你好。','明天见。','好的。')]
        s.texts.append((s.revision,'start'))
        self.calls=[]
        self.fail=''
        self.child=asyncio.Event()
        self.aborted=asyncio.Event()
        self.ref=[[0,1]]*24
        replace(media,'render',self.render)
        replace(pipeline,'publish',self.publish)

    async def render(self,url,payload,out,*a,**kw):
        i=len(self.calls)+1
        self.calls.append(i)
        wire=payload.copy()
        handoff.prepare(wire)
        self.assertFalse(any(k.startswith('_') for k in wire))
        self.assertEqual(wire['spark_min_rows'],engine.active_spark['spark_min_rows'])
        self.assertEqual(wire['spark'],engine.active_spark['spark'])
        self.assertEqual(wire['steps'],8)
        if i==2:
            self.child.set()
            if self.fail in ('empty','revision','commit','cancel'):
                try:await asyncio.sleep(4)
                finally:self.aborted.set()
            if self.fail=='child':raise RuntimeError('child')
        if i>1 and 'canvas' in wire:
            self.assertEqual(payload['_anchor']['reference'],self.ref)
        out.write_bytes(b'raw')
        n=24*7*32*20*4
        header=json.dumps(dict(video=dict(dtype='F32',shape=[24,7,32,20],data_offsets=[0,n]))).encode()
        now=time.time()
        res=dict(tail_bytes=struct.pack('<Q',len(header))+header+bytes(n),job={'tela':{}},
                 http_wall_s=.1,health_before={},health_after={},
                 queue_observation=dict(samples=[dict(status='completed',epoch=now)]))
        if i==1:res['anchor_reference']=self.ref
        return res

    async def publish(self,s,trace,seq,revision,out,final,**kw):
        final.write_bytes(b'published')
        dest=kw['post'][1]
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(b'soft')
        if seq==1 and self.fail in ('empty','revision','commit','cancel','fast_child'):
            await asyncio.wait_for(self.child.wait(),1)
            self.assertFalse((s.directory/'0001.mp4').exists())
            self.assertFalse(s.anchor_refs)
            if self.fail=='revision':s.new_revision(s.cid,'')
            if self.fail in ('empty','fast_child'):raise pipeline.EmptyAudio('empty')
            if self.fail=='cancel':await asyncio.sleep(.05)
        return dict(audio_onset_s=.01)

    async def execute(self):
        task=asyncio.create_task(native_worker.worker(self.s))
        try:
            if self.fail=='cancel':
                await asyncio.wait_for(self.child.wait(),1)
                self.s.closed=True
            else:
                async with asyncio.timeout(2):
                    while self.s.texts or self.s.active_render:
                        await asyncio.sleep(.01)
                        if task.done():await task
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
        self.assertFalse(list((self.root/'handoff-cache').glob('render-*')))
        return [e for e in self.s.events if e['event']=='segment']

    async def test_order_once(self):
        events=await self.execute()
        self.assertEqual([e['sequence'] for e in events],[1,2,3],self.s.events[-1:])
        self.assertEqual([e['prefetched'] for e in events],[False,True,True])
        self.assertEqual(self.calls,[1,2,3])
        self.assertEqual(director.load(self.s)['version'],3)
        self.assertEqual(len(self.s.anchor_refs),3)

    async def test_serial_switch(self):
        with patch.dict(os.environ,H3_PUBLISH_OVERLAP='0'):
            events=await self.execute()
        self.assertEqual([e['prefetched'] for e in events],[False]*3)

    async def test_mixed_camera_and_speech(self):
        self.s.directed_parts[1]['shot']['camera']='Pan left.'
        events=await self.execute()
        self.assertEqual(self.calls,[1,2,3])
        self.assertEqual([e['prefetched'] for e in events],[False,False,True])

    async def test_stale_idle_branch(self):
        s=self.s
        p=s.playout
        p.version=1
        p.ready.append(('correct',time.monotonic()+2.))
        async def generate(*args,**kw):
            await asyncio.sleep(5)
        task=p.launch(s,dict(version=1,lead=2.,parent='other'),generate)
        try:
            with patch.dict(os.environ,H3_IDLE_ETA='1'):
                result=dict(record=dict(version=1),parts=s.directed_parts)
                anchor=await asyncio.wait_for(p.reserve(s,result),.5)
            self.assertEqual(anchor,'correct')
            self.assertEqual(s.events[-1]['decision'],'unavailable')
            self.assertIs(p.preempt,task)
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)

    async def test_version_conflict_before_commit(self):
        original=director.load
        def newer(s):
            record=original(s)
            return record | {'version':2} if self.child.is_set() else record
        self.fail='empty'
        async def publish(*args,**kwargs):
            await asyncio.wait_for(self.child.wait(),1)
            return dict(audio_onset_s=.01)
        with patch.object(director,'load',newer),patch.object(pipeline,'publish',publish):
            self.assertFalse(await self.execute())
        self.assertEqual(self.calls,[1,2])
        self.assertTrue(self.aborted.is_set())
        self.assertFalse(self.s.anchor_refs or self.s.pending)
        self.assertFalse(list(self.s.directory.glob('000*')))
        self.assertFalse(any(f.is_file() for f in (self.root/'handoff-cache').rglob('*')))
        self.assertTrue(any(e.get('stage')=='superseded' for e in self.s.events))

    async def test_staging_unavailable(self):
        with patch.object(native_worker.tempfile,'TemporaryDirectory',side_effect=OSError('unavailable')):
            events=await self.execute()
        self.assertEqual([e['prefetched'] for e in events],[False]*3)
        self.assertEqual(self.calls,[1,2,3])

    async def test_legacy_message_cannot_override_startup(self):
        body=server.Message(text='hello',spark='on',spark_warmup=0.)
        self.assertFalse(hasattr(body,'spark'))
        with patch.object(server,'get_session',return_value=self.s), patch.object(server,'reply',AsyncMock()), \
                patch.object(server.idle,'set_anchor',AsyncMock()), patch.object(server.idle,'interrupt'):
            await server.message(self.s.id,body)
            await self.s.reply_task
            self.assertFalse(hasattr(self.s,'turn_spark'))
            self.assertEqual(self.s.debug['steps'],8)
            await server.message(self.s.id,server.Message(text='again'))
            await self.s.reply_task
            self.assertFalse(hasattr(self.s,'turn_spark'))

    async def test_sse_direction_redaction(self):
        from types import SimpleNamespace
        self.s.closed=True
        self.s.events=[dict(event='direction',intent='camera',revision=1,at=1.,calls=['private'])]
        with patch.object(server,'get_session',return_value=self.s):
            response=await server.events('test',SimpleNamespace(headers={},is_disconnected=AsyncMock(return_value=False)))
            data=[x async for x in response.body_iterator if 'data: ' in x]
        self.assertEqual(len(data),1)
        self.assertEqual(json.loads(data[0].split('data: ')[1]),dict(event='direction',revision=1,at=1.,intent='camera'))

    async def rollback(self,reason):
        self.fail=reason
        self.assertFalse(await self.execute())
        self.assertEqual(self.calls,[1,2])
        self.assertFalse(self.s.anchor_refs or self.s.pending)
        self.assertFalse(list(self.s.directory.glob('000*')))
        self.assertFalse(any(f.is_file() for f in (self.root/'handoff-cache').rglob('*')))
        self.assertEqual(director.load(self.s)['version'],0)
        self.assertFalse(any(e['event']=='reply_delta' for e in self.s.events))
        if reason!='fast_child':self.assertTrue(self.aborted.is_set())

    async def test_audio_failure(self):await self.rollback('empty')
    async def test_revision(self):await self.rollback('revision')
    async def test_child_already_returned(self):await self.rollback('fast_child')
    async def test_hangup(self):await self.rollback('cancel')
    async def test_commit_failure(self):
        with patch.object(director,'commit',side_effect=OSError('disk')):
            await self.rollback('commit')

    async def test_failed_child_not_retried(self):
        self.fail='child'
        self.assertEqual([e['sequence'] for e in await self.execute()],[1])
        self.assertEqual(director.load(self.s)['version'],1)
        self.assertEqual(self.calls,[1,2])
        self.assertEqual(len(self.s.anchor_refs),1)

if __name__=='__main__':unittest.main()
