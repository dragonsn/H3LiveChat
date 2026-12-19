"""Offline only, Python 3.11+. Run from any directory. No imports from the app."""
import csv
import json
from pathlib import Path
from statistics import mean, median

OUT = Path(__file__).resolve().parent
LIVE = OUT.parents[1] / 'releases/latent-20261214-live'
R = LIVE / 'runtime'
SID = 'e368971f49d8'


def events(path):
    with path.open('rb') as f:
        for line in f:
            if line.endswith(b'\n') and line.strip():
                yield json.loads(line)


def read(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def write(name, rows):
    with (OUT / name).open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=rows[0])
        w.writeheader()
        w.writerows(rows)


def one(xs):
    x, = xs
    return x


history = read(OUT.parent / 'drift5/history.csv')
ids = list(dict.fromkeys(x[k] for x in history for k in ('src', 'dst')))
archive = list(events(R / 'h3idle/events.jsonl'))
idle = [x for x in archive if x.get('id') in ids]
done = {k: one(x for x in idle if x['id']==k and x['event']=='idle_render_done'
               and x['session']==SID) for k in ids}
starts = {k: one(x['at'] for x in idle if x['id']==k and x['event']=='idle_render_start') for k in ids}
assert len(ids)==15 and len(history)==13
assert all(d['handoff']=='latent' and d['frames']==119 for d in done.values())
all_timing = list(events(R / 'pipeline_timeline.jsonl'))
timeline = [x for x in all_timing
            if min(starts.values())-1 <= x['start'] <= max(d['at'] for d in done.values())+1]
session = list(events(R / SID / 'events.jsonl'))

# Keep the page load containing both chains. Never mix other performance.now() origins.
batches = [e for e in session if e['event']=='browser' and e['items']]
pages = [i for i,e in enumerate(batches) if any(x['name']=='app_build' for x in e['items'])]
assert pages[:2]==[0,1]
batches = batches[pages[1]:pages[2] if len(pages)>2 else None]
items = [x for e in batches for x in e['items']]
assert len(batches)==80 and all(e['build']=='20261213-vk10-01' for e in batches)


def sec(x):
    return x['at_ms']/1000


def media(k):
    out = {}
    for x in items:
        if x['name']=='media' and x['url'].split('/')[-1]==k+'.mp4':
            out.setdefault(x['media_event'],x)
    return out


def bounds(revisions):
    down = []
    for x in items:
        if x['name']!='event_received' or x['event_revision'] not in revisions:
            continue
        sent = one(e for e in session if e['event']==x['event'] and e['revision']==x['event_revision']
                   and ('sequence' not in x or e['sequence']==x['sequence']))
        down.append(sent['at'] - sec(x))
    up = [e['at'] - max(map(sec,e['items'])) for e in batches if e['revision'] in revisions]
    print('anchors', revisions, len(down), len(up), max(down), min(up))
    return max(down), min(up)


lo,hi = bounds({0,1,2,3})
assert lo <= hi
offset = (lo+hi)/2
for rev in (2,3):
    bounds({rev})

# atime can be overwritten by unrelated readers. Freeze stat fields once, before
# any analysis of the media. Do not open the MP4, PNG, marker or model files.
snapshot = OUT/'file_times.csv'
if not snapshot.exists():
    samples = []
    for k,d in done.items():
        folder = R/'h3idle'/d['character']
        pub = (folder/(k+'.mp4')).stat()
        marker = (folder/(k+'.tail.handoff')).stat()
        latent = (LIVE/'handoff-cache/h3idle'/d['character']/(k+'.tail.safetensors')).stat()
        samples.append(dict(id=k, size=pub.st_size, mp4_access=pub.st_atime,
            marker_access=marker.st_atime, mp4_write=pub.st_mtime,
            raw_write=(folder/(k+'.raw.mp4')).stat().st_mtime,
            tail_write=(folder/(k+'.tail.png')).stat().st_mtime,
            latent_write=latent.st_mtime, marker_write=marker.st_mtime))
    write(snapshot.name, samples)
files = {r['id']:{k:float(v) for k,v in r.items() if k!='id'} for r in read(snapshot)}
assert set(files)==set(ids)


