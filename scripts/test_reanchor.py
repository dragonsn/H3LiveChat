"""Offline tests for the pulse Web, including speculative publication and session lifetime."""
import asyncio
import base64
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.getenv('H3_TEST_RELEASE', str(ROOT/'releases/latent-20261214-live')))
from app import director, dialogue, engine, handoff, idle, lifecycle, media, refresh, server, timeline


def blob(value):
    x = np.full((24, 7, 40, 24), value, '<f4')
    header = json.dumps(dict(video=dict(dtype='F32', shape=x.shape, data_offsets=[0, x.nbytes]))).encode()
    return len(header).to_bytes(8, 'little') + header + x.tobytes()


def wire(p, binary=True):
    q = dict(p)
    handoff.prepare(q, binary=binary)
    assert not any(k.startswith('_') for k in q)
    raw = q['canvas'] if binary else base64.b64decode(q['canvas'].partition(',')[2])
    n = 8 + int.from_bytes(raw[:8], 'little')
    return json.loads(raw[8:n]), np.frombuffer(raw, '<f4', offset=n)


class Redraw(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        (root/'runtime/einstein-idle').mkdir(parents=True)
        self.root = root
        stack.enter_context(patch.dict(os.environ, H3_PREFIX_REFRESH='pulse', H3_SPLIT_HISTORY='1',
                                       H3_HANDOFF='latent', H3_POSTPROCESS='0'))
        for module, name, value in [
            (server,'RUN',root/'runtime'),(server,'sessions',{}),(director,'ROOT',root),
            (idle,'ROOT',root),(idle,'CACHE',root/'runtime/einstein-idle'),
            (lifecycle,'LOCAL',False),(engine,'resolution',(384,640)),
            (engine,'CONF',root/'runtime/engine.json'),(timeline,'append',lambda *a:None),
            (handoff,'__file__',str(root/'app/handoff.py')),(refresh,'__file__',str(root/'app/refresh.py'))]:
            stack.enter_context(patch.object(module, name, value))
        self.s = s = server.Session(director.PRESET, '')
        s.attachment = 'this'
        server.sessions[s.id] = s
        self.fields = director.load(s)['fields']
        self.scope = refresh.scope(s.cid,self.fields)
        self.parents = {}
        self.save(1, self.plan(), 1.)

    def tail(self, i):
        return self.s.directory/f'{i:04d}.tail.png'

    def plan(self, i=None, *, pending=None, data=None, scope=None):
        p = dict(frames=124, size='384x640', steps=4, audio='generate', prompt='One person.')
        if data:
            handoff.candidate(p, self.tail(i), data)
        else:
            handoff.condition(p, self.tail(i) if i else None, 'latent')
        refresh.plan(self.s, p, scope=scope or self.scope, pending=pending)
        return p

    def save(self, i, p, x):
        path = self.tail(i)
        path.write_bytes(b'png')
        handoff.save(path, 'latent', None, dict(tail_bytes=blob(x)), p['size'])
        refresh.commit(self.s, p, path, i, f'job-{i}')
        self.parents[i] = str(handoff.context_path(path,'latent'))

    def test_policy(self):
        p = self.plan(1)
        self.assertTrue(refresh.active(dict(p,steps=8)))
        for invalid in [dict(size='320x512'),dict(steps=3),dict(_handoff='video'),dict(denoise=.9),
                        dict(sigmas=[.8,0])]:
            self.assertFalse(refresh.active(dict(p,**invalid)))
        for key in ['H3_PREFIX_REFRESH','H3_SPLIT_HISTORY']:
            with patch.dict(os.environ,{key:'0'}):
                self.assertNotIn('_refresh',self.plan(1))
        with patch.object(handoff,'PREFIX_STEPS',5):
            self.assertFalse(refresh.active(p))

    def test_scope(self):
        self.assertNotIn('_refresh',self.plan(1,scope='other'))
        for kw in (dict(world='City'),dict(camera_mode='tracking'),dict(scene='Two people'),
                   dict(active_action='Walk'),dict(pose='Stand'),dict(style='Comic')):
            scope=refresh.scope('guest-stunt',dict(self.fields,**kw))
            p=self.plan(scope=scope)
            self.assertTrue(p['_refresh']['auto'])
            self.save(2,p,2)
            key=self.parents[2]
            self.s.refresh_roots[key]=self.s.refresh_roots[key]._replace(age=8,auto=False)
            self.assertEqual(self.plan(2,scope=scope)['_refresh']['n'],7)
        self.assertNotIn('_refresh',self.plan(2,scope='other'))

    def test_thresholds(self):
        x = np.random.default_rng(2).normal(size=(1,1,20,20)).astype('f')
        self.assertFalse(refresh.due(x*2,x,3))
        self.assertTrue(refresh.due(x*2,x,4))
        self.assertFalse(refresh.due(x*1.1,x,4))
        self.assertFalse(refresh.due(x+1,x,7))
        self.assertTrue(refresh.due(x,x,8))

    def test_auto_cadence_and_fork(self):
        for i in range(2,10):
            p = self.plan(i-1)
            self.assertEqual(p['_refresh']['n'], 7 if i==9 else 0)
            self.save(i,p,i)
        self.assertEqual(self.s.redraw_count,1)
        self.assertEqual(self.s.events[-1]['mode'],'auto')
        self.assertEqual(self.plan(9)['_refresh']['age'],1)
        self.assertEqual(self.plan(5)['_refresh']['age'],5)
        self.assertEqual(self.plan(8)['_refresh']['n'],7)

    async def test_session_scheme_patch_and_resume(self):
        s = self.s
        before = (s.revision, dict(s.anchor), dict(s.debug))
        path = f'/api/sessions/{s.id}'
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app),
                                     base_url='http://test') as client:
            self.assertEqual((await client.get(path+'/debug')).json()['reanchor'], 'near80')
            for value in ('bogus', None, []):
                res = await client.patch(path+'/settings', json={'reanchor':value})
                self.assertEqual(res.status_code, 422)
            res = await client.patch(path+'/settings?attachment=old', json={'reanchor':'near90'})
            self.assertEqual(res.status_code, 409)
            self.assertEqual(s.reanchor, 'near80')
            for mode in ('near80', 'blend90'):
                res = await client.patch(path+'/settings?attachment=this', json={'reanchor':mode})
                self.assertEqual(res.json(), {'reanchor':mode})
            self.assertEqual((await client.post(path+'/resume')).json()['reanchor'], 'blend90')
        self.assertEqual((s.revision, s.anchor, s.debug), before)
        self.assertEqual(server.Session(s.cid,'',s.id,list(s.events)).reanchor, 'blend90')
        self.assertEqual(server.Session(s.cid,'').reanchor, 'near80')

    def assert_read(self, p, expected):
        header, values = wire(p)
        offset = header['h3_read_v1']['data_offsets'][0] // 4
        np.testing.assert_allclose(values[offset:], expected, atol=1e-6)

    async def test_fixed_schemes_and_live_switch(self):
        await server.patch_settings(self.s.id, {'reanchor':'near90'})
        for i in range(2,9):
            p = self.plan(i-1)
            self.assertEqual(p['_refresh']['n'], 0)
            self.save(i,p,i)
        self.assertEqual(self.s.refresh_roots[self.parents[8]].near, self.parents[4])
        for mode, target, mix in [('near90',4,.9), ('near80',4,.8), ('blend90',2.5,.9),
                                  ('current',1,.9), ('frequent',1,.8)]:
            await server.patch_settings(self.s.id, {'reanchor':mode})
            self.assert_read(self.plan(8), 8 + mix*(target-8))
        self.assertEqual(self.plan(3)['_refresh']['n'], 0)
        frequent = self.plan(4)
        await server.patch_settings(self.s.id, {'reanchor':'blend90'})
        self.assert_read(frequent, 1.6)  # Already planned work retains its choice.
        p = self.plan(8)
        Path(self.parents[4]).write_bytes(blob(99))
        self.assert_read(p, 1.7)
        self.save(9,p,9)
        self.assertEqual(self.s.events[-1]['reanchor'], 'blend90')
        self.assertIsNone(self.s.refresh_roots[self.parents[9]].near)

    async def test_speculative_near_and_manual_root(self):
        self.s.reanchor = 'current'
        self.s.reanchor = 'near80'
        p = self.plan(1)
        pending = refresh.successor(p,self.tail(2),blob(2))
        child = self.plan(2,pending=pending,data=blob(2))
        self.assertEqual(child['_refresh']['near'], str(handoff.context_path(self.tail(2),'latent')))
        self.save(2,p,2)
        self.save(3,child,3)
        cold = server.Session(self.s.cid,'',self.s.id,list(self.s.events))
        self.assertEqual(cold.refresh_roots[self.parents[3]].near, self.parents[2])
        await server.redraw(self.s.id)
        self.assert_read(self.plan(3), 1.2)

    def test_early_trigger_and_late_switch_without_candidate(self):
        self.s.reanchor = 'current'
        for i in range(2,9):
            self.save(i,self.plan(i-1),i)
        with patch.object(refresh, 'due', return_value=True) as due:
            self.assertEqual(self.plan(4)['_refresh']['n'],7)
            for mode in ('near90','near80','blend90'):
                self.s.reanchor = mode
                self.assertEqual(self.plan(4)['_refresh']['n'],0)
                self.assert_read(self.plan(8), 2.4 if mode=='near80' else 1.7)
            due.assert_called_once()

    def test_near_rejects_unstable_tail_and_reads_legacy_snapshot(self):
        saved = refresh.snapshot(self.s)
        record = json.loads(saved.read_bytes())
        record['link'] = record['link'][:7]
        saved.write_text(json.dumps(record), encoding='utf-8')
        self.s.refresh_roots.clear()
        refresh.restore(self.s)
        self.assertIsNone(self.s.refresh_roots[self.parents[1]].near)
        self.s.reanchor = 'near90'
        self.save(2,self.plan(1),2)
        self.save(3,self.plan(2),3)
        with patch.object(refresh, 'highpass', side_effect=[1.075,1.]):
            self.assertEqual(self.plan(3)['_refresh']['near'], self.parents[2])

    async def test_manual_split_and_log(self):
        self.s.reanchor = 'current'
        self.save(2,self.plan(1),3.)
        await server.redraw(self.s.id,'this')
        p = self.plan(2)
        for binary in (True,False):
            h, v = wire(p,binary)
            self.assertEqual(h['__metadata__']['h3_live_quiet_v1'],'22')
            self.assertEqual(h['h3_read_v1']['shape'],[24,7,40,24])
            end = h['video']['data_offsets'][1]//4
            np.testing.assert_array_equal(v[:end].reshape(24,42,40,24)[:,:7],3.)
            np.testing.assert_allclose(v[end:],1.2)
        self.assertNotIn('root',handoff.request_log(p)['_refresh'])
        self.save(3,p,2.)
        self.assertIsNone(self.s.redraw_pending)
        e = self.s.events[-1]
        self.assertEqual((e['event'],e['mode'],e['count'],e['segment_index'],e['age']),
                         ('reanchor','manual',1,3,1))
        self.assertGreater(e['at'],0)
        self.assertEqual(self.plan(3)['_refresh']['age'],1)
        self.assertNotIn('h3_read_v1',wire(self.plan(3))[0])

    async def test_cancelled_prefetch_and_speculative_child(self):
        await server.redraw(self.s.id)
        ticket = self.s.redraw_pending
        await server.redraw(self.s.id)
        self.assertEqual(ticket,self.s.redraw_pending)
        cancelled = self.plan(1)
        self.assertEqual(cancelled['_refresh']['n'],7)
        self.assertEqual(self.s.redraw_count,0)
        p = self.plan(1)
        self.assertEqual(p['_refresh']['n'],7)
        pending = refresh.successor(p,self.tail(2),blob(3))
        child = self.plan(2,pending=pending,data=blob(3))
        self.assertEqual(child['_refresh']['n'],0)
        self.assertNotIn('_candidate',handoff.request_log(child))
        self.assertEqual(len(self.s.refresh_roots),1)
        self.save(2,p,3)
        self.save(3,child,4)
        self.assertEqual(self.s.redraw_count,1)
        self.assertEqual(self.plan(3)['_refresh']['age'],2)

    async def test_bootstrap_then_early_child(self):
        await server.redraw(self.s.id)
        p = self.plan()
        self.assertEqual(p['_refresh']['n'],0)
        pending = refresh.successor(p,self.tail(2),blob(6))
        child = self.plan(2,pending=pending,data=blob(6))
        self.assertIn('h3_read_v1',wire(child)[0])
        self.assertFalse(self.tail(2).exists())

    async def test_cold_restore_no_pending_replay(self):
        await server.redraw(self.s.id)
        self.save(2,self.plan(1),2)
        await server.redraw(self.s.id)
        cold = server.Session(self.s.cid,'',self.s.id,list(self.s.events))
        self.assertIsNone(cold.redraw_pending)
        self.assertEqual(cold.redraw_count,1)
        self.assertEqual(cold.refresh_roots[self.parents[2]],self.s.refresh_roots[self.parents[2]])
        self.assertFalse(server.Session(self.s.cid,'').refresh_roots)

    async def test_wrong_attachment_and_configuration(self):
        with self.assertRaises(server.HTTPException):
            await server.redraw(self.s.id,'stale')
        self.s.debug={'steps':6}
        self.assertFalse((await server.redraw(self.s.id))['queued'])
        self.assertIsNone(self.s.redraw_pending)

    def test_missing_and_corrupt(self):
        self.save(2,self.plan(1),2.)
        key=self.parents[2]
        link=self.s.refresh_roots.pop(key)
        self.assertIsNone(self.plan(2)['_refresh']['root'])
        self.s.refresh_roots[key]=link._replace(age=8)
        Path(self.parents[1]).write_bytes(b'corrupt')
        self.assertNotIn('_refresh',self.plan(2))
        p=self.plan(2)
        Path(key).write_bytes(b'corrupt')
        with self.assertRaisesRegex(ValueError,'parent changed'):
            wire(p)

    async def test_input_deletes_running_idle_and_releases_gpu(self):
        from fastapi import FastAPI
        s = self.s
        director.commit(s,0,s.cid,self.fields,self.tail(1))
        lock = asyncio.Lock()
        self.addCleanup(setattr,idle,'api_idle_runner',idle.api_idle_runner)
        idle.install(FastAPI(),server.get_session,server.character,server.sessions,lock,'http://tela.test')
        running = asyncio.Event()
        deleted = []
        def tela(request):
            if request.url.path=='/health':
                return httpx.Response(200,json={'ready':True})
            if request.method=='DELETE':
                deleted.append(request.url.path)
            elif request.method=='GET':
                running.set()
            return httpx.Response(200,json=dict(id='idle1',status='in_progress'))
        client = httpx.AsyncClient
        transport = httpx.MockTransport(tela)
        with (patch.object(idle.guard,'ensure',AsyncMock(return_value={})),
              patch.object(idle,'nvml_sample',AsyncMock(return_value=0)),
              patch.object(idle,'log'), patch.object(lifecycle,'log'),
              patch.object(httpx,'AsyncClient',lambda **kw:client(transport=transport))):
            task = s.playout.launch(s,dict(version=1,parent='speech:1'),idle.api_idle_runner)
            await asyncio.wait_for(running.wait(),2)
            self.assertTrue(lock.locked())
            s.playout.yield_pending()
            self.assertEqual((await asyncio.wait_for(task,1)).status_code,204)
            self.assertFalse(lock.locked())
            self.assertEqual(deleted,['/v1/videos/idle1'])
            self.assertFalse(s.playout.ready)

    async def test_idle_prefetch_cancel_retry_and_age(self):
        from fastapi import FastAPI
        s=self.s
        director.commit(s,0,s.cid,self.fields,self.tail(1))
        app=FastAPI()
        runner=idle.api_idle_runner
        self.addCleanup(setattr,idle,'api_idle_runner',runner)
        idle.install(app,server.get_session,server.character,server.sessions,asyncio.Lock(),'http://test')
        real=httpx.AsyncClient
        transport=httpx.MockTransport(lambda req:httpx.Response(200,json={'ready':True}))
        started=asyncio.Event()
        calls=[]
        async def fake_render(url,p,out,*,cancelled,**kw):
            calls.append(('h3_read_v1' in wire(p,False)[0],p['_refresh']['age']))
            if len(calls)<3:
                started.set()
                async with asyncio.timeout(2):
                    while not cancelled():
                        await asyncio.sleep(.01)
                raise media.Superseded()
            return dict(job={'id':str(len(calls))},tail_bytes=blob(4),health_before={},health_after={})
        def save_video(src,dst,**kw):
            dst.write_bytes(b'clip')
            return {}
        async with real(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
            with (patch.object(idle.guard,'ensure',AsyncMock(return_value={})),
                  patch.object(idle,'nvml_sample',AsyncMock(return_value=0)),
                  patch.object(idle,'log'),patch.object(idle,'tail',save_video),
                  patch.object(media,'render',fake_render),patch.object(media,'publish_video',save_video),
                  patch.object(httpx,'AsyncClient',lambda **kw:real(transport=transport))):
                async def next_clip(parent='speech:1'):
                    return await client.post(f'/api/sessions/{s.id}/idle/next',
                                             json=dict(version=1,parent=parent,continuous=True))
                old=asyncio.create_task(next_clip())
                await asyncio.wait_for(started.wait(),2)
                started.clear()
                await server.redraw(s.id)
                self.assertEqual((await old).status_code,204)
                retry=asyncio.create_task(next_clip())
                await asyncio.wait_for(started.wait(),2)
                s.playout.on_input(s.revision)
                self.assertEqual((await retry).status_code,204)
                self.assertEqual(s.redraw_count,0)
                self.assertTrue(s.redraw_pending)
                first=(await next_clip()).json()
                self.assertEqual(first['frames'],68)
                self.assertEqual(s.redraw_count,1)
                self.assertEqual(s.events[-1]['source'],'idle')
                self.assertFalse(s.redraw_pending)
                second=(await next_clip(first['id'])).json()
                self.assertEqual((second['parent'],second['frames']),(first['id'],85))
                self.assertEqual(calls,[(False,1),(True,1),(True,1),(False,1)])
                await server.patch_settings(s.id, {'reanchor':'frequent'})
                clip = second
                for _ in range(3):
                    clip = (await next_clip(clip['id'])).json()
                self.assertEqual(calls[-3:], [(False,2),(False,3),(True,4)])
                self.assertEqual(s.events[-1]['source'], 'idle')
                self.assertEqual(s.events[-1]['reanchor'], 'frequent')

    async def test_worker_overlap_auto(self):
        from app import native_worker, pipeline
        import time
        s=self.s
        for i in range(2,9):
            self.save(i,self.plan(i-1),i)
        s.sequence=8
        s.shot_record=director.commit(s,0,s.cid,self.fields,self.tail(8))
        s.directed_parts=[dict(text=t,shot=dialogue.continuation(self.fields)) for t in ('你好。','再见。')]
        s.texts.append((s.revision,'test'))
        calls=[]
        async def render(url,p,out,*args,**kwargs):
            calls.append(('h3_read_v1' in wire(p)[0],p['_refresh']['age']))
            out.write_bytes(b'raw')
            return dict(tail_bytes=blob(7),job={'id':str(len(calls)),'tela':{}},http_wall_s=.1,
                        health_before={},health_after={},
                        queue_observation=dict(samples=[dict(status='completed',epoch=time.time())]))
        async def publish(s,trace,seq,revision,out,final,**kw):
            final.write_bytes(b'clip')
            return dict(audio_onset_s=.01)
        with (patch.object(server,'ROOT',self.root),
              patch.object(native_worker.guard,'ensure',AsyncMock(return_value={})),
              patch.object(native_worker,'record_diagnostics',AsyncMock()),
              patch.object(idle,'tail',lambda src,dst:dst.write_bytes(b'image')),
              patch.object(media,'render',render),patch.object(pipeline,'publish',publish)):
            task=asyncio.create_task(native_worker.worker(s))
            try:
                async with asyncio.timeout(3):
                    while s.texts or s.active_render:
                        await asyncio.sleep(.01)
                        if task.done():await task
            finally:
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)
        self.assertFalse([e for e in s.events if e['event']=='error'],s.events[-1:])
        self.assertEqual(calls,[(True,8),(False,1)])
        self.assertEqual([e['prefetched'] for e in s.events if e['event']=='segment'],[False,True])
        self.assertEqual([e['segment_index'] for e in s.events if e['event']=='reanchor'],[9])
