"""Sensitivity analysis, not browser telemetry. Inputs are the two independent 3-step runs."""
import csv
import json
from pathlib import Path
from statistics import median
import sys

def read(base):
    folder=Path(base)
    rows=json.loads((folder/'rows.json').read_text('utf8'))
    return [[r for r in rows if r['size']==size and r['trial']] for size in ('320x512','384x640')]

def calculate(fixed,chain):
    with open('pipe_segments.csv',encoding='utf-8-sig') as f:
        hist=[r for r in csv.DictReader(f) if r['current']=='1' and r['steps']=='3' and r['frames']=='100']
    assert len(hist)==14
    low,high=read(fixed)
    assert len(low)==len(high)==2 and all(a['seed']==b['seed'] for a,b in zip(low,high))
    deltas=[b['wall_s']-a['wall_s'] for a,b in zip(low,high)]
    duration=100/24
    scenarios=[]
    for delta in (0,min(deltas),median(deltas),max(deltas)):
        ready=[float(r['request_ready_ms'])/1000+delta for r in hist]
        seg=[float(r['per_segment_ms'])/1000+delta for r in hist]
        scenarios.append(dict(added_wall_s=delta,request_to_ready_p50_s=median(ready),
                              ready_over_7s=sum(t>7 for t in ready),n=len(hist),
                              segment_p50_s=median(seg),segment_minus_duration_p50_s=median(seg)-duration))
    chains=[]
    for rows in read(chain):
        assert len(rows)==3
        for a,b in zip(rows,rows[1:]):
            assert a['tail_sha256']==b['anchor_sha256']
            # No lead trim or buffer, start playback on readiness. Do not include validation time.
            deficit=b['http_plus_post_s']-duration
            gap=max(deficit,0)
            chains.append(dict(size=b['size'],next_trial=b['trial'],http_plus_post_s=b['http_plus_post_s'],
                               overrun_s=deficit,video_gap_s=gap,prev_tail_ms=a['published_trail_ms'],
                               next_lead_ms=b['published_onset_ms'],
                               untrimmed_energy_gap_s=gap+(a['published_trail_ms']+b['published_onset_ms'])/1000))
    return dict(fixed=fixed,chain=chain,nominal_play_s=duration,paired_wall_deltas_s=deltas,
                historical_shift=scenarios,serial_no_trim=chains)

if __name__=='__main__':
    result=calculate(*sys.argv[1:])
    Path('exclusive_budget.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf8')
