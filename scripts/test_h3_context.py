"""Apply the paired Web patch to a disposable copy. No server or live state."""
import asyncio
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT/'releases/director-20261213-live'
PATCH = ROOT/'patches/context-18769-web.patch'


def setUpModule():
    global before, after, handoff, idle, old_idle, directory
    tmp = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(tmp.cleanup)
    temp = Path(tmp.name).resolve()
    for name in ('baseline', 'candidate'):
        d = temp/name
        (d/'runtime').mkdir(parents=True)
        (d/'app').mkdir()
        for f in (LIVE/'app').glob('*.py'):
            shutil.copy(f, d/'app')
    directory = temp/'candidate'/'runtime'
    subprocess.run(['git','apply','--no-index',PATCH],cwd=directory.parent,check=True)
    sys.path.insert(0,str(temp))
    from baseline.app import media as before, idle as old_idle
    from candidate.app import media as after, idle, handoff
    from candidate.app import native_worker
    sys.path.pop(0)


def tensor():
    a = np.arange(24*7*32*20,dtype='<f4').reshape(24,7,32,20)
    h = json.dumps({'video':dict(dtype='F32',shape=a.shape,data_offsets=[0,a.nbytes])}).encode()
    return len(h).to_bytes(8,'little') + h + a.tobytes()


def payload(p):
    return dict(prompt='The person in <Picture 1>.',refs=[str(p)],first_frame=str(p),
                size='320x512',frames=100,audio='generate')