def clip(k):
    d = done[k]
    sub = json.loads((R/'h3idle'/d['character']/(k+'.raw.submitted.json')).read_bytes())
    assert sub['endpoint'].endswith(':8766/v1/videos') and sub['publish_frames']==119
    t = one(e for e in timeline if e['stage']=='idle_candidate' and e['session']==SID
            and not e['api_window'] and abs(e['end']-d['at']) < .01)
    def io(stage):
        return one(e for e in timeline if e['stage']==stage and t['start']<=e['start']<=e['end']<=t['end'])
    wire,raw = io('io_prepare_wire'),io('io_atomic_bytes')
    assert abs(raw['end']-files[k]['raw_write']) < .01
    assert abs(io('io_atomic_json')['start']-sub['at']) < .01
    assert not d['health_before']['jobs_queued'] and not d['health_before']['jobs_in_progress']
    assert d['health_after']['renders']==d['health_before']['renders']+1
    return dict(id=k,job=sub['job_id'],candidate=t['start'],start=starts[k],
                wire_in=wire['start'],wire_out=wire['end'],accepted=sub['at'],
                raw_in=raw['start'],raw_out=raw['end'],done=d['at'],render=d['render_s'])


clips = {k:clip(k) for k in ids}
web = (R/'web-8870-20261214-200209.stderr.log').read_text(encoding='utf8',errors='replace')
assert all(web.count('job='+c['job']+' ')==1 for c in clips.values())
write('clips.csv',list(clips.values()))
rows = []
for old in history:
    a,b = old['src'],old['dst']
    p,q = done[a],done[b]
    assert q['parent']==a and p['version']==q['version']==int(old['version'])
    assert q['segment_index']==p['segment_index']+1==int(old['i'])+1
    assert p['health_after']['renders']==q['health_before']['renders']
    m,n = media(a),media(b)
    c,f = clips[b],files[b]
    A,S,J,D = c['candidate'],c['start'],c['accepted'],c['done']
    X = files[a]['marker_access']
    P = sec(m['playing']) + offset
    r = dict(version=p['version'],i=p['segment_index'],src=a,dst=b,
        start_interval=S-starts[a],after_done=S-p['at'],next_render=q['render_s'],
        prev_done_play=P-p['at'],play_marker=X-P,marker_candidate=A-X,play_candidate=A-P,
        candidate_start=S-A,start_ack=J-S,candidate_ack=J-A,wire=c['wire_out']-c['wire_in'],
        wire_end_ack=J-c['wire_out'],ack_raw= c['raw_in']-J,raw_io=c['raw_out']-c['raw_in'],
        raw_pub=f['mp4_write']-c['raw_out'],pub_tail=f['tail_write']-f['mp4_write'],
        tail_latent=f['latent_write']-f['tail_write'],latent_done=D-f['latent_write'],
        tail_done=D-f['tail_write'],pub_done=D-f['mp4_write'],raw_done=D-c['raw_out'],
        correction=D-A-q['render_s'])
    if 'playing' in n:
        assert n['waiting']['rs']==0 and not n['waiting']['paused']
        W,M,C,B = [sec(n[k])+offset for k in ('waiting','loadedmetadata','canplay','playing')]
        E = sec(m['ended'])+offset
        F = f['mp4_access']
        assert D<F<W<M<=C<=B and A<E<W
        cycle = sec(n['playing'])-sec(m['playing'])
        r.update(play_interval=cycle,player_gap=sec(n['playing'])-sec(m['ended']),
            residual=cycle-q['render_s'],played=E-P,end_candidate=A-E,end_done=D-E,
            end_wait=W-E,done_access=F-D,access_wait=W-F,done_wait=W-D,
            wait_meta=M-W,meta_can=C-M,can_play=B-C,wait_play=B-W,done_play=B-D,
            outside_wait=cycle-q['render_s']-(B-W),bytes=int(f['size']),
            exposed=W-max(E,D),half_access_saving=min(W-E,(W-F)/2))
        assert abs(r['play_candidate']+r['correction']+r['done_wait']+r['wait_play']-r['residual'])<1e-6
        assert abs(r['after_done']-r['prev_done_play']-r['play_candidate']-r['candidate_start'])<1e-6
    for key in ('start_interval','after_done','play_interval','player_gap','next_render','residual'):
        assert abs(r[key]-float(old[key]))<1e-6 if old[key] else key not in r
    rows.append(r)
