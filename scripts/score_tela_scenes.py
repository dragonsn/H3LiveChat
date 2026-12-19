"""Trace the selected parent across speech, prefetch, cuts and turns, including 16 fps."""
import csv
import hashlib
import json
from pathlib import Path
import sys
import time
import av
import cv2 as cv
import numpy as np

from score_tela_postprocess import (ROOT, OUT, LIVE, read, media, handoff, postprocess,
                                   portrait_roi, metrics, audio, score)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def probe(path, fps, frames):
    with av.open(str(path)) as movie:
        v = movie.streams.video[0]
        assert (v.width, v.height, v.frames, v.average_rate) == (320, 512, frames, fps)
        assert v.codec.name == 'h264' and v.pix_fmt == 'yuv420p'
        return len(movie.streams.audio)


def evaluate(frames, previous, region=None):
    per_frame, local, colors, motion = [], [], [], []
    if region is None:
        region = [portrait_roi(cv.cvtColor(f, cv.COLOR_BGR2RGB)) for f in frames]
    seam = cv.absdiff(frames[0], previous).mean() if previous is not None else None
    for i, (bgr, roi) in enumerate(zip(frames, region)):
        if i:
            motion.append(cv.absdiff(frames[i-1], bgr).mean())
        rgb = cv.cvtColor(bgr, cv.COLOR_BGR2RGB)
        values = metrics(rgb, roi)
        per_frame.append(values[:3])
        colors.append(cv.mean(rgb)[:3])
        if roi is not None:
            mat, nose, skin = roi
            aligned = cv.warpAffine(rgb, mat, (200,200), flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP)
            y = cv.cvtColor(aligned, cv.COLOR_RGB2GRAY)
            local.append(values[3:] + [np.percentile(score.grad(y)[nose],95)])
    gray, sigma, e100 = np.mean(per_frame, axis=0)
    sy, white, gradient = np.mean(local,axis=0) if local else (None,)*3
    r,g,b = np.mean(colors,axis=0)
    return dict(Y=gray, sigma=sigma, E100=e100, skinY=sy, nose_white=white, nose_grad95=gradient,
                valid=len(local), seam=seam, motion=np.mean(motion), red_blue=r-b,
                p95_deltaY=np.percentile(np.abs(np.diff(np.array(per_frame)[:,0])),95)), region


def save_csv(path, rows):
    with path.open('w', newline='', encoding='utf8') as f:
        w = csv.DictWriter(f, fieldnames=rows[0])
        w.writeheader()
        for row in rows:
            w.writerow({k:round(float(v),6) if isinstance(v, (float,np.floating)) else v for k,v in row.items()})


