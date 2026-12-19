"""Read only the isolated Chrome replay output. Times in ms."""
from pathlib import Path
import json,statistics,math,sys,csv
import argparse
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("out",type=Path)
parser.add_argument("files",nargs="+",type=Path)
args=parser.parse_args()
args.out.mkdir(parents=True,exist_ok=True)
def save(path,rows):
    with path.open('w',encoding='utf8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
rows=[]
clips=[]
recoveries=[]
gets=[]
schedule=json.loads((Path(__file__).resolve().parents[1]/'docs/stutter-network-20261218/schedule.json').read_text('utf8'))
ready={e['sequence']:round(t*1000) for t,e in schedule if e['event']=='segment'}
for f in sorted(args.files):
    run=f.parent.name+'-'+f.stem
    directed=f.stem.endswith('-cutscene')
    seq0,n=(615,6) if directed else (533,39)
    if directed:
        table=json.loads((Path(__file__).resolve().parents[1]/'docs/stutter-network-20261218/deep/cutscene.json').read_text('utf8'))
        ready.update({e['sequence']:round(t*1000) for t,e in table if e['event']=='segment'})
    raw=json.loads(f.read_bytes())
    marks=raw['marks']
    for r in raw['requests']:
        gets.append(dict(run=run,seq=r['seq'],server_get_ms=round(r['request']*1000),
                         built_ms=round(r['send']*1000) if 'send' in r else None,
                         fragmented=r['mse'],client_opt_in=r.get('opt_in'),paced_route=r.get('paced'),
                         range=r['byte_range'],status=r.get('status'),req_headers_B=r.get('req_headers'),
                         res_headers_B=r.get('res_headers'),declared_B=r.get('size')))
    incident=None
    for m in marks:
        name=m['name']
        if name not in ('connection_retry','connection_restored','media_grace','speech_resume',
                        'speech_interrupted','speech_resumed','played_retry','stream_fallback','speech_retry'):
            continue
        if name in ('media_grace','connection_retry') and incident is None:incident=m['at_ms']
        restored_ms=None
        if name=='connection_restored' and incident is not None:
            restored_ms=m['at_ms']-incident
            incident=None
        recoveries.append(dict(run=run,event=name,at_ms=m['at_ms'],seq=m.get('sequence'),
                               grace_ms=m.get('delay_ms'),offset=m.get('offset'),total=m.get('total'),
                               reconnect_ms=restored_ms))
    seen=[m for m in marks if m['name']=='clip_start' and m.get('sequence')]
    first={m['sequence']:m['at_ms'] for m in reversed(seen)}
    assert not raw['errors'] and sorted(first)==list(range(seq0,seq0+n)),f
    assert all(m['sequence']<=other['sequence'] for m,other in zip(seen,seen[1:]))
    begin=first[seq0]
    frame=next(m['at_ms'] for m in marks if m['name']=='first_frame' and m.get('sequence')==seq0)
    end=next(m['at_ms'] for m in marks if m['name']=='speech_end' and m['final_segment'])
    samples=[i for i in raw['samples'] if begin<=i[0]<=end]
    flat=[]
    freeze=None
    # A held last frame counts across a source reset. Native starts and
    # disconnects can have no waiting event while no video time advances.
    for prev,cur in zip(samples,samples[1:]):
        if prev[1]==cur[1] and (prev[3] and cur[3] or abs(cur[2]-prev[2])<.001):
            if freeze is None:freeze=prev[0]
        elif freeze is not None:
            if prev[0]-freeze>=250: flat.append(round(prev[0]-freeze))
            freeze=None
    if freeze is not None and samples[-1][0]-freeze>=250:
        flat.append(round(samples[-1][0]-freeze))
    gaps=[]
    elapsed=[]
    restored=next((m['at_ms'] for m in marks if m['name']=='connection_restored'),None)
    lost=next((m['at_ms'] for m in marks if m['name'] in ('media_grace','connection_retry')),None)
    for seq,t in sorted(first.items()):
        if seq>seq0:gaps.append(t-first[seq-1])
        net=[n for n in raw["network"] if int(n[0].split('.')[0])==seq]
        req=[r for r in raw["requests"] if r['seq']==seq]
        dm=next((m for m in marks if m['name']=='speech_download' and m.get('sequence')==seq),{})
        span=round(max(n[3] for n in net)-min(n[1] for n in net)) if net else None
        if span is not None:elapsed.append(span)
        clips.append(dict(run=run,seq=seq,ready_ms=ready[seq],fetch_ms=round(min(n[1] for n in net)) if net else None,
                          get_at_server_ms=round(req[0]['request']*1000) if req else None,
                          response_built_ms=round(1000*req[0]['send']) if req and 'send' in req[0] else None,
                          server_timing=dm.get('server_timing'),headers_ms=dm.get('headers_ms'),
                          body_ms=dm.get('body_ms'),decoder_queue_ms=dm.get('decoder_queue_ms'),
                          bytes=dm.get('bytes'),consumed_ms=dm.get('at_ms'),resource_span_ms=span,
                          first_start_ms=t,start_gap_ms=gaps[-1] if gaps else None,
                          starts=sum(m['sequence']==seq for m in seen),media_gets=len(req),
                          requests=' '.join((r.get('byte_range') or 'full')+'@'+str(r.get('status','aborted')) for r in req)))
    def count(name):return sum(m['name']==name for m in marks)
    rows.append(dict(run=run,segments=len(first),first_frame_ms=frame,
                     p50_gap_ms=statistics.median(gaps),p95_gap_ms=sorted(gaps)[math.ceil(.95*len(gaps))-1],
                     gap_536_537_ms=None if directed else first[537]-first[536],max_gap_ms=max(gaps),flat_events=len(flat),
                     flat_ms=sum(flat),longest_flat_ms=max(flat,default=0),
                     extra_ms=end-begin-n*119000//24,media_gets=len(raw['requests']),clip_starts=len(seen),
                     ack_retries=count('played_retry'),interruptions=count('speech_interrupted'),blob_retry=count('speech_retry'),
                     player_errors=count('player_error'),resumes=count('speech_resume'),
                     first_reconnect_ms=restored-lost if lost and restored else None,
                     span_p50_ms=statistics.median(elapsed),span_max_ms=max(elapsed),
                     max_sample_gap_ms=round(max(b[0]-a[0] for a,b in zip(samples,samples[1:])))))
save(args.out/'runs.csv',rows)
save(args.out/'downloads.csv',clips)
save(args.out/'gets.csv',gets)
if recoveries:save(args.out/'recoveries.csv',recoveries)
print((args.out/'runs.csv').read_text('utf8'))
