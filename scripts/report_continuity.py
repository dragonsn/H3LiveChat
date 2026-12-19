"""Pair presented Chrome frames with server timings. No stitching or estimates of first sound."""
import csv,json,statistics as st,sys
from pathlib import Path
from itertools import groupby

ROOT=Path(__file__).resolve().parents[1]
def lines(path):
    return [json.loads(row) for row in path.read_text('utf8').splitlines() if row]
def save(out,name,rows):
    with (out/name).open('w',encoding='utf-8-sig',newline='') as stream:
        w=csv.DictWriter(stream,fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
        w.writeheader()
        w.writerows(rows)
def ms(x):
    return None if x is None else round(x,1)

def report(label):
    run=ROOT/'qa-records/flow1892'/label
    out=ROOT/'docs/stutter-flow'/label
    out.mkdir(parents=True,exist_ok=True)
    b=json.loads((run/'browser.json').read_text('utf8'))
    marks=b['marks']
    src=run/'runtime'/b['sid']
    server=lines(src/'events.jsonl')
    idles=lines(run/'runtime/h3idle/events.jsonl')
    media={d['id']:d for d in idles if d['event']=='idle_render_done'}
    media.update({d['sequence']:d for d in server if d['event']=='segment'})
    stats={e:{d['revision']:d for d in server if d['event']==e} for e in ['direction','playout','user']}
    def times(name):
        return [m['at_ms'] for m in marks if m['name']==name]
    start=times('recording_start')[0]
    samples=b['samples']
    stop=start+1000*json.loads((run/'evidence/playback.json').read_text('utf8'))['duration_s']
    samples=[s for s in samples if start<=s[0]<=stop]
    holds=[]
    for held,group in groupby(samples,key=lambda s:s[3]):
        x=list(group)
        if held:holds.append(dict(start_ms=ms(x[0][0]-start),end_ms=ms(x[-1][0]-start),
                                  span_ms=ms(x[-1][0]-x[0][0]),kind=x[0][2]))
    inputs=times('input_submit')
    rows=[]
    turns=[]
    ended=None
    for c in marks:
        if c['name']!='clip_start' or c['at_ms']>stop or not (c.get('id') or c.get('sequence')):continue
        key=c.get('id') or c.get('sequence')
        seg=media[key]
        dialogue=bool(c.get('sequence'))
        kind='speech' if dialogue else 'idle'
        t=c['at_ms']
        sample=[x for x in samples if x[1]==key and x[2]==('speech' if dialogue else 'h3idle')]
        last=next((m['at_ms'] for m in marks if m.get('media_event')=='ended' and m['at_ms']>=t
                 and (m.get('sequence')==key if dialogue else key in m['url'])),None)
        gap=ms(t-ended) if ended else None
        ended=last or (sample[-1][0] if sample else None)
        req=json.loads(((src/f'{key:04}.attempt0.h3.request.json') if dialogue else
                        (run/'runtime/h3idle'/seg['character']/(key+'.request.json'))).read_bytes())
        row=dict(kind=kind,id=key,parent=seg.get('parent'),seed=req['seed'],steps=req['steps'],size=req['size'],
                 native=req['frames'],frames=seg['frames'],fps=seg.get('fps',24),render_s=round(seg['render_s'],4),
                 start_ms=ms(t-start),ended_ms=ms(last-start) if last else None,gap_ms=gap,
                 dropped=max((x[5] or 0 for x in sample),default=0))
        if dialogue:
            rev=c['revision']
            flow=stats['playout'].get(rev,{})
            direction=stats['direction'].get(rev,{})
            submit=inputs[rev-1]
            feedback=next((m for m in marks if m['name']=='direction_feedback' and m.get('revision')==rev),None)
            def delta(event):
                found=next((m['at_ms'] for m in marks if m['name']==event and m.get('sequence')==key),None)
                return ms(found-submit) if found is not None else None
            row.update(revision=rev,submit_ms=ms(submit-start),intent=direction.get('intent'),
                       feedback_ms=ms(feedback['at_ms']-submit) if feedback else None,
                       parse_s=round(direction.get('parse_s',0),4),
                       lead_s=flow.get('lead_s'),reserve_s=flow.get('wait_s',0),total_s=round(seg['total_s'],4),
                       server_s=round(seg['request_latency_s'],4),frame_ms=delta('first_frame'),sound_ms=delta('first_sound'),
                       audio_onset_s=seg['audio_onset_s'],hold_ms=ms(sum(max(0,min(t-start,x['end_ms'])-max(submit-start,x['start_ms'])) for x in holds)))
            turns.append(row)
        rows.append(row)
    save(out,'segments.csv',rows)
    save(out,'turns.csv',turns)
    save(out,'holds.csv',holds)
    playing=set()
    stalls=[]
    for m in marks:
        if not start<=m['at_ms']<=stop or m['name']!='media':continue
        key=(m['element_id'],m['url'])
        if m['media_event']=='playing':playing.add(key)
        elif m['media_event']=='ended':playing.discard(key)
        elif m['media_event'] in ('waiting','stalled') and key in playing:stalls.append(m)
    summary=dict(label=label,session=b['sid'],chrome=b['chrome'],webkit=b.get('webkit'),voice=b.get('voice',False),mobile=b['mobile'],build=b['build'],
        direct=b.get('direct',False),motion=b.get('motion',False),
        seconds=round((stop-start)/1000,2),errors=b['errors'],turns=len(turns),clips=len(rows),
        wait12=len(times('wait_released_12s')),holds=holds,held_s=round(sum(h['span_ms'] for h in holds)/1000,3),
        dropped=sum(r['dropped'] for r in rows),
        stalls=len(stalls),yields=sum(1 for d in idles if d['event']=='idle_yielded'))
    for field,items in [('gap_ms',rows),('feedback_ms',turns),('frame_ms',turns),('sound_ms',turns),('reserve_s',turns),('parse_s',turns)]:
        arr=[x[field] for x in items if x.get(field)!=None]
        if arr:summary[field]=dict(mean=round(st.mean(arr),3),median=round(st.median(arr),3),max=max(arr))
    (out/'summary.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False),'utf8')
    (out/'browser.json').write_text(json.dumps({k:v for k,v in b.items() if k!='samples'}|dict(samples=samples,marks=[m for m in marks if m['at_ms']<=stop]),ensure_ascii=False),'utf8')
    print({k:v for k,v in summary.items() if k!='holds'})
    for row in turns:
        print([row[k] for k in ('revision','parse_s','lead_s','reserve_s','render_s','gap_ms','frame_ms','sound_ms','hold_ms')])
if __name__=='__main__':
    for label in sys.argv[1:]:report(label)
