"""Align a screen recording to its published MP4s and browser clock. Read only."""
from pathlib import Path
import argparse
import json
import subprocess

import cv2
import numpy as np
from scipy.signal import correlate

SR = 16000


def audio(path):
    raw = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(path), '-vn',
                                   '-ac', '1', '-ar', str(SR), '-f', 'f32le', '-'])
    return np.frombuffer(raw, np.float32)


def edges(samples):
    frames = samples[:len(samples)//160*160].reshape(-1, 160)
    active = np.flatnonzero(np.mean(frames**2, axis=1) > .008**2)
    return int(active[0])*10, int(active[-1]+1)*10


def stills(path):
    cap = cv2.VideoCapture(str(path))
    fps = cap.get(cv2.CAP_PROP_FPS)
    previous = None
    diffs = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        scene = cv2.resize(cv2.cvtColor(frame[166:905, 15:-15], cv2.COLOR_BGR2GRAY),
                           (96, 142), interpolation=cv2.INTER_AREA)
        if previous is not None:
            diffs.append(cv2.absdiff(previous, scene).mean()/255)
        previous = scene
    cap.release()
    runs = np.diff(np.r_[0, np.array(diffs) < .0004, 0].astype(int))
    return [[round(a/fps, 3), round(b/fps, 3)] for a, b in
            zip(np.flatnonzero(runs == 1), np.flatnonzero(runs == -1)) if b-a >= fps*.25]


def analyze(movie, session, first, last):
    recorded = audio(movie)
    events = [json.loads(s) for s in (session/'events.jsonl').read_bytes().splitlines()]
    marks = [m for e in events if e['event'] == 'browser' for m in e['items']]
    rows = []
    for seq in range(first, last+1):
        clip = session/f'{seq:04d}.mp4'
        x = audio(clip)
        onset, offset = edges(x)
        # Cross-correlate only interior dialogue so partial first/last clips match.
        start = (onset+150)*16
        ref = x[start:start+SR*2]
        corr = correlate(recorded, ref, mode='valid', method='fft')
        k = int(np.argmax(corr))
        similarity = corr[k]/(np.linalg.norm(ref)*np.linalg.norm(recorded[k:k+len(ref)]))
        if similarity < .4:
            raise ValueError(f'Unreliable alignment for {seq}: {similarity}')
        origin = round((k-start)*1000/SR)
        phone_head, phone_end = edges(recorded[max(0,origin)*16:(origin+len(x)//16)*16])
        phone_head += max(0,origin)
        phone_end += max(0,origin)
        e = next(e for e in events if e['event']=='segment' and e['sequence']==seq)
        group = [m for m in marks if m.get('sequence') == seq]
        def when(name):
            return round(next(m['at_ms'] for m in group if (m.get('media_event') or m['name'])==name))
        prepare = when('preparing')
        dur = round(e['duration']*1000)
        row = dict(seq=seq, correlation=round(float(similarity),3), bytes=clip.stat().st_size,
                   render_ms=round(e['render_s']*1000), publish_total_ms=round(e['total_s']*1000),
                   queued_before_prepare_ms=prepare-when('enqueue_received'),
                   prepare_to_metadata_ms=when('loadedmetadata')-prepare,
                   prepare_to_playing_ms=when('playing')-prepare, prepare_to_frame_ms=when('first_frame')-prepare,
                   duration_ms=dur, source_head_ms=onset, source_tail_ms=dur-offset,
                   aligned_ms=origin, phone_first_ms=phone_head, phone_last_ms=phone_end)
        if rows:
            prev = rows[-1]
            row.update(phone_gap_ms=phone_head-prev['phone_last_ms'],
                       source_gap_ms=prev['source_tail_ms']+onset,
                       extra_ms=origin-prev['aligned_ms']-prev['duration_ms'])
        rows.append(row)
    return dict(segments=rows, low_change_intervals_s=stills(movie),
                director_calls=[e['model_calls'] for e in events if e['event']=='direction'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('movie', type=Path)
    parser.add_argument('session', type=Path)
    parser.add_argument('first', type=int)
    parser.add_argument('last', type=int)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    result = analyze(args.movie, args.session, args.first, args.last)
    args.out.write_text(json.dumps(result, indent=2)+'\n', encoding='utf8')
    print(result['low_change_intervals_s'])
    for row in result['segments']:
        print(*row.values())
