"""Production worker, publication and playout decisions. No live session or GPU."""
import asyncio
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, os.getenv('H3_TEST_RELEASE', str(ROOT/'releases/latent-20261214-live')))
from app import director, dialogue, engine, handoff, idle, media, native_worker, pipeline, refresh, server, timeline
from scripts.test_reanchor import blob, wire
from scripts.test_world_state import GAME, shot


class WorldContinuity(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        run = root/'runtime'
        cache = run/'einstein-idle'
        cid = director.PRESET
        (cache/cid).mkdir(parents=True)
        stack.enter_context(patch.dict(os.environ, H3_PREFIX_REFRESH='pulse', H3_SPLIT_HISTORY='1',
                                     H3_HANDOFF='latent', H3_PUBLISH_OVERLAP='1', H3_POSTPROCESS='0'))
        for mod, key, value in [
            (server,'ROOT',root),(server,'RUN',run),(server,'sessions',{}),(director,'ROOT',root),
            (idle,'ROOT',root),(idle,'CACHE',cache),(idle,'interrupt',lambda *a:None),
            (engine,'resolution',(384,640)),(engine,'CONF',run/'engine.json'),
            (timeline,'append',lambda *a:None),(timeline,'emit',lambda *a,**kw:None),
            (handoff,'__file__',str(root/'app/handoff.py')),(refresh,'__file__',str(root/'app/refresh.py')),
            (native_worker.guard,'ensure',AsyncMock(return_value={})),
            (native_worker,'record_diagnostics',AsyncMock()),
            (native_worker.latent,'portrait_path',lambda path:path),(idle,'after_speech',lambda *a:None),
            (idle,'tail',lambda src,dst:dst.write_bytes(b'image')),
            (media,'render',self.render),(pipeline,'publish',self.publish),
            (server,'reply',AsyncMock())]:
            stack.enter_context(patch.object(mod,key,value))
        s = self.s = server.Session(cid,'')
        server.sessions[s.id] = s
        s.sequence = 1
        self.fields = director.initial_fields(director.CATALOG[cid])
        director.transition(self.fields, dict(GAME,camera_mode='Behind the player',scene='Orange trees on a cliff'))
        self.fields['active_action'] = 'Glide in an arc.'
        self.scope = refresh.scope(cid,self.fields)
        self.root_tail = s.directory/'0001.tail.png'
        self.save(self.root_tail,1)
        director.commit(s,0,cid,self.fields,self.root_tail)
        self.token = 'a'*24
        self.visible = self.make_idle(self.token,2)
        self.other = self.make_idle('b'*24,3)
        self.calls=[]

    def save(self,path,value):
        path.write_bytes(b'image')
        handoff.save(path,'latent',None,dict(tail_bytes=blob(value)),engine.size(),world_scope=self.scope)

    def make_idle(self,token,value):
        s=self.s
        path=idle.CACHE/s.cid/token
        path.with_suffix('.mp4').write_bytes(b'clip')
        path.with_suffix('.json').write_text(json.dumps(dict(id=token,size=engine.size(),character=s.cid,
            session=s.id,version=1,idle_policy=idle.IDLE_POLICY,shot_scope=refresh.scope(s.cid,self.fields),
            audible=False,url='/media/einstein-idle/'+s.cid+'/'+token+'.mp4')))
        tail=path.with_suffix('.tail.png')
        self.save(tail,value)
        return tail

    async def render(self,url,p,out,*a,**kwargs):
        data=None
        if '_context' in p:
            header,x=wire(p)
            data=(float(x[0]),'h3_read_v1' in header)
        self.calls.append((data,p))
        out.write_bytes(b'raw')
        return dict(tail_bytes=blob(10+len(self.calls)),job={'id':str(len(self.calls)),'tela':{}},http_wall_s=.1,
                    health_before={},health_after={},queue_observation=dict(samples=[dict(status='completed',epoch=time.time())]))

    async def publish(self,s,trace,seq,revision,out,final,**kwargs):
        final.write_bytes(b'clip')
        return dict(audio_onset_s=.01)

    async def submit(self,token):
        await server.message(self.s.id,server.Message(text='你开始一直跳舞',screen=token,idle_anchor=token))
        await self.s.reply_task

    async def play(self,decision,count=1,world=None,*,user_camera=False):
        s=self.s
        s.shot_record=director.load(s)
        first=director.plan(s.shot_record['fields'],decision,world=world,user_camera=user_camera)
        s.directed_parts=[dict(text='开始。',shot=first)]
        for _ in range(count-1):
            s.directed_parts.append(dict(text='继续。',shot=dialogue.continuation(first['fields'])))
        s.texts.append((s.revision,'test'))
        task=asyncio.create_task(native_worker.worker(s))
        try:
            async with asyncio.timeout(4):
                while s.texts or s.active_render:
                    if task.done():await task
                    await asyncio.sleep(.01)
        finally:
            task.cancel()
            await asyncio.gather(task,return_exceptions=True)
        self.assertFalse([e for e in s.events if e['event']=='error'],s.events[-1:])
        return [e for e in s.events if e['event']=='segment'][-count:]

    @patch.dict(os.environ, H3_ORIENTATION_PROMPT='1')
    def test_idle_cache_requires_exact_world_action_and_camera(self):
        s, token = self.s, self.token
        record = director.load(s)
        s.playout.version = record['version']
        s.playout.ready.append((token, time.monotonic()+10))
        path = idle.CACHE/s.cid/token
        item = dict(idle.cached(token,s.cid), parent='speech:1', kind='h3idle', handoff='latent')
        path.with_suffix('.json').write_text(json.dumps(item))
        _, _, payload = idle.idle_request(record, director.CATALOG[s.cid], self.root_tail, 'breathe', debug=s.debug)
        handoff.condition(payload, self.root_tail, 'latent')
        def save(prompt):
            path.with_suffix('.request.json').write_text(json.dumps(dict(payload,prompt=prompt)))
            return idle.published_child(s,record,'speech:1')
        self.assertEqual(save(payload['prompt'])['director_prompt']['state'],record['fields'])
        for old in (payload['prompt'].replace(' Vertical portrait video, 3:5.', ''),
                    payload['prompt'].replace('Glide in an arc.', 'Walk forward.'),
                    payload['prompt']+' Camera: Behind the player.'):
            self.assertNotEqual(idle.latent_key(1,'speech:1',payload),
                                idle.latent_key(1,'speech:1',dict(payload,prompt=old)))
            self.assertIsNone(save(old))
        self.assertNotEqual(refresh.motion_scope(s.cid,self.fields),
                            refresh.motion_scope(s.cid,dict(self.fields,active_action_silent=True)))

    async def test_camera_cut_from_chat_idle_and_reuse_new_endpoint(self):
        # Replay the beach failure with a valid wide latent tail and an explicit crop.
        await self.submit(self.token)
        await self.play(shot(), world=dict(op='exit'))
        await self.submit('speech:2')
        crop = shot(changes=[dict(field='framing', value='Tight frontal close-up.')])
        await self.play(crop, count=2, user_camera=True)
        head, successor = self.calls[-2:]
        self.assertIsNone(head[0])
        for key in ('_context', 'first_frame', 'refs', '_candidate'):
            self.assertNotIn(key, head[1])
        self.assertIsNone(head[1]['_refresh']['root'])
        self.assertEqual(successor[0], (12, False))
        for _, payload in (head, successor):
            self.assertEqual(payload['prompt'].count('locked-off Tight frontal close-up.'), 1)
        self.assertEqual(director.load(self.s)['fields']['camera']['target'], 'Tight frontal close-up.')

    async def test_world_move_uses_previous_view_once(self):
        await self.submit(self.token)
        move = shot(camera='The camera pans right.', changes=[dict(field='framing', value='Right profile.')])
        await self.play(move, count=2, user_camera=True)
        head, successor = self.calls
        self.assertEqual(head[0], (2, False))
        self.assertNotIn('_refresh', head[1])
        self.assertEqual(head[1]['prompt'].count('pans right'), 1)
        self.assertEqual(successor[0], (11, False))
        self.assertNotIn('pans right', successor[1]['prompt'])
        self.assertIn('locked-off Right profile.', successor[1]['prompt'])
        self.assertNotIn('path', director.load(self.s)['fields']['camera'])

    async def test_idle_ongoing_scene_and_overlap(self):
        self.s.playout.version=1
        self.s.playout.ready.append(('b'*24,time.monotonic()+10))
        await self.submit(self.token)
        await idle.set_anchor(self.s,'b'*24,None)  # late activity from the pool
        events=await self.play(shot(action_mode='ongoing',action='Dance.',conflicts_active=True),3)
        self.assertEqual([c[0] for c in self.calls],[(2,False),(11,False),(12,False)])
        self.assertEqual(events[0]['idle_parent'],self.token)
        self.assertTrue(events[1]['prefetched'])
        self.assertTrue(all(e['handoff_input']=='latent' and e['skip_frames']==22 for e in events))
        for _,p in self.calls:
            self.assertFalse(p.get('refs') or p.get('first_frame'))

    async def test_auto_refresh_preserves_actual_video_prefix(self):
        parent=str(handoff.context_path(self.visible,'latent'))
        root=str(handoff.context_path(self.root_tail,'latent'))
        self.s.refresh_roots[parent]=refresh.Link(root,refresh.digest(blob(1)),8,True,refresh.motion_scope(self.s.cid,self.fields),refresh.digest(blob(2)))
        await self.submit(self.token)
        events=await self.play(shot(action_mode='once',action='Release a burst.'),2)
        for event, (_, payload) in zip(events, self.calls, strict=True):
            info = event['director_prompt']
            self.assertEqual(info['state']['active_action'], 'Glide in an arc.')
            self.assertEqual(info['prompt'], payload['prompt'])
            self.assertEqual(payload['prompt'].count('Glide in an arc.'), 1)
            self.assertEqual(payload['prompt'].count('Camera:'), 1)
        self.assertEqual([c[0] for c in self.calls],[(2,True),(11,False)])
        self.assertEqual([c[1]['_refresh']['age'] for c in self.calls],[8,1])
        self.assertEqual(self.s.redraw_count,1)

    async def test_new_action_keeps_prefix_but_not_previous_motion_root(self):
        parent=str(handoff.context_path(self.visible,'latent'))
        root=str(handoff.context_path(self.root_tail,'latent'))
        self.s.refresh_roots[parent]=refresh.Link(root,refresh.digest(blob(1)),8,True,
            refresh.motion_scope(self.s.cid,self.fields),refresh.digest(blob(2)))
        await self.submit(self.token)
        await self.play(shot(action_mode='ongoing',action='Dance in place.'),2)
        self.assertEqual(self.calls[0][0], (2,False))
        self.assertIsNone(self.calls[1][1]['_refresh']['root'])
        for _, payload in self.calls:
            self.assertNotIn('Glide in an arc.', payload['prompt'])
            self.assertIn('Dance in place.', payload['prompt'])

    async def test_two_inputs_interrupt_and_spoken_window_behind_commit(self):
        await self.submit('b'*24)
        await self.submit(self.token)
        await self.play(shot(action_mode='stop'),2)
        await server.cancel(self.s.id,AsyncMock(json=AsyncMock(return_value={'revision':self.s.revision})))
        await self.submit('speech:2')
        await self.play(shot(action_mode='ongoing',action='Glide.'))
        self.assertEqual([c[0][0] for c in self.calls],[2,11,11])

    async def test_idle_still_visible_when_unplayed_reply_commits(self):
        await self.submit(self.token)
        await self.play(shot())
        await self.submit(self.token)
        await self.play(shot(action_mode='ongoing',action='Turn.'))
        self.assertEqual([c[0][0] for c in self.calls],[2,2])

    async def test_reconnected_preview_uses_committed_tail(self):
        self.s.playout.version=1
        self.s.playout.ready.append((self.token,time.monotonic()+10))
        await self.submit('preview')
        await self.play(shot(action_mode='ongoing',action='Run.'))
        self.assertEqual(self.calls[0][0],(1,False))

    async def test_recast_cannot_inherit_idle_or_refresh_root(self):
        await self.submit(self.token)
        guest=director.guest_profile(dict(name='Rowan', identity='Rowan, fictional wizard',
                                          persona='Cheerful.', visual='Blue eyes.'))
        changed=dict(director.load(self.s),preset=guest['id'],guest=guest,tail=None)
        changed['fields']=dict(changed['fields'],identity=director.cast_identity(guest))
        changed['pending_language']=dict(switch_language=False,ui_language='zh',target='zh',pinned=False)
        with patch.object(director,'load',return_value=changed):
            await self.play(shot())
        self.assertIsNone(self.calls[0][0])
        self.assertIsNone(self.calls[0][1]['_refresh']['root'])

    async def test_cuts(self):
        for edits,world in [({'changes':[dict(field='scene',value='River')]},None),
                            ({'changes':[dict(field='style',value='Ink')]},None),
                            ({'reset':True},None),({},dict(GAME,world='Second world')),({},dict(op='exit'))]:
            await self.submit(self.token)
            await self.play(shot(**edits),world=world)
            self.assertIsNone(self.calls[-1][0])

    async def test_invalid_screen_and_wrong_world(self):
        s=self.s
        record=director.load(s)
        for token in ('../0001','speech:../1','speech:2','speech:-1','c'*24):
            self.assertIsNone(idle.screen_tail(s,record,token))
        with patch.object(engine,'resolution',(384,384)):
            self.assertIsNone(idle.screen_tail(s,record,self.token))
        with patch.object(s,'id','other'):
            self.assertIsNone(idle.screen_tail(s,record,self.token))
        marker=self.visible.with_suffix('.handoff')
        marker.write_text(json.dumps(dict(kind='latent',size=engine.size(),sha256=refresh.digest(blob(2)))))
        self.assertIsNone(idle.screen_tail(s,record,self.token))
        await self.submit(self.token)
        await self.play(shot())
        self.assertIsNone(self.calls[0][0])

    async def test_voice_snapshot_during_asr(self):
        from app import voice
        from fastapi import WebSocketDisconnect
        from types import SimpleNamespace
        import struct
        incoming, outgoing = asyncio.Queue(), asyncio.Queue()
        ready=asyncio.Event()

        class Socket:
            query_params={}
            accept=AsyncMock()
            async def send_json(self,data):
                await outgoing.put(data)
            async def receive(self):
                data=await incoming.get()
                if data is None:raise WebSocketDisconnect()
                return dict(data,type="websocket.receive")

        async def transcribe(samples):
            await ready.wait()
            return '你开始放大招'

        s=self.s
        s.displayed='b'*24
        endpoint=next(r.endpoint for r in server.app.routes if r.path.endswith('/voice'))
        vad=SimpleNamespace(active=False,reset=lambda:None,feed=lambda pcm:pcm)
        with (patch.dict(os.environ,H3_MIC_ENABLED='1'),patch.object(voice,'MeetingVAD',lambda:vad),
              patch.object(voice,'transcribe',transcribe)):
            async with asyncio.timeout(3):
                task=asyncio.create_task(endpoint(Socket(),s.id))
                try:
                    await incoming.put(dict(text=json.dumps(dict(blocked=False,epoch=1))))
                    self.assertFalse((await outgoing.get())['blocked'])
                    await incoming.put(dict(bytes=struct.pack('<I',1)+bytes(4800*4)))
                    self.assertEqual((await outgoing.get())['phase'],'transcribing')
                    await incoming.put(dict(text=json.dumps(dict(blocked=True,epoch=2,reason='waiting',screen=self.token))))
                    self.assertTrue((await outgoing.get())['blocked'])
                    ready.set()
                    self.assertEqual((await outgoing.get())['phase'],'thinking')
                finally:
                    await incoming.put(None)
                    await task
        self.assertEqual(s.reply_parent,str(self.visible))
        await self.play(shot(action_mode='once',action='Release a burst.',conflicts_active=True))
        self.assertEqual(self.calls[0][0],(2,False))

    async def test_resume_committed_world_no_prediction(self):
        await self.submit(None)
        await self.play(shot(action_mode='ongoing',action='Run.'))
        self.assertEqual(self.calls[0][0],(1,False))


if __name__=='__main__':
    unittest.main()
