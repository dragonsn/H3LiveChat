"""Summarise actual browser media clocks and server events. No runtime writes."""
from pathlib import Path
import csv, json, sys, statistics as st
from collections import Counter
import cv2
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'docs/stutter-buffer'
OUT.mkdir(exist_ok=True)

def dump(name,data):
    (OUT/name).write_text(json.dumps(data,ensure_ascii=False,indent=1),'utf8')

def table(name,rows):
    if rows:
        with (OUT/name).open('w',newline='',encoding='utf-8-sig') as f:
            w=csv.DictWriter(f,fieldnames=rows[0].keys())
            w.writeheader()
            w.writerows(rows)

def gaps(path):
    # Decode variable-rate MediaRecorder output on the actual presentation clock.
    import av
    hits=[];strong=[];last=None
    with av.open(str(path)) as video:
        for frame in video.decode(video=0):
            p=cv2.resize(frame.to_ndarray(format='bgr24'),(96,64),interpolation=cv2.INTER_AREA)
            error=1 if last is None else cv2.absdiff(p,last).mean()/255
            if error>.0004:hits.append(frame.time)
            if error>.002:strong.append(frame.time)
            last=p
    hits.append(frame.time)
    strong.append(frame.time)
    return dict(max_ms=round(max(np.diff(hits))*1000),sensitivity002_count=int((np.diff(strong)>=.25).sum()),
                sensitivity002_max_ms=round(max(np.diff(strong))*1000),over250_ms=[[round(x,3),round(y-x,3)] for x,y in zip(hits,hits[1:]) if y-x>=.25])

