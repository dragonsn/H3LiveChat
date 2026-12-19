"""Summarize browser Web Audio, presentation and live render timings for one turn."""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parents[1]


def load(path):
    return json.loads(path.read_bytes())


def summarize(label):
    root = ROOT/'qa-records/long-dialogue'/label
    b = load(root/'browser.json')
    rec = load(root/'evidence/playback.json')
    session = root/'runtime'/b['sid']
    events = [json.loads(line) for line in (session/'events.jsonl').read_bytes().splitlines()]
    direction = next(e for e in events if e['event']=='direction')
    marks = b['marks']
    start = next(m['at_ms'] for m in marks if m['name']=='input_submit')
    rows = []
    for e in events:
        if e['event']!='segment':
            continue
        i = e['sequence']
        def mark(key):
            return next(m for m in marks if m['name']==key and m.get('sequence')==i)
        def local(ext):
            return load(session/f'{i:04d}.{ext}')
        raw = local('attempt0.h3.request.json')
        job = local('attempt0.h3.submitted.json')
        qc = local('quality.json')[0]
        if i>1:
            assert job['parent_sha256']==load(session/f'{i-1:04d}.tail.handoff')['sha256']
            assert job['prefix_steps']==7 and job['skip_frames']==22
        a = mark('clip_start')['at_ms']
        sound = mark('first_sound')['at_ms']
        end = mark('speech_end')
        seam = next(m for m in marks if m['name']=='boundary' and m['to']==i)
        rows.append(dict(sequence=i, text=e['text'], recognized=qc['asr']['recognized'],
            estimated_s=e.get('estimated_s'), render_s=round(e['render_s'],3), total_s=round(e['total_s'],3),
            ready_ms=round(mark('segment_received')['at_ms']-start,1), start_ms=round(a-start,1),
            first_frame_ms=round(mark('first_frame')['at_ms']-start,1), sound_ms=round(sound-start,1),
            last_sound_ms=round(end['last_sound_ms']-start,1),end_ms=round(end['at_ms']-start,1),
            switch_ms=round(a-start-rows[-1]['end_ms'],1) if rows else None,
            sound_gap_ms=round(sound-start-rows[-1]['last_sound_ms'],1) if rows else None,
            peak_mae=round(seam['peak_mae'],5), frames=e['frames'], steps=raw['steps'], seed=raw['seed'],
            job=job['job_id'], prefix=job['prefix_steps'],action=e['director_prompt']['action_source'],
            parent_sha256=job.get('parent_sha256'), diagnostics=qc['quality']['reasons']))
    result = dict(sid=b['sid'], chrome=b['chrome'], errors=b['errors'], idle_prefetch=b['prefetch'],
        prompt=next(e['text'] for e in events if e['event']=='user'),
        director_s=round(direction['parse_s'],3),model_calls=direction['model_calls'],
        playback_s=round((rows[-1]['end_ms']-rows[0]['start_ms'])/1000,3),
        first_sound_s=round(rows[0]['sound_ms']/1000,3), fallback_s=round(rec['fallback_seconds'],3),
        max_static_s=round(rec['max_static_s'],3), dropped=max(x[4] or 0 for x in b['samples']),
        segments=rows)
    out=ROOT/'docs/long-dialogue'/f'{label}.json'
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n','utf8')
    print(label,{k:v for k,v in result.items() if k!='segments'})
    for row in rows:
        print(*(row[k] for k in ('sequence','render_s','total_s','start_ms','sound_ms','switch_ms','sound_gap_ms','peak_mae','text','recognized')))


if __name__=='__main__':
    for label in sys.argv[1:]:
        summarize(label)
