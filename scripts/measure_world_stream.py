"""Validate time-paced Chrome runs. Keep 50 ms sampling gaps visible in the CSV."""
import csv,json,sys,statistics
from pathlib import Path

def analyze(path):
    raw=json.loads(path.read_bytes())
    marks=raw['marks']
    def events(name):
        return [m for m in marks if m['name']==name]
    releases=events('cutscene_release')
    starts=[m for m in events('clip_start') if m.get('sequence')]
    frames=[m for m in events('first_frame') if m.get('sequence')]
    finals=[m for m in events('speech_end') if m.get('final_segment')]
    assert len(finals)==1, f'Expected one complete playback in {path}'
    finish=finals[0]
    first=1 if 'server' in raw else 615
    expected=list(range(first,finish['sequence']+1))
    assert len(expected)==(3 if path.parent.name.startswith('15-') else 6),path
    assert expected==[m['sequence'] for m in starts]==[m['sequence'] for m in frames],path
    assert not raw['errors'] and not events('player_error'),path
    begin,end=starts[0]['at_ms'],finish['at_ms']
    sample=[s for s in raw['samples'] if begin<=s[0]<=end]
    flat=[]
    frozen=None
    for a,b in zip(sample,sample[1:]):
        if a[1]==b[1] and ((a[3] and b[3]) or abs(a[2]-b[2])<.001):
            if frozen is None:frozen=a[0]
        elif frozen is not None:
            if a[0]-frozen>=250:flat.append(round(a[0]-frozen))
            frozen=None
    if frozen is not None and sample[-1][0]-frozen>=250:
        flat.append(round(sample[-1][0]-frozen))
    approved=events('segment_received')
    assert [m['sequence'] for m in approved]==expected
    if path.parent.name!='old':
        assert len(releases)==1 and releases[0]['approved']>=min(3,len(expected)),path
        assert releases[0]['at_ms']>=approved[releases[0]['approved']-1]['at_ms']
        if len(expected)>3:
            assert frames[0]['at_ms']<approved[-1]['at_ms'],path
    assert sample and not flat, (path,flat)
    assert max(b[0]-a[0] for a,b in zip(sample,sample[1:]))<250,path
    return dict(case=path.parent.name,segments=len(starts),release_n=releases[0]['approved'] if releases else len(starts),
                first_frame_ms=frames[0]['at_ms'],last_ready_ms=approved[-1]['at_ms'],
                playing_before_final_ms=approved[-1]['at_ms']-frames[0]['at_ms'],
                start_ms=' '.join(str(m['at_ms']) for m in starts),
                max_gap_ms=max(b['at_ms']-a['at_ms'] for a,b in zip(starts,starts[1:])),
                flat_ms=sum(flat),flat_count=len(flat),extra_ms=round(end-begin-sum(s['duration']*1000 for s in starts)),
                sample_gap_max_ms=round(max(b[0]-a[0] for a,b in zip(sample,sample[1:]))),
                waiting=sum(m.get('media_event')=='waiting' and begin<m['at_ms']<end for m in marks),
                fallbacks=len(events('stream_fallback')),media_gets=len(raw['requests']))

if __name__=='__main__':
    root=Path(sys.argv[1])
    rows=[analyze(f) for f in sorted(root.glob('*/stage-cutscene.json'))]
    with Path(sys.argv[2]).open('w',encoding='utf8',newline='') as out:
        wr=csv.DictWriter(out,fieldnames=rows[0]);wr.writeheader();wr.writerows(rows)
    for name in sorted(set(r['case'].split('-')[0] for r in rows)):
        group=[r for r in rows if r['case'].split('-')[0]==name]
        print(name,len(group),statistics.median(r['first_frame_ms'] for r in group),
              max(r['flat_ms'] for r in group),max(r['sample_gap_max_ms'] for r in group),
              sum(r['waiting'] for r in group),sum(r['fallbacks'] for r in group))
