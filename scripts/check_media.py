"""Independently decode delivered files; measure motion and boundary differences."""
import csv
import json
from pathlib import Path
import sys
import cv2
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from app.media import frames_from,inspect,boundary,audio_metrics

def main():
    assets=json.loads((ROOT/'characters/motion/manifest.json').read_text(encoding='utf-8'))
    checked=[]
    for key,item in assets.items():
        path=ROOT/item['url'].lstrip('/')
        frames=frames_from(path);stats=inspect(frames)
        checked.append({'asset':key,'frames':len(frames),'duration_s':len(frames)/24,
            'frame_diff_peak':stats['frame_diff_peak'],'max_near_static_s':stats['max_near_static_s'],
            'loop_boundary':boundary(frames[-1],frames[0])})
        assert stats['max_near_static_s']<2,(key,stats['max_near_static_s'])
    (ROOT/'evidence/motion-decoded-check.json').write_text(json.dumps(checked,indent=2),encoding='utf-8')
    print('Decoded',len(checked),'H3 motion clips; maximum near-static interval:',max(x['max_near_static_s'] for x in checked))
    browser=ROOT/'evidence/browser-acceptance.json'
    if not browser.exists():return
    evidence=json.loads(browser.read_text(encoding='utf-8'))
    rows=[]
    for b in evidence['report']['boundaries']:
        rows.append({k:b.get(k) for k in ['at_ms','from','to','state','from_character','to_character','peak_mae','peak_pixel','luma_peak','samples']})
    with (ROOT/'evidence/boundaries.csv').open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    cap=cv2.VideoCapture(str(ROOT/'evidence/conversation-90s.webm'))
    fps=cap.get(cv2.CAP_PROP_FPS);last=None;count=0;still_since=0.;longest=0.;diffs=[];timestamps=[]
    while True:
        ok,frame=cap.read()
        if not ok:break
        ts=cap.get(cv2.CAP_PROP_POS_MSEC)/1000;timestamps.append(ts)
        # Exclude status/captions/clock; these must not hide a frozen character.
        scene=cv2.resize(frame[:512],(96,64)).astype(np.float32)
        if last is not None:
            d=float(np.abs(scene-last).mean()/255);diffs.append(d)
            if d>=.0004:still_since=ts
            longest=max(longest,ts-still_since)
        last=scene;count+=1
    cap.release()
    interval=float(np.median(np.diff(timestamps)));duration=timestamps[-1]-timestamps[0]+interval
    record={'frames':count,'header_fps':fps,'effective_fps':count/duration,'duration_s':duration,'max_near_static_s':longest+interval,
            'method':'VFR frame presentation timestamps; header fps is not used as a clock',
            'mean_frame_difference':float(np.mean(diffs)),'peak_frame_difference':max(diffs)}
    (ROOT/'evidence/recording-independent-check.json').write_text(json.dumps(record,indent=2))
    print('Recording decode:',record)

if __name__=='__main__':main()
