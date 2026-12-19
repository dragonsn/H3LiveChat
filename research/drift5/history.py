"""Read a fixed pair of historical chains. Store durations only, no user messages."""
from run import *
import csv,statistics
R=LIVE/'runtime'
sid='e368971f49d8'
file=R/'h3idle/events.jsonl'
events=[json.loads(l) for l in file.read_text('utf8').splitlines() if 'idle_render_' in l]
start={e['id']:e['at'] for e in events if e['event']=='idle_render_start'}
done={e['id']:e for e in events if e['event']=='idle_render_done' and e.get('session')==sid}
playing={}
ended={}
for line in (R/sid/'events.jsonl').read_text('utf8').splitlines():
    if 'media_event' not in line:continue
    for a in json.loads(line).get('items',[]):
        key=a.get('url','').split('/')[-1].split('.')[0]
        if key not in done:continue
        if a.get('media_event')=='playing':playing.setdefault(key,a['at_ms']/1000)
        if a.get('media_event')=='ended':ended.setdefault(key,a['at_ms']/1000)
rows=[]
for last in ['78faa0392205e922990ac0c2','45384afbd298f6e8234d72da']:
    seq=[]
    while last in done:
        seq.append(last)
        last=done[last]['parent']
    seq.reverse()
    for n,(a,b) in enumerate(zip(seq,seq[1:]),1):
        p,q=done[a],done[b]
        assert q['segment_index']==n+1 and q['frames']==p['frames']==119
        duration=start[b]-start[a]
        cycle=playing[b]-playing[a] if b in playing and a in playing else None
        gap=playing[b]-ended[a] if b in playing and a in ended else None
        rows.append(dict(version=p['version'],i=n,src=a,dst=b,render=p['render_s'],
            start_interval=duration,after_done=start[b]-p['at'],play_interval=cycle,player_gap=gap,
            next_render=q['render_s'],residual=cycle-q['render_s'] if cycle is not None else None))
for r in rows:print(r['version'],r['i'],*[round(v,3) if v is not None else '-' for v in list(r.values())[4:]])
with (D/'history.csv').open('w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
for k in list(rows[0])[4:]:
    x=[a[k] for a in rows if a[k]!=None]
    print(k,len(x),statistics.mean(x),statistics.median(x),min(x),max(x))
