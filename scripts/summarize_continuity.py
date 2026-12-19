"""Derive the on-screen timeline from real clip ownership, never from render throughput."""
import csv,json,statistics,sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT/'qa-records/continuity'
REPORT = ROOT/'docs/continuity-4090'
def events(file):
    return [json.loads(line) for line in file.read_bytes().splitlines()]

def export(name,rows):
    with (REPORT/name).open('w',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

def summarize(label):
    base=DATA/label
    meta=json.loads((base/'browser.json').read_bytes())
    marks=meta['marks']
    def find(name,**fields):
        return [m for m in marks if m['name']==name and all(m.get(k)==v for k,v in fields.items())]
    t0=find('recording_start')[0]['at_ms']
    session=base/'runtime'/meta['sid']
    log=events(session/'events.jsonl')
    idle=events(base/'runtime/h3idle/events.jsonl')
    completed={m['id']:m for m in idle if m['event']=='idle_render_done'}
    shots={m['sequence']:m for m in log if m['event']=='segment'}
    def by_rev(name,rev):
        return next((x for x in log if x['event']==name and x['revision']==rev),{})
    def rel(m):
        return round((m['at_ms']-t0)/1000,4)
    clips=[]
    gaps=[]
    last_end=None
    for m in find('clip_start'):
        seq=m.get('sequence')
        token=m.get('id')
        start=m['at_ms']
        if not seq and not token:
            if m.get('motion')=='tail-breathe':
                last_end=start if last_end is None else min(start,last_end)
            continue
        key=f'speech:{seq}' if seq else token
        data=shots[seq] if seq else completed[token]
        url=key if seq else token+'.mp4'
        relevant=[e for e in find('media') if (e.get('sequence')==seq if seq else e.get('url','').endswith(url))]
        ended=next((e['at_ms'] for e in relevant if e.get('media_event')=='ended'),None)
        gap=max(0.,start-last_end) if last_end is not None else 0.
        if last_end is not None:gaps.append((last_end,start,gap))
        request=json.loads((session/f'{seq:04d}.attempt0.h3.request.json' if seq else
                       base/'runtime/h3idle'/m['character']/(token+'.request.json')).read_bytes())
        clips.append(dict(clip=key,start_s=rel(m),ended_s=round((ended-t0)/1000,4) if ended else '',
                          gap_before_ms=round(gap,1),version=data.get('shot_version',data.get('version')),
                          parent=data.get('parent'),frames=data['frames'],fps=data.get('fps',24),
                          steps=request['steps'],size=request['size'],seed=request['seed'],
                          render_s=round(data['render_s'],4),duration_s=round(data['duration'],4),
                          wait_after_start=sum(e.get('media_event') in ('waiting','stalled') and
                            start<e['at_ms']<(ended or float('inf')) for e in relevant)))
        last_end=ended
    turns=[]
    for i,(m,seg) in enumerate(zip(find('input_submit'),shots.values()),1):
        seq=seg['sequence']
        rev=seg['revision']
        at=m['at_ms']
        def delta(name,**kwargs):
            item=find(name,**kwargs)
            return round((item[0]['at_ms']-at)/1000,4) if item else None
        pick=by_rev('motion_selected',rev) or by_rev('playout',rev)
        direction=by_rev('direction',rev)
        start=find('clip_start',sequence=seq)[0]['at_ms']
        turns.append(dict(turn=i,command=by_rev('user',rev).get('text'),input_s=rel(m),
          parse_s=round(direction['parse_s'],4),feedback_s=delta('direction_feedback',revision=rev),
          reserve_s=round(pick.get('wait_s',0),4),lead_s=round(pick['available_s'],4) if 'available_s' in pick else '',
          lead_before_wait_s=round(pick['lead_s'],4) if 'lead_s' in pick else '',
          first_response_byte_s=round(direction['calls'][0]['first_response_byte_s'],4)
             if direction.get('calls') and direction['calls'][0].get('first_response_byte_s') is not None else '',
          render_s=round(seg['render_s'],4),prepare_s=round(seg['total_s'],4),
          ready_s=round(seg['request_latency_s'],4),first_frame_s=delta('first_frame',sequence=seq),
          first_sound_s=delta('first_sound',sequence=seq),
          input_gap_ms=round(sum(max(0,min(b,start)-max(a,at)) for a,b,_ in gaps),1),
          wait12=bool(find('wait_released_12s',revision=rev))))
    export(label+'-clips.csv',clips)
    export(label+'-turns.csv',turns)
    info={k:meta.get(k) for k in ('sid','build','origin','prefetch','chrome','errors','throttled','microphone')}
    info['marks']=[m for m in marks if m['name']!='heartbeat' and m.get('media_event')!='timeupdate']
    (REPORT/(label+'.json')).write_text(json.dumps(info,ensure_ascii=False,indent=1),'utf8')
    print(label,len(turns),'turns',len(clips),'clips',len(find('wait_released_12s')),'timer',meta['errors'])
    for t in turns:print(list(t.values()))
    print('all gaps', [round(g,1) for a,b,g in gaps])
    for col in ('feedback_s','reserve_s','first_frame_s','first_sound_s','input_gap_ms'):
        values=[r[col] for r in turns if r[col] is not None]
        if values: print(col,'min / median / max / sum',*[round(x,4) for x in (min(values),statistics.median(values),max(values),sum(values))])

if __name__=='__main__':
    REPORT.mkdir(exist_ok=True,parents=True)
    for label in sys.argv[1:]:
        summarize(label)