class Test(unittest.IsolatedAsyncioTestCase):
    async def capture(self, impl, p):
        calls = []
        def reply(req):
            calls.append((req.method, req.url.raw_path, req.content, tuple(req.headers.raw)))
            if req.url.path=='/health':
                return httpx.Response(200,json={'ready':True})
            if req.method=='POST':
                return httpx.Response(202,json=dict(id='test123',status='completed'))
            return httpx.Response(200,content=tensor() if req.url.query else b'movie')
        factory = httpx.AsyncClient
        with patch.object(httpx,'AsyncClient',lambda **kw:factory(transport=httpx.MockTransport(reply),**kw)):
            result=await impl.render('http://localhost',p,directory/'raw.mp4')
        return calls, result

    async def test_off_identical(self):
        a=directory/'raw.tail.png'
        a.write_bytes(b'png')
        base=payload(a)
        with patch.dict(os.environ,{'H3_HANDOFF':'off'}):
            self.assertEqual(handoff.mode(),'off')
            old,_=await self.capture(before,base)
            new,result=await self.capture(after,base)
            self.assertEqual(old,new)
            self.assertNotIn('tail_bytes',result)
            args=({'fields':{'identity':'Woman'},'tail':'x'}, {}, a, 'breathe')
            self.assertEqual(old_idle.idle_request(*args),idle.idle_request(*args))

    async def test_cross_job(self):
        a=directory/'other.tail.png'
        a.write_bytes(b'png')
        p=payload(a)
        handoff.condition(p,a,'latent')
        calls,result=await self.capture(after,p)
        self.assertIn((b'X-H3-Tail',b'7'),calls[1][3])
        self.assertEqual(calls[-2][1],b'/v1/videos/test123/content?variant=h3-tail')
        handoff.save(a,'latent',None,result,'320x512')
        self.assertNotIn('tail_bytes',result)
        for frames,t in ((100,32),(124,37)):
            p=dict(payload(a),frames=frames)
            self.assertEqual(handoff.condition(p,a,'latent'),'latent')
            calls,_=await self.capture(after,p)
            body=json.loads(calls[1][2])
            self.assertFalse({'refs','first_frame','_context','_handoff','_digest'} & body.keys())
            raw=base64.b64decode(body['canvas'].split(',')[1])
            offset=int.from_bytes(raw[:8],'little')+8
            self.assertEqual(json.loads(raw[8:offset])['__metadata__']['h3_live_prefix_v1'],'2')
            x=np.frombuffer(raw,'<f4',offset=offset).reshape(24,t,32,20)
            np.testing.assert_array_equal(x[:,:2],handoff.read_tail(tensor(),'320x512')[:,-2:])
            self.assertFalse(x[:,2:].any())
        handoff.context_path(a,'latent').unlink()
        with self.assertRaises(ValueError): handoff.condition(payload(a),a,'latent')

    async def test_video(self):
        a=directory/'video.tail.png'
        def clip(src,dst):dst.write_bytes(b'mp4')
        with patch.object(handoff,'video_tail',clip):
            handoff.save(a,'video',None,{},'320x512')
        p=payload(a)
        handoff.condition(p,a,'video')
        calls,_=await self.capture(after,p)
        body=json.loads(calls[1][2])
        self.assertEqual(body['refs'],['data:video/mp4;base64,bXA0'])
        self.assertIn('<Video 1>',body['prompt'])
        self.assertNotIn('first_frame',body)
        self.assertEqual(len(calls),4)

    async def test_selected_anchor_two_turns(self):
        from candidate.app import native_worker as worker, director, pipeline
        from candidate.app.profiling import Trace
        from types import SimpleNamespace
        from collections import deque
        from unittest.mock import AsyncMock
        import time
        folder = directory/'testsession'
        folder.mkdir()
        image = directory/'initial.png'
        image.write_bytes(b'png')
        fields = dict(identity='An adult fairy')
        record = director.commit(0,'fairy',fields,image)
        shot = dict(fields=fields,action='',camera='',action_mode='keep',changed=False,
                    reset=False,edits={},conflicts_active=False)
        server = SimpleNamespace(ROOT=directory.parent,TELA='isolation',WIDTH=320,HEIGHT=512,
                                 gpu_lock=asyncio.Lock(),character=lambda cid:{'image':'x'},
                                 stamp=time.time)
        inputs = []
        async def fake_render(tela,p,out,*args,**kwargs):
            wire = dict(p)
            handoff.prepare(wire)
            inputs.append(wire)
            return dict(tail_bytes=tensor(),job={},http_wall_s=1,health_before={},health_after={},
                        queue_observation={'samples':[dict(status='in_progress',epoch=time.time())]})
        s = SimpleNamespace(sequence=0,directory=folder,cid='fairy',id='testsession',history=[],
                            last_user='test',seed=42,diagnostic_tasks=set(),idle_anchor=None)
        def emit(name,**info):
            if name=='error': raise AssertionError(info)
            if name=='segment':s.closed=True
        s.emit = emit
        with patch.dict(os.environ,{'H3_HANDOFF':'latent'}), \
             patch.dict(sys.modules,{'candidate.app.server':server}), \
             patch.object(worker.guard,'ensure',AsyncMock(return_value={})), \
             patch.object(after,'render',fake_render), \
             patch.object(idle,'tail',lambda src,png:png.write_bytes(b'image')), \
             patch.object(pipeline,'publish',AsyncMock(return_value={'audio_onset_s':0})), \
             patch.object(worker,'record_diagnostics',AsyncMock()):
            for i in (1,2):
                s.__dict__.update(closed=False,last_seen=time.time(),texts=deque([(i,'hello')]),
                    done=True,pipeline_outstanding=set(),pipeline_signal=asyncio.Event(),
                    revision=i,trace=Trace(),directed_parts=[dict(text='hello',shot=shot)],
                    shot_record=director.load(),request_at=time.time(),pending={})
                await asyncio.wait_for(worker.worker(s),3)
                await asyncio.gather(*s.diagnostic_tasks)
        self.assertIn('first_frame',inputs[0])
        self.assertIn('canvas',inputs[1])
        self.assertNotIn('first_frame',inputs[1])
        self.assertNotIn('refs',inputs[1])
        self.assertEqual(director.load()['version'],3)

    def test_reject(self):
        for data,size in [(tensor()[:-4],'320x512'),(tensor(),'512x320'),(tensor()[:-4]+b'\xff'*4,'320x512')]:
            with self.assertRaises(ValueError):handoff.read_tail(data,size)
        with self.assertRaises(ValueError):handoff.canvas(tensor(),'320x512',226)
        with self.assertRaises(ValueError):handoff.context_path(directory.parent/'x.png','latent')


if __name__=='__main__':
    unittest.main()

