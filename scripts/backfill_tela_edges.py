"""One-time v1→v2 edge backfill. Dry run unless --apply. Only updates an existing matching sidecar."""
import argparse
import datetime
import hashlib
import http.client
import json
from pathlib import Path
import sys
import time

import av
import cv2 as cv
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT/'releases/latent-20261214-live'
sys.path.insert(0,str(LIVE))
from app import handoff, postprocess


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def idle():
    c = http.client.HTTPConnection('127.0.0.1',8870,timeout=12)
    try:
        c.request('GET','/api/health',headers={'Connection':'close'})
        response = c.getresponse()
        h = json.loads(response.read())
        assert response.status==200 and h['release']==LIVE.name
        assert h['postprocess']=='color-soft-v2' and h['handoff']=='latent' and not h['selftest']
        print(datetime.datetime.now().isoformat(), 'sessions',h['active_sessions'],'sleeping',h['tela'].get('sleeping'))
        return h['active_sessions']==0 and h['tela'].get('sleeping')
    finally:
        c.close()


def refresh(apply):
    if not __debug__:
        raise RuntimeError('Integrity checks require assertions')
    if apply:
        while not idle():
            time.sleep(5)
    state = LIVE/'state/current.json'
    identity = sha(state)
    cache = (LIVE/'handoff-cache').resolve()
    tail = handoff.context_path(LIVE/'runtime'/json.loads(state.read_bytes())['tail'],'latent').resolve()
    tail.relative_to(cache)
    target = tail.with_suffix('.soft.npz')
    assert not target.is_symlink()
    original = sha(target)
    old = postprocess.Shot(target)
    if old.edge_ref is not None:
        print('Statistics already present',old.count,old.edge_ref,old.edge_avg)
        return
    clips = []
    seen = set()
    while tail:
        assert tail not in seen and tail.name.endswith('.tail.safetensors')
        seen.add(tail)
        rel = tail.relative_to(cache)
        stem = (LIVE/'runtime'/rel).with_suffix('').with_suffix('')
        assert sha(tail)==json.loads(stem.with_suffix('.tail.handoff').read_bytes())['sha256']
        silent = rel.parts[0]=='h3idle'
        raw = stem.with_suffix('.raw.mp4' if silent else '.attempt0.h3.mp4')
        req = json.loads((stem.with_suffix('.request.json') if silent else raw.with_suffix('.request.json')).read_bytes())
        assert req['_handoff']=='latent'
        frames,skip = handoff.publication(req)
        clips.append((raw,frames,skip))
        tail = Path(req['_context']).resolve() if req.get('_context') else None
        if tail:
            tail.relative_to(cache)
            assert req['_digest']==sha(tail)
    shot = postprocess.Shot()
    for raw,frames,skip in reversed(clips):
        with av.open(str(raw)) as source:
            fresh = source.streams.video[0].frames-skip
            assert fresh>=frames
            drop = {round((i+.5)*fresh/(fresh-frames)) for i in range(fresh-frames)}
            completed = 0
            for i,frame in enumerate(source.decode(video=0)):
                if i<skip or i-skip in drop:
                    continue
                shot.measure(cv.cvtColor(frame.to_ndarray(format='yuv420p'),cv.COLOR_YUV2BGR_I420))
                completed += 1
            assert completed==frames
            print('frames',frames,'count',shot.count,'cuts',shot.cuts,'reference',shot.edge_ref,'average',shot.edge_avg)
    assert shot.count==old.count and shot.edge_ref is not None
    assert np.array_equal(shot.reference,old.reference) and np.array_equal(shot.previous,old.previous)
    print('state',identity,'v1',original,'color and previous frame exactly equal')
    if not apply:
        return
    backup = ROOT/'qa-records/tela-recursive/sidecar-backups'/(original+'.npz')
    backup.parent.mkdir(parents=True,exist_ok=True)
    if not backup.exists():
        with backup.open('xb') as f:
            f.write(target.read_bytes())
    assert sha(backup)==original
    assert idle() and sha(state)==identity and sha(target)==original
    shot.save(target)
    saved = postprocess.Shot(target)
    assert (saved.count,saved.edge_ref,saved.edge_avg)==(old.count,shot.edge_ref,shot.edge_avg)
    assert np.array_equal(saved.reference,old.reference) and np.array_equal(saved.previous,old.previous)
    assert sha(state)==identity
    print('verified v2',sha(target),'state unchanged',identity)


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply',action='store_true')
    refresh(parser.parse_args().apply)