def scenes(label):
    run = ROOT/'qa-records/long-dialogue'/label
    browser = read(run/'browser.json')
    playback = read(run/'evidence/playback.json')
    folder = run/'runtime'/browser['sid']
    cache = run/'handoff-cache'
    events = [json.loads(line) for line in (folder/'events.jsonl').read_bytes().splitlines()]
    assert not [e for e in events if e['event']=='error']
    segments = [e for e in events if e['event']=='segment']
    assert segments[-1]['final_segment'] and len({e['revision'] for e in segments}) == 3
    assert not browser['errors'] and not any(m['name']=='backend_failure' for m in browser['marks'])
    assert len([m for m in browser['marks'] if m['name']=='speech_end']) == len(segments)
    manifest = read(OUT/'files.json')
    files = {f['name']:sha(run/f['name']) for f in manifest['files']}
    version, = [key for key in ('v1','v2','candidate') if all(files[f['name']]==f[key] for f in manifest['files'])]
    rows, timings, board = [], [], []
    prev = [None,None]
    last = None
    shot = 0
    end = 0
    def mark(name,seq):
        return next(m for m in browser['marks'] if m['name']==name and m.get('sequence')==seq)

    def visit(stem, event, rev):
        nonlocal shot, last, end
        is_idle = event is None
        movie = stem.with_suffix('.mp4')
        raw = stem.with_suffix('.raw.mp4' if is_idle else '.attempt0.h3.mp4')
        req = read(stem.with_suffix('.request.json') if is_idle else raw.with_suffix('.request.json'))
        info = read(stem.with_suffix('.json')) if is_idle else event
        pp = info['postprocess']
        target, skip = handoff.publication(req)
        fps = req.get('_publish_fps',24)
        if req.get('_context'):
            parent = Path(req['_context'])
            assert sha(parent)==req['_digest']
            if parent != last:
                relative = parent.relative_to(cache)
                assert relative.parts[0]=='h3idle'
                visit((run/'runtime'/relative).with_suffix('').with_suffix(''), None, rev)
            assert parent==last and end==pp['start']
        else:
            shot += 1
            assert pp['start']==0
            prev[:] = [None,None]
        last = (cache/stem.relative_to(run/'runtime')).with_suffix('.tail.safetensors')
        assert sha(last)==read(stem.with_suffix('.tail.handoff'))['sha256']
        state = postprocess.Shot(last.with_suffix('.soft.npz'))
        end = pp['end']
        assert pp['frames']==target and state.count==end and pp['cuts']==0
        assert end == pp['start']+target
        before = stem.with_suffix('.baseline.mp4')
        assert postprocess.paths(req,None) is None
        t = time.perf_counter()
        media.publish_video(raw,before,target if skip or target==100 or fps!=24 else None,skip=skip,fps=fps)
        off = round((time.perf_counter()-t)*1000,2)
        assert probe(movie,fps,target)==probe(before,fps,target)
        if not is_idle:
            assert audio(movie)==audio(before)
            pub = [s for s in info['profile']['spans'] if s['stage']=='publish_transcode'][-1]
            seq = info['sequence']
            start = mark('clip_start',seq)['at_ms']
            stop = mark('speech_end',seq)
            sound = mark('first_sound',seq)['at_ms']
            previous = mark('speech_end',seq-1) if info['segment_index']>1 else None
            timings.append(dict(n=info['sequence'],rev=rev,frames=target,steps=req['steps'],
                                publish_ms=round(1000*pub['duration_s'],2),off_replay_ms=off,
                                filter_ms=pp['ms_per_frame'],total_s=round(info['total_s'],3),
                                light_guard=pp.get('light_guard'),render_s=round(info['render_s'],3),
                                switch_ms=round(start-previous['at_ms'],1) if previous else None,
                                sound_gap_ms=round(sound-previous['last_sound_ms'],1) if previous else None,
                                duration_ms=round(stop['at_ms']-start,1)))
        values, rois = [], None
        for j, (name,path) in enumerate([('off',before),('on',movie)]):
            frames = media.frames_from(path)
            assert frames.shape==(target,512,320,3)
            data, rois = evaluate(frames,prev[j],rois)
            prev[j] = frames[-1]
            values.append(frames[target//2])
            rows.append(dict(shot=shot,rev=rev,n=info.get('sequence','idle'),mode=name,
                             fps=fps,frames=target,start=pp['start'],end=end,**data))
        if not is_idle and (info['segment_index']==1 or info['final_segment']):
            board.append(np.hstack(values))
        print(stem.name,shot,pp['start'],end,flush=True)
    for e in segments:
        visit(folder/f"{e['sequence']:04d}",e,e['revision'])
    assert shot==2
    save_csv(OUT/f'{label}.csv',rows)
    cv.imwrite(str(OUT/f'{label}.jpg'),np.vstack(board))
    summary = dict(sha256=files, version=version, recording=sha(run/'evidence/playback.webm'),
                   fallback=playback['fallback_seconds'], max_static=playback['max_static_s'],
                   dropped=max(sample[4] or 0 for sample in browser['samples']),
                   errors=browser['errors'],segments=timings)
    (OUT/f'{label}.json').write_text(json.dumps(summary,indent=2),'utf8')
    print(summary)


if __name__ == '__main__':
    scenes(sys.argv[1])
