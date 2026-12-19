"""Replay all three drift7 chains through the release encoder, using the survey's strict ROI."""
import csv
import os
from pathlib import Path
import tempfile
import time

import cv2 as cv
import numpy as np
from score_tela_scenes import (ROOT, OUT, LIVE, media, read, sha, postprocess, probe,
                              score, save_csv)


def run(work):
    rows = []
    chains = list(csv.DictReader((ROOT/'research/drift7/lineage.csv').open()))
    for arm, count in [('live', 11), ('seedA', 9), ('seedB', 8)]:
        prev = [None,None]
        parent = digest = None
        chain = [r for r in chains if r['arm']==arm]
        assert len(chain)==count
        for i, r in enumerate(chain,1):
            src = LIVE/'runtime/h3idle/archived-cast'/r['token']
            raw = src.with_suffix('.raw.mp4')
            req = read(src.with_suffix('.request.json'))
            assert i==int(r['n']) and req['_digest']==r['parent']==sha(Path(req['_context']))
            assert r['tail']==sha(LIVE/'handoff-cache/h3idle/archived-cast'/(src.name+'.tail.safetensors'))
            assert (i==1 or digest==r['parent']) and req['steps']==4 and req['frames']==141
            digest = r['tail']
            dest = work/f'{arm}-{i}.npz'
            pair = {}
            for j in (i%2,1-i%2):
                os.environ['H3_POSTPROCESS'] = str(j)
                mp4 = work/f'{arm}-{i}-{j}.mp4'
                t = time.perf_counter()
                data = media.publish_video(raw,mp4,119,skip=22,post=(parent,dest) if j else None)
                ms = (time.perf_counter()-t)*1000
                pp = data.get('postprocess') or {}
                if j:
                    assert pp['start']==(i-1)*119 and pp['end']==i*119 and pp['cuts']==0
                assert probe(mp4,24,119)==0
                pair[j] = (media.frames_from(mp4),ms,pp)
            parent = dest
            rois = [score.roi(cv.cvtColor(f,cv.COLOR_BGR2RGB)) for f in pair[0][0]]
            for j,name in enumerate(['off','on']):
                frames,ms,pp = pair[j]
                values = [score.score(cv.cvtColor(f,cv.COLOR_BGR2RGB),*region) for f,region in zip(frames,rois)]
                seam = cv.absdiff(prev[j],frames[0]).mean() if i>1 else None
                prev[j] = frames[-1].copy()
                rows.append(dict(arm=arm,n=i,mode=name,frames=len(frames),publish_ms=ms,
                    filter_ms=pp.get('ms_per_frame'),light_guard=pp.get('light_guard'),
                    **dict(zip(score.keys,np.mean(values,axis=0))),seam=seam,
                    motion=np.mean([cv.absdiff(a,b).mean() for a,b in zip(frames,frames[1:])]),
                    p95_deltaY=np.percentile(np.abs(np.diff(np.array(values)[:,0])),95)))
            print(arm,i,flush=True)
    save_csv(OUT/'history-v2.csv',rows)
    for arm in ('live','seedA','seedB'):
        for mode in ('off','on'):
            a = [r for r in rows if r['arm']==arm and r['mode']==mode]
            seam = np.mean([r['seam'] for r in a[1:]])
            print(arm,mode,*[round(a[-1][k]-a[0][k],4) for k in ['E100','skinY','sigma','E100norm','nose_grad95']],
                  round(a[-1]['nose_white'],5),round(seam,4),round(seam/np.mean([r['motion'] for r in a]),3))
    print('median elapsed ms/frame', np.median([(b['publish_ms']-a['publish_ms'])/119
                                                  for a,b in zip(rows[::2],rows[1::2])]))


if __name__=='__main__':
    os.environ.update(H3_POSTPROCESS='1',H3_HANDOFF='latent')
    postprocess.start()
    try:
        with tempfile.TemporaryDirectory() as tmp:
            run(Path(tmp))
    finally:
        postprocess.stop()
