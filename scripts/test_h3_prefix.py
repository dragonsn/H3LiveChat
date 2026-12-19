"""Run the actual Web patch in a disposable tree against recorded 18769 media."""
import asyncio
import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

import httpx
import numpy as np
from safetensors.numpy import load

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT/'evidence/latent-handoff'
FORK = LAB/'fork'


async def check(tmp):
    for package in ('before','app'):
        shutil.copytree(LAB/'before', tmp/package, ignore=shutil.ignore_patterns('__pycache__'))
    subprocess.run(['git','apply',str(ROOT/'patches/h3-prefix-web.patch')],cwd=tmp,check=True)
    sys.path.insert(0,str(tmp))
    os.environ['H3_PIPELINE_TIMELINE'] = str(tmp/'timing.jsonl')
    from before import media as old
    from app import media, handoff
    records=[]
    enabled=True
    tail=(FORK/'root.tail.safetensors').read_bytes()
    mp4=(FORK/'root.raw.mp4').read_bytes()
    def mock(req):
        records.append((req.method,str(req.url),req.content,req.headers.get('X-H3-Tail')))
        if req.url.path=='/health':
            return httpx.Response(200,json={'ready':True},headers={'X-H3-Handoff':'tail-v1'} if enabled else {})
        if req.method=='POST':
            return httpx.Response(200,json={'status':'completed','id':'a'})
        assert req.url.path=='/v1/videos/a/content'
        return httpx.Response(200,content=tail if req.url.params.get('variant')=='h3-tail' else mp4)
    make_client=httpx.AsyncClient
    parent=tmp/'runtime/one/0001.tail.png'
    parent.parent.mkdir(parents=True)
    out=parent.with_name('0001.attempt0.h3.mp4')
    idle=tmp/'runtime/h3idle/test/child.raw.mp4'
    idle.parent.mkdir(parents=True)
    source=str(FORK/'root.tail.png')
    p=dict(prompt='The person in <Picture 1>.',refs=[source],first_frame=source,
           audio='generate',size='320x512',frames=100)
    with patch.object(httpx,'AsyncClient',lambda **kw:make_client(transport=httpx.MockTransport(mock))):
        for mode in ('unset','off'):
            os.environ.pop('H3_HANDOFF',None)
            if mode=='off':os.environ['H3_HANDOFF']='off'
            records.clear()
            await old.render('http://test',p,out)
            prior=records.copy()
            records.clear()
            await media.render('http://test',p,out)
            assert prior==records and out.read_bytes()==mp4 and not handoff.PRIVATE.exists()
        boot=p.copy()
        handoff.bind(boot,None,'latent')
        enabled=False
        records.clear()
        try:await media.render('http://test',boot,out)
        except RuntimeError:pass
        else:raise AssertionError('old server accepted')
        assert len(records)==1
        enabled=True
        await media.render('http://test',boot,out)
        assert handoff.sidecar(parent,'latent').read_bytes()==tail
        for frames,t in ((100,32),(124,37)):
            q=dict(p,frames=frames)
            handoff.bind(q,parent,'latent')
            records.clear()
            await media.render('http://test',q,idle,priority='idle')
            post=next(r for r in records if r[0]=='POST')
            wire=json.loads(post[2])
            assert post[3]=='7' and not {'refs','first_frame','_digest','_handoff'} & wire.keys()
            buf=base64.b64decode(wire['canvas'].split(',')[1])
            x=load(buf)['video']
            assert x.shape==(24,t,32,20) and not x[:,2:].any()
            np.testing.assert_array_equal(x[:,:2],load(tail)['video'][:,-2:])
            assert handoff.context(idle.with_name('child.tail.png'),'latent',p['size'])
        for bad in (tail[:-1], b'', bytes(len(tail))):
            try:handoff.read_tail(bad,p['size'])
            except ValueError:pass
            else:raise AssertionError('invalid tail')
        try:handoff.bind(p.copy(),parent.with_name('other.tail.png'),'latent')
        except ValueError:pass
        else:raise AssertionError('missing tail')
        handoff.store(out,'video',p['size'])
        q=p.copy()
        handoff.bind(q,parent,'video')
        handoff.prepare(q)
        assert q['refs'][0].startswith('data:video/mp4;base64,') and 'first_frame' not in q
        assert '<Video 1>' in q['prompt']
    print('PASS off/unset wire, capability, recorded export, 100/124 prefix, idle, corrupt/missing parent, silent MP4')


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as directory:
        asyncio.run(check(Path(directory)))
