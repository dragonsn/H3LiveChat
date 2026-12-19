"""Compare the candidate's actual fixed-seed handoffs to the archived recursive run."""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT/'releases/latent-20261214-live'
ARCHIVE = ROOT/'qa-records/tela-recursive/speech'
OUT = ROOT/'qa-records/anchor-toggle'/time.strftime('native-%Y%m%d-%H%M%S')
EXE = ROOT/'tools/live-7-anchor/build/tela.exe'
PORT = 18973
URL = f'http://127.0.0.1:{PORT}'


async def check(proc):
    from app import handoff, media
    async with httpx.AsyncClient(timeout=3, trust_env=False) as c:
        for _ in range(160):
            if proc.poll() is not None:
                raise RuntimeError('engine exited')
            try:
                if (await c.get(URL+'/health')).json()['ready']:
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(.8)
        else:
            raise TimeoutError('engine did not start')
    results = []
    reference = None
    for mode, number, parent in [('00',1,None),('00',2,'00-01'),('25',2,'00-01'),('25',3,'25-02')]:
        base = ARCHIVE/mode/f'{number:02d}'
        name = f'{mode}-{number:02d}'
        req = json.loads(base.with_suffix('.json').read_bytes())['request']
        if parent:
            path = OUT/(parent+'.safetensors')
            req.update(_context=str(path), _digest=hashlib.sha256(path.read_bytes()).hexdigest())
        if mode=='25' or number==1:
            req['_anchor'] = dict(strength=.25, reference=reference)
        result = await media.render(URL, req, OUT/(name+'.mp4'))
        data = result['tail_bytes']
        (OUT/(name+'.safetensors')).write_bytes(data)
        if number==1:
            reference = result['anchor_reference']
            x = np.fromfile(base.with_suffix('.after.bin'), '<f4').reshape(24,-1,32,20)[:,7:].astype('d')
            target = np.stack([x.mean((1,2,3)), x.std((1,2,3),ddof=1)],axis=1)
            np.testing.assert_allclose(reference, target, atol=1e-6)
        actual = handoff.read_tail(data, '320x512')
        expected = handoff.read_tail(base.with_suffix('.safetensors').read_bytes(), '320x512')
        error = float(np.abs(actual-expected).max())
        results.append(dict(name=name, max_abs_error=error, seconds=result['http_wall_s'],
                            job=result['job']['id'], tail_sha256=hashlib.sha256(actual.tobytes()).hexdigest()))
        print(results[-1], flush=True)
        (OUT/'result.json').write_text(json.dumps(results,indent=2))
        assert error < 1e-5


    if '--compare' in sys.argv:
        await compare_peak(Path(sys.argv[sys.argv.index('--compare')+1]).resolve())


async def compare_peak(folder):
    """Re-render the flagged continuation without correction using its exact parent and seed."""
    from app import handoff, media, native_worker, postprocess
    sid = json.loads((folder/'browser.json').read_bytes())['sid']
    session = folder/'runtime'/sid
    req = json.loads((session/'0008.attempt0.h3.request.json').read_bytes())
    assert req.pop('_anchor')['mode']=='apply'
    source = Path(req['_context'])
    assert source.resolve().parent == folder/'handoff-cache'/sid
    raw, output = OUT/'off-08.raw.mp4', OUT/'off-08.mp4'
    result = await media.render(URL, req, raw)
    postprocess.start()
    try:
        frames, skip = handoff.publication(req)
        await asyncio.to_thread(media.publish_video,raw,output,target=frames,skip=skip,
                                post=(source.with_suffix('.soft.npz'),OUT/'off-08.soft.npz'))
        report = dict(seed=req['seed'],parent=req['_digest'],off_job=result['job']['id'])
        for label,path in [('off',output),('on',session/'0008.mp4')]:
            info = native_worker.inspect_native(path,1)
            peak = info['frame_diff_peak']
            report[label] = dict(peak=peak,index=info['frame_differences'].index(peak),
                                 diff101=info['frame_differences'][101],reasons=info['reasons'])
        print(report,flush=True)
        (OUT/'peak.json').write_text(json.dumps(report,indent=2))
    finally:
        postprocess.stop()


async def main():
    OUT.mkdir(parents=True)
    sys.path.insert(0, str(Path(sys.argv[1]).resolve() if len(sys.argv)>1 and not sys.argv[1].startswith('--') else LIVE))
    os.environ.update(H3_PIPELINE_TIMELINE=str(OUT/'timeline.jsonl'), H3_TELA_URL=URL,
                      H3_SUBTITLE_REPAIR='0', H3_HANDOFF='latent', H3_POSTPROCESS='1')
    from app import engine, timeline
    engine.ROOT = OUT
    args = engine.args(engine.load())
    args[0], args[3] = str(EXE), f'127.0.0.1:{PORT}'
    env = dict(os.environ, COMFYUI_MODELS='D:/AI/models', TELA_MODELS=str(ROOT/'runtime/models'),
               PATH=str(LIVE/'bin') + os.pathsep + os.environ['PATH'])
    with socket.socket() as s:
        s.bind(('127.0.0.1',PORT))
    async with httpx.AsyncClient(timeout=10,trust_env=False) as c:
        async def idle():
            h = (await c.get('http://127.0.0.1:8870/api/health')).raise_for_status().json()
            assert h['active_sessions']==0 and h['tela'].get('sleeping')
        await idle()
        print(OUT,flush=True)
        with (OUT/'engine.log').open('ab') as log:
            proc = subprocess.Popen(args, cwd=OUT, env=env, stdout=log, stderr=log,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            task = asyncio.create_task(check(proc))
            try:
                while not task.done():
                    with socket.socket() as s:
                        s.settimeout(.1)
                        if s.connect_ex(('127.0.0.1',8766))==0:
                            raise RuntimeError('live engine started')
                    await asyncio.wait([task],timeout=.5)
                await task
            finally:
                if proc.poll() is None:
                    proc.terminate()
                proc.wait(timeout=15)
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)
                timeline.flush()


if __name__=='__main__':
    asyncio.run(main())
