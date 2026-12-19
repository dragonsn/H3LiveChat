"""Audit a completed 8870 QA chain, without starting servers or changing state."""
import base64
import csv
import hashlib
import json
from pathlib import Path
import sys

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / 'releases/latent-20261214-live'
sys.path[:0] = [str(LIVE), str(ROOT/'research/drift3')]
from app import handoff, media
import measure


def read(path):
    return json.loads(path.read_bytes())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check_canvas(request, previous):
    wire = dict(request)
    handoff.prepare(wire)
    assert not any(k.startswith('_') for k in wire)
    assert 'refs' not in wire and 'first_frame' not in wire
    data = base64.b64decode(wire['canvas'].split(',')[1], validate=True)
    n = int.from_bytes(data[:8], 'little')
    header = json.loads(data[8:8+n])
    metadata = header['__metadata__']
    assert metadata['h3_live_prefix_v1'] == '7'
    assert metadata.get('h3_live_quiet_v1') == ('22' if wire['audio']=='generate' else None)
    shape = header['video']['shape']
    assert shape == [24, {124:37,141:42}[wire['frames']], 32, 20]
    grid = np.frombuffer(data, '<f4', offset=8+n).reshape(shape)
    parent = Path(request['_context']).read_bytes()
    assert previous == digest(parent) == request['_digest']
    assert np.array_equal(grid[:, :7], handoff.read_tail(parent, request['size']))
    assert not grid[:, 7:].any()
    return digest(data)


def score(frames, job, stage, rows):
    detected = []
    for i, frame in enumerate(frames):
        try:
            crop, confidence, error = measure.align(frame)
        except ValueError:
            rows.append([job,stage,i,'','','',''])
            continue
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        y = float(gray[measure.skin].mean())
        detected.append(y)
        rows.append([job,stage,i,round(y,4),int(y<160),round(confidence,5),round(error,4)])
    return dict(total=len(frames), detected=len(detected), dark=sum(y<160 for y in detected),
                minimum=round(min(detected),3) if detected else None)


def verify(folder):
    chain = read(folder/'chain.json')
    speech = read(folder/'speech.json')
    assert len(chain)==4
    previous = speech['parent']
    token = 'speech:1'
    rows, summary = [], []
    for index, item in enumerate([speech]+chain):
        final = LIVE/item['path']
        raw = final.with_suffix('.raw.mp4' if index else '.attempt0.h3.mp4')
        submit = read(raw.with_suffix('.submitted.json'))
        request = read((final if index else raw).with_suffix('.request.json'))
        if index:
            beat = read(final.with_suffix('.json'))
            assert beat['parent'] == token and beat['id'] == item['id']
            assert beat['frames'] == 119 and beat['duration'] == 119/24
            token = beat['id']
        canvas = check_canvas(request,previous)
        assert submit['job_id']==item['job'] and submit['parent_sha256']==previous
        assert submit['prefix_steps']==7 and submit['skip_frames']==22
        assert submit['tail_header']=='7' and submit['canvas']
        previous = digest((LIVE/'handoff-cache'/final.relative_to(LIVE/'runtime')).with_suffix('.tail.safetensors').read_bytes())
        assert previous==item['tail'] and digest(final.read_bytes())==item['video_sha256']
        a,b = media.frames_from(raw),media.frames_from(final)
        assert len(a)==submit['frames']==(141 if index else 124)
        assert len(b)==submit['publish_frames']==(119 if index else 100)
        kept = a[22:] if index else np.delete(a[22:], [26,76],axis=0)
        diff = [cv2.mean(cv2.absdiff(x,y))[:3] for x,y in zip(kept,b)]
        row=dict(segment=index,job=item['job'],canvas_sha256=canvas,parent=item['parent'],tail=previous,
                 raw=score(a,item['job'],'raw',rows),published=score(b,item['job'],'published',rows),
                 mean_rgb_error=round(float(np.mean(diff)),3),file=final.name)
        summary.append(row)
        print(row,flush=True)
    with (folder/'frames.csv').open('w',encoding='utf-8',newline='') as f:
        w=csv.writer(f)
        w.writerow(['job','source','frame','skin_y','dark','confidence','rmse'])
        w.writerows(rows)
    (folder/'score.json').write_text(json.dumps(summary,indent=2),encoding='utf8')
    for row in summary[1:]:
        for stage in ('raw', 'published'):
            counts = row[stage]
            assert counts['detected'] == counts['total'], (row['job'], stage, counts)
            assert counts['dark'] == 0, (row['job'], stage, counts)
    print('PASS: four linked clips, 564 native and 476 published frames, no missed or dark faces.')


if __name__=='__main__':
    verify(ROOT/'qa-records/live-latent-7'/sys.argv[1])
