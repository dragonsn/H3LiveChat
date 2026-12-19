"""Pair a completed isolated live run with the unmodified publish branch on its raw inputs."""
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import cv2 as cv
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT/'releases/latent-20261214-live'
OUT = ROOT/'docs/tela-postprocess'
sys.path[:0] = [str(LIVE), str(ROOT/'research/tela-survey')]
from app import media, handoff, postprocess
import score

os.environ.update(H3_SUBTITLE_REPAIR='0', H3_POSTPROCESS='0')
cv.setNumThreads(1)


def read(path):
    return json.loads(path.read_bytes())


def portrait_roi(rgb):
    """Same 80px eye alignment as the survey. Allow smaller faces for live shots."""
    faces = score.net.detect(cv.cvtColor(rgb, cv.COLOR_RGB2BGR))[1]
    if faces is None:
        return None
    face = max(faces, key=lambda f: f[2]*f[3])
    left, right, tip = face[4:10].reshape(3,2)
    dx, dy = (right-left)/80
    if not .125 < dx < 1.65:
        return None
    mat = np.float32([[dx,-dy,left[0]-60*dx+100*dy],[dy,dx,left[1]-60*dy-100*dx]])
    tx,ty = cv.transform(tip.reshape(1,1,2),cv.invertAffineTransform(mat)).ravel()
    x,y = score.x, score.y
    nose = (y>=99)&(y<=ty+2)&(np.abs(x-100-(tx-100)*(y-100)/max(ty-100,1))<=9)
    return mat,nose,score.fixed|nose


def metrics(rgb, region):
    gray = cv.cvtColor(rgb, cv.COLOR_RGB2GRAY)
    values = [gray.mean(), gray.std(), 100*(score.grad(gray)>100).mean()]
    if region is None:
        return values
    mat, nose, skin = region
    aligned = cv.warpAffine(rgb, mat, (200, 200), flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP)
    y = cv.cvtColor(aligned, cv.COLOR_RGB2GRAY)
    return values + [y[skin].mean(), 100*(y[nose]>=240).mean()]


def audio(path):
    data = subprocess.check_output(['ffmpeg','-v','error','-i',str(path),'-map','0:a:0?',
                                    '-vn','-c:a','copy','-f','adts','-'])
    return hashlib.sha256(data).hexdigest()


def compare(label):
    if label=='history':
        folder = ROOT/'qa-records/tela-post/replay'
        folder.mkdir(exist_ok=True, parents=True)
        segments = []
        parent = None
        for row in csv.DictReader((ROOT/'research/drift7/lineage.csv').open()):
            if row['arm']!='live':
                continue
            i = int(row['n'])
            raw = LIVE/'runtime/h3idle/archived-cast'/(row['token']+'.raw.mp4')
            state = folder/f'{i}.npz'
            info = media.publish_video(raw, folder/f'{i:04d}.mp4',119,skip=22,post=(parent,state))
            segments.append(dict(sequence=i,raw=raw,postprocess=info['postprocess']))
            parent = state
    else:
        run = ROOT/'qa-records/long-dialogue'/label
        browser = read(run/'browser.json')
        folder = run/'runtime'/browser['sid']
        events = [json.loads(line) for line in (folder/'events.jsonl').read_bytes().splitlines()]
        segments = [e for e in events if e['event']=='segment']
        assert len(segments)>1 and segments[-1]['final_segment']
    prev, rows, board = {}, [], []
    for seg in segments:
        i = seg['sequence']
        if label=='history':
            raw, req, target, skip = seg['raw'], {'steps':4}, 119, 22
        else:
            raw = folder/f'{i:04d}.attempt0.h3.mp4'
            req = read(raw.with_suffix('.request.json'))
            target, skip = handoff.publication(req)
        path = folder/f'{i:04d}.mp4'
        before = folder/f'{i:04d}.baseline.mp4'
        assert postprocess.paths(req, None) is None
        t = time.perf_counter()
        if not before.exists():
            media.publish_video(raw, before, target if skip or target==100 else None, skip=skip)
        off_ms = round((time.perf_counter()-t)*1000, 2)
        if label!='history':
            assert audio(path)==audio(before)
        assert seg['postprocess']['frames']==target
        if i>1:
            if label!='history':
                assert req['_digest']==read(folder/f'{i-1:04d}.tail.handoff')['sha256']
            assert seg['postprocess']['start']==segments[i-2]['postprocess']['end']
        frames = [media.frames_from(p) for p in (before,path)]
        assert all(a.shape==(target,512,320,3) for a in frames)
        scores = [[], []]
        skin = [[], []]
        for pair in zip(*frames):
            pair = [cv.cvtColor(f, cv.COLOR_BGR2RGB) for f in pair]
            try:
                region = score.roi(pair[0]) if label=='history' else portrait_roi(pair[0])
            except (TypeError, ValueError, AssertionError):
                region = None
            for j, rgb in enumerate(pair):
                data = metrics(rgb, region)
                scores[j].append(data[:3])
                if region is not None:
                    skin[j].append(data[3:])
        if label!='history' or i in (1,6,11):
            board.append(np.hstack([f[target//2] for f in frames]))
        for j, name in enumerate(('off','on')):
            seam = float(cv.absdiff(prev[name], frames[j][0]).mean()) if name in prev else None
            prev[name] = frames[j][-1]
            values = list(np.mean(scores[j], axis=0))
            values += list(np.mean(skin[j], axis=0)) if skin[j] else [None,None]
            row = dict(segment=i, mode=name, frames=target, face=len(skin[j]), steps=req['steps'],
                       **dict(zip(['Y','sigma','E100','skinY','nose_white','seam'],values+[seam])))
            rows.append(row)
            print(row, flush=True)
        print('timing', off_ms, seg['postprocess'], flush=True)
    with (OUT/f'{label}.csv').open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    cv.imwrite(str(OUT/f'{label}.jpg'), np.vstack(board))
    for name in ('off','on'):
        group = [r for r in rows if r['mode']==name]
        print(name, {k: round(group[-1][k]-group[0][k], 4) for k in ('Y','sigma','E100','skinY')
                     if group[-1][k] is not None and group[0][k] is not None},
              'nose',group[-1]['nose_white'],'seam',np.mean([r['seam'] for r in group[1:]]))


if __name__=='__main__':
    compare(sys.argv[1])

