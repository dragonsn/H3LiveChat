"""Offline checks on private MP4s. No server, GPU or app imports."""
import csv
import json
import re
import sys
from pathlib import Path
import cv2
import numpy as np
import sherpa_onnx
import bench
from chain_probe import ffmpeg
from audio_audit import measure_track

def load(path):
    return json.loads(path.read_text('utf8'))

def normal(txt):
    return ''.join(c for c in re.sub(r'<\|.*?\|>','',txt) if c.isalnum()).lower()

def audit(src,expected,rec):
    raw=ffmpeg('-i',src,'-vn','-ac','1','-ar','16000','-f','f32le','pipe:1')
    samples=np.frombuffer(raw,np.float32)
    assert np.isfinite(samples).all()
    stream=rec.create_stream()
    stream.accept_waveform(16000,samples)
    rec.decode_stream(stream)
    transcript=stream.result.text
    onset,quiet,trail=measure_track(src)
    assert onset is not None
    cap=cv2.VideoCapture(str(src))
    frames=[]
    while True:
        ok,frame=cap.read()
        if not ok: break
        frames.append(cv2.resize(frame,(128,80)))
    cap.release()
    assert len(frames)==107
    diff=[sum(cv2.mean(cv2.absdiff(a,b))[:3])/(3*255) for a,b in zip(frames,frames[1:])]
    longest=current=0
    for d in diff:
        current=current+1 if d<.0004 else 0
        longest=max(longest,current)
    return dict(onset_ms=onset,quiet_ms=quiet,trail_ms=trail,expected=expected,recognized=transcript,
                exact=normal(transcript)==normal(expected),peak_diff=max(diff),peak_frame=int(np.argmax(diff))+1,
                last_diff=diff[-1],static_s=(longest+1)/24)

def main(paths):
    model=bench.ROOT/'releases/director-20261213-live/runtime/asr'
    rec=sherpa_onnx.OfflineRecognizer.from_sense_voice(model=str(model/'model.int8.onnx'),
        tokens=str(model/'tokens.txt'),num_threads=4,use_itn=False,language='zh',provider='cpu')
    out=[]
    for base in paths:
        spec=load(base/'plan.json')
        rows=load(base/'rows.json')
        assert len(spec['jobs'])==len(rows)
        for r,j in zip(rows,spec['jobs']):
            folder=base/r['size']
            stem=folder/f"{r['trial']:02d}-{r['role']}"
            job=load(stem.with_suffix('.json'))
            wire=j['wire']
            assert wire['seed']==r['seed'] and wire['size']==job['job']['size']==r['size']
            assert job['before']['renders']==r['trial']==job['after']['renders']-1
            assert job['job']['frames']==107 and job['job']['status']=='completed'
            assert job['job']['tela']['wall_ms']/1000==r['wall_s']
            assert not any(job['after']['residency'][k] for k in ['degraded_reason','spill_bytes','heap_parks','aux_evictions'])
            assert r['streamed_blocks']=='0/50' and r['heap_parks']==r['text_evictions']=='0'
            assert r['schedule_logged'] and r['reencoded']
            with stem.with_suffix('.csv').open() as f: nv=list(csv.DictReader(f))
            with stem.with_suffix('.pdh.csv').open() as f: pd=list(csv.DictReader(f))
            assert [x['epoch'] for x in nv]==[x['nvml_epoch'] for x in pd]
            assert max(int(x['used_MiB']) for x in nv)==r['peak_board_MiB']
            assert max(int(x['dedicated_B']) for x in pd)/2**20==r['peak_dedicated_MiB']
            assert max(r['pdh_gap_ms'],r['max_sample_interval_ms'])<200
            expected=wire['prompt'].split('[Chinese] ')[1].split('</d>')[0]
            row=dict(run=base.name,arm=spec['arm'],size=r['size'],trial=r['trial'],samples=len(nv),
                     **audit(stem.with_suffix('.mp4'),expected,rec))
            out.append(row)
            print(base.name,r['size'],r['trial'],row['exact'],normal(row['recognized']),round(row['peak_diff'],4))
    with (bench.OUT/'exclusive_qa.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,list(out[0]))
        w.writeheader()
        w.writerows(out)
if __name__=='__main__':
    main([Path(p) for p in sys.argv[1:]])