write('pairs.csv',rows)
full = [r for r in rows if 'residual' in r]
assert len(full)==12
middle = sorted(full,key=lambda r:r['residual'])[5:7]
print('median contributors',[(r['version'],r['i']) for r in middle],
      {k:mean(r[k] for r in middle) for k in ('play_candidate','correction','done_wait','wait_play','residual')})
print('smallest margin at low offset',min(r['done_wait']-r['play_candidate']-(hi-lo) for r in full))
print('share range',[median((r['done_wait']+delta)/r['residual'] for r in full)
                     for delta in (lo-offset,0,hi-offset)])
normal = [r for r in rows if (r['version'],r['i'])!=(55,1)]
ab = media(one(r['src'] for r in rows if r['version']==55 and r['i']==1))
assert ab['canplay']['paused']
print('paused interval',sec(ab['playing'])-sec(ab['canplay']))


def quantile(v,p):
    x = (len(v)-1)*p
    i = int(x)
    return v[i]+(v[min(i+1,len(v)-1)]-v[i])*(x-i)


def summary(group,key,v):
    v = sorted(v)
    return dict(group=group,stage=key,n=len(v),minimum=min(v),p25=quantile(v,.25),
                p50=median(v),p75=quantile(v,.75),p90=quantile(v,.90),maximum=max(v),mean=mean(v))


stats = []
for group,subset in [('paired',full),('server',rows),('server_except_pause',normal)]:
    for key in list(full[0])[4:]:
        if all(key in r for r in subset):
            stats.append(summary(group,key,[r[key] for r in subset]))
# Independent controls documented in docs/live-latent-7.md. No playback assumptions.
control = []
for sid in ('b7ebd8f2798f','e6fa969ace83'):
    chain = [e for e in archive if e['event']=='idle_render_done' and e.get('session')==sid
             and e.get('frames')==119 and e.get('handoff')=='latent']
    assert len(chain)==4
    for p,q in zip(chain,chain[1:]):
        assert q['parent']==p['id']
        t = one(x for x in all_timing if x['stage']=='idle_candidate' and x['session']==sid
                and not x['api_window'] and abs(x['end']-q['at'])<.01)
        control.append(dict(session=sid,src=p['id'],dst=q['id'],done_candidate=t['start']-p['at']))
write('control.csv',control)
stats.append(summary('qa','done_candidate',[r['done_candidate'] for r in control]))
write('stats.csv',stats)
for s in stats:
    if s['group'] in ('paired','qa') or s['stage'] in ('after_done','start_interval','prev_done_play','candidate_start','play_candidate'):
        print(s['group'],s['stage'],s['n'],*(f'{v:.6f}' for v in list(s.values())[3:]))

# Hypothetical rolling one-clip lookahead. h is a budget, NOT a measurement.
# Retain the paused transition as observed. Limit speculation to one successor
# of a pending clip. Keep each actual startup cost even if preloaded early.
def simulate(h):
    out = []
    for version in (54,55):
        chain = [r for r in full if r['version']==version]
        play = 0
        previous_play = float('-inf')
        ready = -chain[0]['prev_done_play']
        for row in chain:
            if version==55 and row['i']==1:
                start = play+row['play_candidate']
            else:
                start = max(ready,previous_play)+h
            ready = start+row['next_render']+row['correction']
            end = play+row['played']
            next_play = max(end,ready+row['done_wait'])+row['wait_play']
            out.append(dict(budget=h,version=version,i=row['i'],gap=next_play-end,
                            saved=row['player_gap']-(next_play-end)))
            previous_play,play = play,next_play
    return out


trials = []
for h in (.2,.35,.5):
    sim = simulate(h)
    trials.extend(sim)
    print('scenario',h,summary('sim','gap',[x['gap'] for x in sim]),
          summary('sim','saved',[x['saved'] for x in sim]))
write('scenario.csv',trials)
