"""CPU-only. Apply the Web patch in scratch and use httpx.MockTransport throughout."""
import asyncio
import base64
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import numpy as np
import safetensors.numpy as st

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / 'releases/director-20261213-live'
scratch = tempfile.TemporaryDirectory()
WORK = Path(scratch.name)
shutil.copytree(LIVE/'app', WORK/'app', ignore=shutil.ignore_patterns('__pycache__'))
subprocess.run(['git','apply','--no-index',str(ROOT/'patches/latent-handoff-web.patch')], cwd=WORK,check=True)
(WORK/'runtime').mkdir()
sys.path.insert(0,str(WORK))
from app import handoff, media, idle, director, native_worker, pipeline, timeline
from app.profiling import Trace


def baseline(module):
    spec=importlib.util.spec_from_file_location('app.old_'+module,LIVE/'app'/(module+'.py'))
    result=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


def fixture(value):
    return st.save({'video':np.full((24,2,32,20),value,dtype=np.float32)},
                   metadata={'h3_handoff':'keyframe-v1'})


SIZE='320x512'
CHAR=dict(id='qa',image='initial.png',prompt_name='Subject',prompt_identity='adult')
CLIENT=httpx.AsyncClient
URL='http://offline.invalid'
NATIVE=ROOT/'releases/latent-handoff/tela/native/handoff-test.safetensors'


class HandoffTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root=WORK/self._testMethodName
        self.folder=self.root/'runtime'/'s1'
        self.folder.mkdir(parents=True)
        self.requests=[]
        self.tail=fixture(2)
        self.supported=True
        self.cancel=False
        self.start(patch.dict(os.environ,H3_LATENT_HANDOFF='1',H3_PIPELINE_TIMELINE=str(self.root/'trace.jsonl')))
        self.start(patch.object(handoff,'ROOT',self.root))
        self.start(patch.object(director,'ROOT',self.root))
        self.start(patch.object(director,'STATE',self.root/'scratch-shot.json'))
        self.start(patch.object(httpx,'AsyncClient',lambda **kw: CLIENT(transport=httpx.MockTransport(self.reply),**kw)))

    def start(self, mock):
        self.addCleanup(mock.stop)
        return mock.start()

    def reply(self, req):
        self.requests.append(req)
        if req.url.path=='/health':
            headers={handoff.HEADER:handoff.PROTOCOL} if self.supported else {}
            return httpx.Response(200,json=dict(ready=True),headers=headers)
        if req.method=='POST':
            return httpx.Response(200,json=dict(id='vid_1',status='completed'))
        self.assertEqual(req.url.path,'/v1/videos/vid_1/content')
        if req.url.params.get('variant')=='latent-tail':
            self.cancel=True
            return httpx.Response(200,content=self.tail)
        return httpx.Response(200,content=b'MP4')

    def payload(self):
        return dict(prompt='The person in <Picture 1>. Hello',frames=100,size=SIZE,audio='generate')

    async def test_disabled_wire_bytes(self):
        os.environ.pop('H3_LATENT_HANDOFF')
        self.assertFalse(handoff.enabled())
        parent=self.folder/'0000.tail.png'
        parent.write_bytes((ROOT/'evidence/latent-ab/controlled-fixed-camera/pixel-1.tail.png').read_bytes())
        payload=dict(self.payload(),refs=[str(parent)],first_frame=str(parent))
        for module in [baseline('media'),media]:
            self.requests=[]
            await module.render(URL,payload,self.folder/'0001.attempt0.h3.mp4')
            wire=[(r.method,str(r.url),list(r.headers.raw),r.content) for r in self.requests]
            if module is media:self.assertEqual(wire,expected)
            else:expected=wire
        self.assertFalse((self.root/'cache').exists())

    async def test_two_jobs(self):
        if NATIVE.exists():self.tail=NATIVE.read_bytes()
        first=self.payload()
        handoff.bind(first,None)
        await media.render(URL,first,self.folder/'0001.attempt0.h3.mp4')
        parent=self.folder/'0001.tail.png'
        self.assertFalse(parent.exists())
        self.assertEqual(handoff.read(parent,SIZE),self.tail)
        second=dict(self.payload(),first_frame=str(parent),refs=[str(parent)])
        handoff.bind(second,parent)
        original=self.tail
        self.tail=fixture(3)
        await media.render(URL,second,self.folder/'id.raw.mp4')
        r=[r for r in self.requests if r.method=='POST'][-1]
        self.assertEqual(r.headers[handoff.HEADER],handoff.PROTOCOL)
        wire=json.loads(r.content)
        self.assertFalse({'first_frame','refs','handoff','tail_sha256'} & wire.keys())
        self.assertNotIn('<Picture',wire['prompt'])
        self.assertEqual(base64.b64decode(wire['canvas'].split(',')[1]),original)
        self.assertEqual(handoff.read(self.folder/'id.tail.png',SIZE),self.tail)
        self.assertEqual(handoff.read(parent,SIZE),original)

    async def test_old_server(self):
        self.supported=False
        payload=self.payload()
        handoff.bind(payload,None)
        with self.assertRaisesRegex(RuntimeError,'keyframe-v1'):
            await media.render(URL,payload,self.folder/'x.raw.mp4')
        self.assertEqual([r.method for r in self.requests],['GET'])

    async def test_stale(self):
        payload=self.payload()
        handoff.bind(payload,None)
        with self.assertRaises(media.Superseded):
            await media.render(URL,payload,self.folder/'x.raw.mp4',cancelled=lambda:self.cancel)
        self.assertFalse((self.root/'cache').exists())

    def test_corrupt(self):
        with self.assertRaises(ValueError):handoff.bind(self.payload(),self.folder/'old.tail.png')
        for blob in [fixture(float('nan')),fixture(1)[:-1],b'MP4']:
            with self.assertRaises(ValueError):handoff.validate(blob,SIZE)
        with self.assertRaises(ValueError):handoff.validate(fixture(1),'512x320')
        with self.assertRaises(ValueError):handoff.bind(dict(self.payload(),frames=226),None)
        out=self.folder/'x.raw.mp4'
        handoff.save(out,SIZE,fixture(1))
        payload=self.payload()
        handoff.bind(payload,self.folder/'x.tail.png')
        handoff.save(out,SIZE,fixture(2))
        with self.assertRaisesRegex(ValueError,'changed'):handoff.prepare(payload)

    async def test_idle_chain_and_legacy_key(self):
        s=SimpleNamespace(id='s1',cid='qa',closed=False,revision=1,active_render=False,
                          texts=[],pending={},reply_task=None)
        cache=self.root/'runtime/h3idle'
        cache.mkdir()
        self.start(patch.object(idle,'ROOT',self.root))
        self.start(patch.object(idle,'CACHE',cache))
        self.start(patch.object(idle.guard,'ensure',AsyncMock(return_value={})))
        self.start(patch.object(idle,'tail',lambda src,dst:dst.write_bytes(b'preview')))
        self.start(patch.object(media,'command',AsyncMock(return_value=b'0')))
        self.start(patch.object(media,'publish_video',lambda src,dst,**kw:dst.write_bytes(b'published')))
        from fastapi import FastAPI
        idle.install(FastAPI(),None,lambda cid:CHAR,{'s1':s},asyncio.Lock(),URL)
        preview=self.folder/'0001.tail.png'
        preview.write_bytes(b'preview')
        record=director.commit(0,'qa',{},preview)
        handoff.save(self.folder/'0001.attempt0.h3.mp4',SIZE,fixture(1))
        body=dict(parent='speech:1',beat='breathe')
        with patch.dict(os.environ,H3_LATENT_HANDOFF='0',H3_IDLE_SOFTEN='0'):
            import hashlib
            _,_,payload=idle.idle_request(record,CHAR,preview,'breathe')
            legacy=hashlib.sha256(b'tail-v41speech:1'+json.dumps(payload,sort_keys=True).encode()+b'preview').hexdigest()[:24]
            item=await idle.api_idle_runner(s,body)
            self.assertEqual(item['id'],legacy)
        os.environ['H3_IDLE_SOFTEN']='1'
        a=await idle.api_idle_runner(s,body)
        self.assertNotEqual(a['id'],legacy)
        self.tail=fixture(3)
        b=await idle.api_idle_runner(s,dict(parent=a['id'],beat='breathe'))
        self.assertEqual(b['parent'],a['id'])
        again=await idle.api_idle_runner(s,dict(parent=a['id'],beat='breathe'))
        self.assertEqual(b['id'],again['id'])
        wire=[json.loads(r.content) for r in self.requests if r.method=='POST']
        self.assertEqual(len(wire),3)
        for index in (1,2):
            self.assertFalse({'first_frame','refs'} & wire[index].keys())
            self.assertEqual(base64.b64decode(wire[index]['canvas'].split(',')[1]),fixture(index))
        await idle.set_anchor(s,a['id'],None)
        self.assertEqual(handoff.read(s.idle_anchor,SIZE),fixture(2))

    async def test_worker(self):
        server=SimpleNamespace(ROOT=self.root,TELA=URL,WIDTH=320,HEIGHT=512,gpu_lock=asyncio.Lock(),
                               character=lambda cid:CHAR,stamp=time.time)
        self.start(patch.dict(sys.modules,{'app.server':server}))
        self.start(patch.object(native_worker.guard,'ensure',AsyncMock(return_value={})))
        self.start(patch.object(native_worker,'record_diagnostics',AsyncMock()))
        self.start(patch.object(idle,'tail',lambda src,dst:dst.write_bytes(b'preview')))
        self.start(patch.object(pipeline,'publish',AsyncMock(return_value={'audio_onset_s':0.1})))
        picture=self.folder/'initial.png'
        picture.write_bytes(b'static')
        self.start(patch.object(native_worker.latent,'portrait_path',lambda p:picture))
        shot=dict(action='',camera='',action_mode='keep',changed=False,reset=False,edits={},fields={},conflicts_active=False)
        s=SimpleNamespace(id='s1',cid='qa',last_seen=time.time(),closed=False,done=True,sequence=0,seed=43,
             directory=self.folder,idle_anchor=None,trace=Trace(),pending={},pipeline_outstanding=set(),
             pipeline_signal=asyncio.Event(),request_at=time.time(),history=[],last_user='',diagnostic_tasks=set())
        def emit(event,**data):
            if event=='error':raise AssertionError(data)
            if event=='segment':s.closed=True
        s.emit=emit
        for seq in (1,2):
            s.closed=False
            s.revision=seq
            s.texts=deque([(seq,'你好')])
            s.directed_parts=[dict(text='你好',shot=shot)]
            s.shot_record=director.load()
            await asyncio.wait_for(native_worker.worker(s),2)
        first,second=[json.loads(r.content) for r in self.requests if r.method=='POST']
        self.assertIn('refs',first)
        self.assertIn('canvas',second)
        self.assertFalse({'refs','first_frame'} & second.keys())
        self.assertEqual(s.pending[2]['continuity'],'latent_keyframe')
        self.assertEqual(director.load()['version'],2)


if __name__=='__main__':
    try:unittest.main(verbosity=2)
    finally:
        timeline.flush()
        scratch.cleanup()
