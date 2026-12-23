"""Offline SSE -> reply queue -> native worker tests. No network or GPU."""
import asyncio
import inspect
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from app import conversation as c, director, engine, handoff, idle, native_worker, pipeline, providers, server, timeline


def shot(text):
    return dict(vocal='speech', reply=text, action_mode='keep', conflicts_active=False,
                action_name='', action='', camera='', reset=False, changes=[])


def plan():
    return dict(world=dict(op='keep'), role=dict(target='keep', use_default_language=False),
                language=dict(switch_language=False,target='zh',ui_language='zh',pinned=False,switch_only=False),
                requested_seconds=30, shots=[shot('你好。'), shot('再见。')])


def event(text):
    return ('data: '+json.dumps(dict(choices=[dict(delta=dict(content=text))]),ensure_ascii=False)+'\r\n\r\n').encode()


class Stream(httpx.AsyncByteStream):
    def __init__(self, raw, resume, failure=None):
        self.raw, self.resume, self.failure = raw, resume, failure

    async def __aiter__(self):
        split=self.raw.index('}, {', self.raw.index('"shots"'))+2
        wire=b''.join(event(ch) for ch in self.raw[:split])
        for i in range(0,len(wire),11):
            yield wire[i:i+11]
        await self.resume.wait()
        if self.failure:
            raise self.failure
        yield event(self.raw[split:])
        yield b'data: [DONE]\n\n'


class FirstSegmentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root=root
        (root/'runtime').mkdir()
        for module,name,value in [(server,'ROOT',root),(director,'ROOT',root),(server,'RUN',root/'runtime'),
                                  (engine,'CONF',root/'engine.json'),(server,'gpu_lock',asyncio.Lock()),
                                  (c,'REJECTION_DIR',root/'diagnostics')]:
            self.enterContext(patch.object(module,name,value))
        for method in ('append','emit'):
            self.enterContext(patch.object(timeline,method))
        self.enterContext(patch.dict(os.environ,H3_FIRST_SEGMENT='1',H3_HANDOFF='off',
                                     H3_LLM_FALLBACK_URL='https://fallback.invalid/v1'))
        self.s=s=server.Session(director.PRESET,'')
        s.language=s.ui_language='zh'
        s.preference=None
        s.new_revision(s.cid,'')
        self.resume=asyncio.Event()
        self.submitted=asyncio.Event()
        self.payloads=[]
        self.outputs=[]
        self.samplers=[]
        real_sampler=native_worker.GpuSampler
        self.enterContext(patch.object(real_sampler,'FINAL_WAIT_S',1))
        def sampler():
            n=len(self.samplers)+1
            instance=real_sampler(lambda: (80+n, 20000+n, 24576))
            self.samplers.append(instance)
            return instance
        self.enterContext(patch.dict(os.environ,H3_GPU_PERF='1'))
        self.enterContext(patch.object(native_worker,'GpuSampler',sampler))

    async def connect(self, raw, *, buffered=False, failure=None, repair=None):
        count=0
        def handle(request):
            nonlocal count
            count+=1
            self.director_request = json.loads(request.content)
            if repair and count>1:
                if repair == 503:
                    return httpx.Response(503)
                return httpx.Response(200,json=dict(choices=[dict(message=dict(content=json.dumps(repair)))]))
            if buffered:
                return httpx.Response(200,json=dict(choices=[dict(message=dict(content=raw))]))
            return httpx.Response(200,headers={'content-type':'text/event-stream'},
                                  stream=Stream(raw,self.resume,failure))
        client=await self.enterAsyncContext(httpx.AsyncClient(transport=httpx.MockTransport(handle)))
        return self.enterContext(patch.object(providers,'client',return_value=client))

    async def run_worker(self, raw, *, failure=None, interrupt=False, stale=False, inflight=False, repair=None):
        s=self.s
        requests=await self.connect(raw,failure=failure,repair=repair)

        cancelled=asyncio.Event()
        async def render(tela,payload,out,*args,**options):
            if repair and len(self.payloads)==1:
                self.assertFalse(self.outputs[0].parent.exists())
                self.assertEqual(cancelled.is_set(),inflight)
            self.outputs.append(out)
            self.payloads.append(payload)
            if options.get('on_submit'):
                options['on_submit']()
            self.submitted.set()
            if inflight and len(self.payloads)==1:
                try:
                    await asyncio.Future()
                finally:
                    cancelled.set()
            out.write_bytes(b'fixture')
            return dict(job={}, tail_bytes=b'fixture', queue_observation=dict(samples=[dict(epoch=time.time(),status='in_progress')]),
                        health_before={},health_after={},http_wall_s=0)

        self.enterContext(patch.object(native_worker.media,'render',render))
        self.enterContext(patch.object(handoff,'context_path',lambda path,kind:self.root/(Path(path).stem+'.latent')))
        self.enterContext(patch.object(native_worker.guard,'ensure',AsyncMock(return_value={})))
        self.enterContext(patch.object(native_worker,'record_diagnostics',AsyncMock()))
        self.enterContext(patch.object(c.latent,'portrait_path',return_value=None))
        self.enterContext(patch.object(idle,'after_speech'))
        self.enterContext(patch.object(idle,'tail',lambda src,dst:dst.write_bytes(b'tail')))
        publish=self.enterContext(patch.object(pipeline,'publish',AsyncMock(return_value={'audio_onset_s':0})))
        worker=asyncio.create_task(native_worker.worker(s))
        reply=asyncio.create_task(server._reply(s,'开始'))
        try:
            async with asyncio.timeout(4):
                await self.submitted.wait()
                await asyncio.sleep(.025)
                self.assertFalse(reply.done())
                self.assertFalse(publish.called or s.pending or s.history)
                self.assertEqual(director.load(s)['version'],0)
                self.assertEqual([x['stage'] for x in s.trace.spans if x['stage'].startswith('first_segment')],
                                 ['first_segment_ready','first_segment_submit'])
                self.assertFalse(any(x['stage']=='unified_model' for x in s.trace.spans))
                if interrupt:
                    reply.cancel()
                    s.new_revision(s.cid,'')
                if stale:
                    director.commit(s,0,s.cid,director.load(s)['fields'],None)
                self.resume.set()
                await asyncio.gather(reply,return_exceptions=interrupt)
                while s.active_render or s.texts:
                    await asyncio.sleep(.01)
                self.assertEqual(requests.call_count,3 if repair==503 else 2 if repair else 1)
                if repair:
                    self.assertEqual(publish.await_count,len(s.pending))
                    self.assertFalse(any(e['event']=='error' for e in s.events),s.events)
                    self.assertIn('first_segment_discarded',[x['stage'] for x in s.trace.spans])
                self.assertEqual(cancelled.is_set(),inflight)
                self.assertFalse(list((self.root/'handoff-cache').iterdir()))
        finally:
            s.closed=True
            self.resume.set()
            reply.cancel()
            await asyncio.gather(reply,return_exceptions=True)
            await worker
        self.assertTrue(all(sampler.task.done() for sampler in self.samplers))

    async def test_delayed_tail_publish_once(self):
        self.s.debug = dict(prompt_version="v1")
        await self.run_worker(json.dumps(plan(),ensure_ascii=False))
        s=self.s
        self.assertEqual(len(self.payloads),2,s.events)
        schema = self.director_request['response_format']['json_schema']['schema']
        self.assertNotIn('cuts', schema['properties']['shots']['items']['properties'])
        self.assertEqual(self.payloads[0]['frames'],c.latent.WINDOW)
        self.assertEqual([x['text'] for x in s.pending.values()],['你好。','再见。'])
        self.assertEqual(director.load(s)['version'],2)
        spans={x['stage']:x for x in s.trace.spans}
        self.assertLess(spans['first_segment_submit']['start_s'],spans['unified_model']['end_s'])

    async def test_structured_stream(self):
        with patch.dict(server.sessions, {self.s.id: self.s}), patch('app.upscale.release'):
            await server.save_options(dict(debug=dict(prompt_version='v2')))
        self.assertEqual(self.s.debug['prompt_version'], 'v2')
        await self.run_worker(json.dumps(plan()))
        schema = self.director_request['response_format']['json_schema']['schema']
        self.assertTrue({'cuts', 'music'} <= schema['properties']['shots']['items']['properties'].keys())
        self.assertEqual(len(self.payloads), 2)
        for payload, shot_data in zip(self.payloads, plan()['shots'], strict=True):
            self.assertIn('[Shot 1]', payload['prompt'])
            self.assertIn('(S1)', payload['prompt'])
            self.assertIn('<d>[Chinese] ' + shot_data['reply'] + '</d>', payload['prompt'])
            self.assertNotIn('prompt_version', payload)

    async def test_duplicate_override(self):
        await self.run_worker(json.dumps(plan())[:-1]+', "shots": []}',repair=503)
        self.assert_recovered()

    async def test_structured_world_prefetch(self):
        self.s.debug = dict(prompt_version='v2')
        await self.test_latent_entry_and_prefetch()
        for payload in self.payloads:
            self.assertIn('overall_soundscape: Wind', payload['prompt'])
            self.assertNotIn('<d>', payload['prompt'])
            self.assertNotIn('<Picture', payload['prompt'])

    async def test_latent_entry_and_prefetch(self):
        data=plan()
        data['world']=dict(op='enter_goal',world='Sky',world_rules='Float',camera_mode='Side view',
                           scene='A bridge',lighting='Sunrise',style='Pixel art',color_grade='Gold')
        data['shots']=[dict(shot(''),action_mode='once',action='Jump forward',sound='Wind') for _ in range(6)]
        with patch.dict(os.environ,H3_HANDOFF='latent',H3_PUBLISH_OVERLAP='1'), \
                patch.object(handoff,'read_tail'), patch.object(native_worker.refresh,'active',return_value=False):
            await self.run_worker(json.dumps(data))
        self.assertEqual(len(self.s.pending),6,self.s.events)
        self.assertEqual(len(self.payloads),6)
        self.assertEqual(director.load(self.s)['version'],6)
        self.assertTrue(self.s.pending[2]['prefetched'])
        self.assertEqual(self.s.pending[6]['segment_count'],6)
        self.assertEqual(len(self.samplers),6)
        for seq, segment in self.s.pending.items():
            self.assertEqual(segment['perf']['gpu_util_avg'],80+seq)
            self.assertEqual(segment['perf']['gpu_mem_peak_mb'],20000+seq)

    async def test_gpu_perf_off(self):
        with patch.dict(os.environ,H3_GPU_PERF='0'):
            await self.run_worker(json.dumps(plan()))
        self.assertFalse(self.samplers)
        self.assertNotIn('gpu_util_avg',self.s.pending[1]['perf'])

    async def test_render_field_conflict(self):
        original=c.decode
        def changed(data,*args,**kwargs):
            parts=original(data,*args,**kwargs)
            if len(parts)>1:
                parts[0]['shot']['camera']='Unexpected pan'
            return parts
        with patch.object(c,'decode',changed):
            await self.run_worker(json.dumps(plan()),repair=503)
        self.assert_recovered()

    async def test_invalid_tail(self):
        data=plan()
        data['shots'][1]['camera']='不合法'
        await self.run_worker(json.dumps(data),repair=503)
        self.assert_recovered()

    def assert_recovered(self):
        self.assertEqual(len(self.payloads),2)
        self.assertEqual(list(self.s.pending),[1])
        self.assertEqual(self.s.sequence,1)
        self.assertEqual(self.s.pending[1]['segment_count'],1)
        self.assertEqual(director.load(self.s)['version'],1)
        self.assertEqual(self.s.pipeline_outstanding,{1})
        degraded=[x['reason'] for x in self.s.trace.spans if x['stage']=='director_degraded']
        self.assertEqual(degraded,['repair_unavailable'])

    def invalid_silent_tail(self):
        data=plan()
        data['shots']=[dict(shot(''),action_mode='once',action='Jump forward',sound='Wind') for _ in range(6)]
        data['shots'][-1]['camera']='不合法'
        return json.dumps(data)

    async def check_x1(self,inflight):
        await self.run_worker(self.invalid_silent_tail(),repair=503,inflight=inflight)
        self.assert_recovered()
        self.assertEqual(self.s.pending[1]['text'],'嗯。')
        self.assertEqual(self.s.history[-1]['content'],'嗯。')
        self.assertIn('Jump forward',str(self.payloads[0]))
        self.assertNotIn('Jump forward',str(self.payloads[1]))
        self.assertIn('small attentive nod',str(self.payloads[1]))

    async def test_x1_rendered(self):
        await self.check_x1(False)

    async def test_x1_inflight(self):
        await self.check_x1(True)

    async def test_x1_latent_post_overlap(self):
        with patch.dict(os.environ,H3_HANDOFF='latent',H3_POST_OVERLAP='1'), \
                patch.object(handoff,'read_tail'), patch.object(native_worker.refresh,'active',return_value=False), \
                patch.object(idle,'prefetch',return_value=None):
            await self.check_x1(True)
        if 'post_overlap' in inspect.signature(pipeline.shot_blocks).parameters:
            self.assertTrue(self.s.pending[1]['perf']['post_overlap'])

    async def test_repair_also_invalid(self):
        await self.run_worker(self.invalid_silent_tail(),repair=json.loads(self.invalid_silent_tail()))
        self.assertEqual(len(self.payloads),2)
        self.assertEqual([p['text'] for p in self.s.pending.values()],['嗯。'])
        self.assertEqual(director.load(self.s)['version'],1)
        self.assertIn('director_degraded',[x['stage'] for x in self.s.trace.spans])

    async def test_repaired_after_discard(self):
        await self.run_worker(self.invalid_silent_tail(),repair=plan())
        self.assertEqual([p['text'] for p in self.s.pending.values()],['你好。','再见。'])
        self.assertEqual(len(self.payloads),3)
        self.assertEqual(director.load(self.s)['version'],2)


    async def test_x0_no_speculation(self):
        await self.connect(self.invalid_silent_tail(),repair=503)
        self.resume.set()
        with patch.dict(os.environ,H3_FIRST_SEGMENT='0'):
            await server._reply(self.s,'开始')
        self.assertEqual(list(self.s.texts),[(self.s.revision,'嗯。')])
        self.assertNotIn('first_segment_final',self.s.shot_record)
        self.assertNotIn('first_segment_ready',[x['stage'] for x in self.s.trace.spans])

    async def test_reject_before_dequeue(self):
        await self.connect(self.invalid_silent_tail(),repair=503)
        async with asyncio.timeout(3):
            reply=asyncio.create_task(server._reply(self.s,'开始'))
            while not self.s.texts:
                await asyncio.sleep(.01)
            self.assertIn('first_segment_final',self.s.shot_record)
            self.resume.set()
            await reply
        self.assertEqual(list(self.s.texts),[(self.s.revision,'嗯。')])
        self.assertNotIn('first_segment_final',self.s.shot_record)
        self.assertEqual(director.load(self.s)['version'],0)

    async def test_timeout(self):
        await self.run_worker(json.dumps(plan()),failure=httpx.ReadTimeout('timeout'),inflight=True)
        self.assert_aborted()

    async def test_cut_stream(self):
        await self.run_worker(json.dumps(plan()),failure=httpx.ReadError('broken'))
        self.assert_aborted()

    async def test_user_interrupt(self):
        await self.run_worker(json.dumps(plan()),interrupt=True,inflight=True)
        self.assertFalse(self.s.pending or self.s.history or self.s.pipeline_outstanding)

    async def test_version_change(self):
        await self.run_worker(json.dumps(plan()),stale=True)
        self.assert_aborted(version=1)

    def assert_aborted(self,version=0):
        self.assertEqual(len(self.payloads),1)
        self.assertFalse(self.s.pending or self.s.history or self.s.pipeline_outstanding)
        self.assertEqual(director.load(self.s)['version'],version)
        self.assertIn('first_segment_discarded',[x['stage'] for x in self.s.trace.spans])
        self.assertIn('direction_or_reply_failed',[x['event'] for x in self.s.events])

    async def test_buffered(self):
        await self.connect(json.dumps(plan()),buffered=True)
        result=await c.prepare(self.s,'开始','http://local.invalid',self.s.trace,on_first=self.fail)
        self.assertEqual(result['timing']['calls'][0]['response_mode'],'buffered_json')
        self.assertEqual(len(result['parts']),2)

    async def test_failure_before_lock_falls_back_to_buffered(self):
        calls=[]
        def handle(request):
            calls.append(request.url.host)
            if len(calls)==1:
                raise httpx.ConnectError('offline')
            return httpx.Response(200,json=dict(choices=[dict(message=dict(content=json.dumps(plan())))]))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            with patch.object(providers,'client',return_value=client):
                result=await c.prepare(self.s,'开始','http://local.invalid',self.s.trace,on_first=self.fail)
        self.assertEqual(calls,['local.invalid','fallback.invalid'])
        self.assertEqual(len(result['parts']),2)

    async def test_eof_without_stop_or_done(self):
        def handle(request):
            return httpx.Response(200,headers={'content-type':'text/event-stream'},content=event(json.dumps(plan())))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            with patch.object(providers,'client',return_value=client) as requests:
                await server._reply(self.s,'开始')
        self.assertEqual(requests.call_count,1)
        self.assertFalse(self.s.texts or self.s.directed_parts or self.s.pending)
        self.assertIn('first_segment_discarded',[x['stage'] for x in self.s.trace.spans])

    async def test_flag_off_uses_full_sse(self):
        await self.connect(json.dumps(plan()))
        self.resume.set()
        with patch.dict(os.environ,H3_FIRST_SEGMENT='0'):
            await server._reply(self.s,'开始')
        self.assertEqual(len(self.s.directed_parts),2)
        self.assertNotIn('first_segment_ready',[x['stage'] for x in self.s.trace.spans])

    def test_escaped_strings_nested_changes_entry_all_splits(self):
        data=plan()
        data['world']=dict(op='enter_goal',world='Sky',world_rules='Float',camera_mode='Side view',
                           scene='A bridge',lighting='Sunrise',style='Pixel art',color_grade='Gold')
        data['shots'][0].update(reply='你说“},\"好”。',changes=[dict(field='pose',value='Standing')],sound='Wind')
        raw=json.dumps(data,ensure_ascii=False)
        record=director.load(self.s)
        expected=c.decode(raw,record['fields'],entry_seconds=30)[0]
        for pos in range(len(raw)+1):
            seen=[]
            first=c.FirstSegment(record,c.language.current(self.s),30,lambda part,_:seen.append(part))
            first.feed(raw[:pos],raw[:pos])
            first.feed(raw,raw[pos:])
            self.assertEqual(seen,[expected])

    def test_ineligible_prefix(self):
        for update in [dict(shots=[shot('好')]),dict(shots=[{'reply':'好'},shot('行')]),
                       dict(role=dict(target='einstein',use_default_language=True)),
                       dict(world=dict(op='exit'))]:
            raw=json.dumps(plan()|update)
            first=c.FirstSegment(director.load(self.s),c.language.current(self.s),30,self.fail)
            first.feed(raw,raw)
            self.assertIsNone(first.locked)