def summarize(label):
    root=ROOT/'qa-records/stutter'/label
    load=lambda path:json.loads((root/path).read_bytes())
    rows=lambda path:[json.loads(s) for s in (root/path).read_bytes().splitlines()]
    b=load('browser.json')
    sid=b['sid'];marks=b['marks']
    rec=load('evidence/playback.json')
    ev=rows(f'runtime/{sid}/events.jsonl')
    idle=rows('runtime/h3idle/events.jsonl')
    metrics=load('metrics.json')
    def find(key,**kv):
        return [m for m in marks if m['name']==key and all(m.get(k)==v for k,v in kv.items())]
    def at(key,**kv):
        a=find(key,**kv)
        return a[0]['at_ms'] if a else None
    def delta(a,b):
        return round(a-b,1) if a is not None and b is not None else None
    def median(values):
        vs=[v for v in values if v is not None]
        return round(st.median(vs),2) if vs else None
    recstart=at('recording_start')
    inputs=find('input_submit')
    ends=find('media',media_event='ended')
    starts=find('clip_start')
    samples=[s for s in b['samples'] if recstart<=s[0]<=recstart+1000*rec['duration_s']]
    holds=[];ticks=[];clock=[samples[0][0]]
    for a,z in zip(samples,samples[1:]):
        if a[-1]:holds.append((a[0],z[0]-a[0]))
        if a[1:4]!=z[1:4]:clock.append(z[0])
        ticks.append(z[0]-a[0])
    if samples[-1][0]>clock[-1]:clock.append(samples[-1][0])
    def held(a,z):return sum(d for t,d in holds if a<=t<z)
    summaries=[]
    for i,seg in enumerate([s for s in ev if s['event']=='segment']):
        seq=seg['sequence']; rev=seg['revision']
        d=next(s for s in ev if s['event']=='direction' and s['revision']==rev)
        profile=seg['profile']['spans']
        ms=lambda name: round(sum(s['duration_s'] for s in profile if s['stage']==name)*1000,1)
        t=inputs[i]['at_ms']; ff=at('first_frame',sequence=seq); audio=at('first_sound',sequence=seq)
        end=at('media',media_event='ended',sequence=seq)
        first=next((x for x in starts if x.get('id') and x['at_ms']>end),None) if end else None
        deadline=inputs[i+1]['at_ms'] if i+1<len(inputs) else samples[-1][0]
        if first and first['at_ms']>=deadline:first=None
        child=next((j for j in idle if j['event']=='idle_render_done' and j['parent']=='speech:'+str(seq) and j['version']==seg['shot_version']),None)
        ready=at('idle_ready',id=child['id']) if child else None
        render=next((j for j in idle if j['event']=='idle_render_start' and child and j['id']==child['id']),None)
        request=next((r for r in metrics if r.get('name')==f'{seq:04d}.attempt0.h3'),{})
        wall=round(seg['tela'].get('wall_ms',0),1)
        reserve=next((j for j in ev if j['event'] in ('motion_selected','playout') and j['revision']==rev),{})
        summaries.append(dict(seq=seq,submit_ms=delta(t,recstart),parse_ms=round(d['parse_s']*1000,1),
            feedback_ms=delta(at('direction_feedback',revision=rev),t),
            reserve_wait_ms=round(1000*reserve['wait_s'],1) if reserve else None,
            guard_ms=ms('gpu_guard_preflight')+ms('gpu_guard_reply'),gpu_queue_ms=ms('app_gpu_queue'),
            render_ms=round(seg['render_s']*1000,1),publish_ms=ms('publish_transcode'),audio_check_ms=ms('audio_presence_check'),
            server_ms=round(seg['request_latency_s']*1000,1),frames=seg['frames'],fps=24,
            first_frame_ms=delta(ff,t),first_sound_ms=delta(audio,t),segment_to_frame_ms=delta(ff,at('segment_received',sequence=seq)),
            held_during_wait_ms=held(t,ff) if ff else None,ended_ms=delta(end,recstart),
            start_child_ms=round((render['at']-seg['at'])*1000,1) if render else None,
            child_render_ms=round(child['render_s']*1000,1) if child else None,
            margin_ms=delta(end,ready),gap_ms=delta(first['at_ms'],end) if first else None,
            native_ms=wall,http_residual_ms=round(seg['render_s']*1000-wall,1),
            steps=request.get('steps'),native_frames=request.get('frames'),
            recording_replay_ms=round(sum(m['ms'] for m in find('replay_end') if t<=m['at_ms']<deadline),1),
            calls=d['model_calls'],tokens=d['calls'][0].get('usage',{}).get('completion_tokens')))
    items=[]
    for j in idle:
        if j['event']!='idle_render_start':continue
        k=j['id']
        result=next((r for r in idle if r.get('id')==k and r['event']!='idle_render_start'),{})
        n=at('clip_start',id=k)
        previous=next((e for e in reversed(ends) if n and e['at_ms']<n),None)
        items.append(dict(id=k,parent=j['parent'],seed=j['seed'],status=result.get('event','hangup'),
            render_ms=round(1000*result.get('render_s',result.get('elapsed_s',0)),1),fps=result.get('fps'),frames=result.get('frames'),
            start_ms=delta(n,recstart),preload_ms=delta(at('idle_ready',id=k),at('idle_json',id=k)),
            gap_ms=delta(n,previous['at_ms']) if previous and n-previous['at_ms']<5000 else None))
    table(label+'-turns.csv',summaries)
    table(label+'-idle.csv',items)
    table(label+'-waits.csv',[dict(at_s=round((r['at']-b['origin']/1000-recstart/1000),3),
        reason=r.get('reason') or r['event'],utilization=r.get('utilization'),parent=r.get('parent'),elapsed_s=r.get('elapsed_s'))
        for r in idle if r['event'] not in ('idle_render_start','idle_render_done')])
    info={k:b[k] for k in ('sid','chrome','build','prefetch','mobile','errors')}
    info.update(duration_s=rec['duration_s'],held_ms=sum(x[1] for x in holds),
        replay_ms=round(rec.get('replay_seconds',0)*1000),replays=len(find('replay_start')),
        wait12=len(find('wait_released_12s')),clock_max_ms=int(max(np.diff(clock))),tick_max_ms=max(ticks),
        clock_gaps250=sum(int(x>=250) for x in np.diff(clock)),video=gaps(root/'evidence/playback.webm'),
        media_waiting=[m for m in find('media') if m['media_event'] in ('waiting','stalled') and m.get('t',0)>.5],
        idle_deferred=dict(Counter(i['event'] for i in idle)),
        http204=sum(1 for m in metrics if m.get('status')==204),
        medians={k:median([r[k] for r in summaries]) for k in summaries[0] if k.endswith('_ms')},
        dropped=sum(max(s[4] or 0 for s in samples if s[1]==k) for k in set(s[1] for s in samples)))
    print(label,info)
    for r in summaries:print(r['seq'],r['first_frame_ms'],r['first_sound_ms'],r['margin_ms'],r['gap_ms'])
    dump(label+'-summary.json',info)
    dump(label+'-trace.json',dict(marks=marks,samples=samples,requests=metrics,ui=b.get('uiChanges')))
if __name__=='__main__':
    for name in sys.argv[1:]:summarize(name)
