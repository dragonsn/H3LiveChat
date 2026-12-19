"""Validate published speech and extract first, middle, and final frames for review."""
import hashlib
import json
from pathlib import Path
import statistics
import sys

import av
import cv2
import numpy as np

root = Path(sys.argv[1]).resolve()
data = json.loads((root/'browser.json').read_bytes())
folder = root/'runtime'/data['sid']
events = [json.loads(line) for line in (folder/'events.jsonl').read_bytes().splitlines()]
checks = []
rows = []
for turn in data['rounds']:
    prev = None
    digest = None
    for segment in turn['segments']:
        seq = segment['sequence']
        stem = f'{seq:04d}'
        req = json.loads((folder/(stem+'.attempt0.h3.request.json')).read_bytes())
        assert len(list(folder.glob(stem+'.attempt*.h3.submitted.json')))==1
        assert len([e for e in events if e['event']=='render_attempt' and e['sequence']==seq])==1
        if digest:
            assert digest==segment['parent']
        tail = root/'handoff-cache'/data['sid']/(stem+'.tail.safetensors')
        digest = hashlib.sha256(tail.read_bytes()).hexdigest()
        path = folder/(stem+'.mp4')
        with av.open(str(path)) as video:
            v = video.streams.video[0]
            assert (v.width,v.height,v.average_rate,v.codec_context.name)==(320,512,24,'h264')
            assert video.streams.audio[0].codec_context.name=='aac'
            frames = [f.to_ndarray(format='bgr24') for f in video.decode(v)]
        assert len(frames)==segment['frames']
        with av.open(str(path)) as video:
            peak=max(float(np.max(np.abs(f.to_ndarray()))) for f in video.decode(audio=0))
        assert peak>0.001
        shots = np.hstack([cv2.resize(frames[i],(180,288),interpolation=cv2.INTER_AREA)
                           for i in (0,len(frames)//2,-1)])
        rows.append(shots)
        grays = [cv2.cvtColor(f,cv2.COLOR_BGR2GRAY) for f in frames]
        means = [float(f.mean()) for f in grays]
        motion = [float(cv2.absdiff(a,b).mean())/255 for a,b in zip(frames,frames[1:])]
        diagnostics = json.loads((folder/(stem+'.quality.json')).read_bytes())[0]
        quality = diagnostics['quality']
        asr = diagnostics['asr']
        item = dict(sequence=seq,enabled=turn['enabled'],anchor=segment['anchor'],steps=req['steps'],
                    job=segment['job'],render_s=segment['render_s'],total_s=segment['total_s'],
                    frames=len(frames),fps=24,size=req['size'],audio_peak=peak,
                    brightness_range=[min(means),max(means)],min_std=min(float(f.std()) for f in grays),
                    peak_mae=max(motion),seam_mae=None if prev is None else float(cv2.absdiff(prev,frames[0]).mean())/255,
                    dropped=turn['dropped'].get(str(seq)),static_s=quality['max_near_static_s'],
                    reasons=quality['reasons'],asr={k:asr[k] for k in ('expected','recognized','exact','diagnostic_error')},
                    reference=req.get('_anchor',{}).get('reference_sha256'))
        prev = frames[-1]
        checks.append(item)
        print(seq,len(frames),item['reasons'],item['dropped'],item['anchor'])
    current = [i for i in checks if i['enabled']==turn['enabled']]
    if turn['enabled']:
        refs = {i['reference'] for i in current[1:]}
        assert len(refs)==1 and None not in refs
    print('frames',sum(i['frames'] for i in current),'render median',
          statistics.median(i['render_s'] for i in current),'segment median',
          statistics.median(i['total_s'] for i in current))
report = dict(sid=data['sid'],chrome=data['chrome'],errors=data['errors'],
              speech_ends=len([m for m in data['rounds'][-1]['marks'] if m['name']=='speech_end']),
              segments=checks)
(root/'checks.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
assert cv2.imwrite(str(root/'samples.jpg'),np.vstack(rows))
