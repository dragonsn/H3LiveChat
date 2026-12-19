"""Read only the isolated Chrome replay output. Times in ms."""
from pathlib import Path
import json,statistics,math,sys,csv
if len(sys.argv)!=2:raise SystemExit('Usage: measure_network_1218.py <replay output directory>')
w=Path(sys.argv[1])
def save(path,rows):
    with path.open('w',encoding='utf8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
rows=[]
clips=[]
for f in sorted(w.glob('*-*.json')):
    if f.stem.split('-')[0] not in ('base','stage','ackonly','noidle','nolimit'):continue
    raw=json.loads(f.read_bytes())
    marks=raw['marks']
    seen=[m for m in marks if m['name']=='clip_start' and m.get('sequence')]
    first={m['sequence']:m['at_ms'] for m in reversed(seen)}
    assert not raw['errors'] and sorted(first)==list(range(533,572)),f
    assert all(m['sequence']<=n['sequence'] for m,n in zip(seen,seen[1:]))
    begin=first[533]
    frame=next(m['at_ms'] for m in marks if m['name']=='first_frame' and m.get('sequence')==533)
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
    gaps=[]
    for seq,t in sorted(first.items()):
        if seq>533:gaps.append(t-first[seq-1])
        clips.append(dict(run=f.stem,seq=seq,first_start_ms=t,start_gap_ms=gaps[-1] if gaps else None,
                          starts=sum(m['sequence']==seq for m in seen),media_gets=sum(r['seq']==seq for r in raw['requests'])))
    def count(name):return sum(m['name']==name for m in marks)
    rows.append(dict(run=f.stem,segments=len(first),first_frame_ms=frame,
                     p50_gap_ms=statistics.median(gaps),p95_gap_ms=sorted(gaps)[math.ceil(.95*len(gaps))-1],
                     gap_536_537_ms=first[537]-first[536],max_gap_ms=max(gaps),flat_events=len(flat),
                     flat_ms=sum(flat),longest_flat_ms=max(flat,default=0),
                     extra_ms=end-begin-193375,media_gets=len(raw['requests']),clip_starts=len(seen),
                     ack_retries=count('played_retry'),interruptions=count('speech_interrupted'),blob_retry=count('speech_retry'),
                     player_errors=count('player_error')))
save(w/'chrome.csv',rows)
save(w/'clips.csv',clips)
print((w/'chrome.csv').read_text('utf8'))
