"""CPU scoring of native exports. No live jobs, no writes outside drift9."""
import sys, json, re
from replay import ROOT, OLD, PARENT, LOCK, PREFIX, setup, locked, r
setup(ROOT)
import tables as t
import measure
import numpy as np

RUNS = {'lock': (ROOT, LOCK), 'lockB': (ROOT/'B', PREFIX)}
FULL = 'Y sigma E100 E100norm'.split()
FACE = ('skinY white240 nose_white nose_p99 R_B R_G skinS fh_white fh_p99 skinE100 '
        'E_out eye_x eye_y eye_px eye_angle shift scale_pct nose_grad95').split()

def history(folder, n):
    return r.read(folder/f'jobs/ref{n}.history.json')

def clip(folder, h, key):
    node = h['outputs'][{'raw':'373', 'join':'374'}[key]]
    name = next(v[0]['filename'] for v in node.values()
                if isinstance(v, list) and v and isinstance(v[0], dict) and 'filename' in v[0])
    return folder/'lab/output'/name

def verify(arm, folder, lock):
    if not (folder/'jobs/ref1.history.json').exists(): return
    source = OLD/'lab/input/I2.mp4'
    assert r.sha(source) == PARENT
    logs = (folder/'comfy.log').read_text('utf8', errors='replace').split('got prompt')
    latent = None
    for n in range(1,11):
        path = folder/f'jobs/ref{n}.history.json'
        if not path.exists(): break
        h = history(folder,n)
        assert h['status']['status_str'] == 'success'
        orig = r.read(OLD/f'jobs/ref{n}.api.json')
        g = r.read(folder/f'jobs/ref{n}.api.json')
        assert h['prompt'][2] == g == (locked(orig,lock) if lock else orig)
        a = g['328']['inputs']
        assert a['seed_video'] == a['seed_ref_video'] == ['375',3]
        assert r.sha(folder/'lab/input'/g['264']['inputs']['file']) == r.sha(source)
        if latent:
            assert g['356']['inputs']['latent_file'] == latent.name and a['seed_latent']==['356',0]
        else:
            assert '356' not in g
        prev = latent
        latent = folder/'lab/output/h3_latents'/h['outputs']['355']['text'][0]
        data = latent.read_bytes()
        shape = json.loads(data[8:8+int.from_bytes(data[:8],'little')])['video']['shape']
        assert shape[2] == 37
        log = next(x for x in logs if 'Saved AV latent: '+latent.name in x)
        assert all(s in log for s in ['Native Guide window: 22 frames', '158 bypass adapters',
                                      '50 int8 fc2 via merge','is_injected=True'])
        if prev: assert 'Chaining from the previous render' in log and '7 tokens (~22 frames)' in log
        elapsed = float(re.search(r'Prompt executed in ([0-9.]+)',log).group(1))
        health = h['live_before']
        assert health['ready'] and health['jobs_in_progress']==health['jobs_queued']==0
        raw, pub = [clip(folder,h,k) for k in ('raw','join')]
        s, x, y = map(t.length,(source,raw,pub))
        assert x==124 and 8<=s+x-y<=42
        yield dict(arm=arm,step=n,job=h['prompt'][1],source=r.sha(source),raw=r.sha(raw),join=r.sha(pub),
                   parent_latent=r.sha(prev) if prev else '',latent=r.sha(latent),
                   prompt_sha=t.digest(a['prompt']),base_sha=t.digest(t.prompt),seed=g['343']['inputs']['seed'],
                   source_frames=s,cut=y-x,drop=s+x-y,net=y-s,total=y,seconds=h['seconds'],
                   execution=elapsed,history_sha=r.sha(path),file=pub.name)
        source = pub

def load(arm, folder, m):
    n = m['step']
    h = history(folder,n)
    pub = clip(folder,h,'join')
    raw = clip(folder,h,'raw')
    return (t.cache(f'{arm}_{n}',pub,m['source_frames']),
            t.cache(f'{arm}_{n}_raw',raw,m['drop']))

def collect():
    meta = list(t.verify_live())
    old = t.rows(OLD/'settings.csv')
    assert all(m['published_sha']==next(s['published_sha'] for s in old
               if s['arm']=='live' and s['label']==m['label']) for m in meta)
    t.write('live.csv',meta)
    data = {}
    for n in range(2,12):
        z = t.cache(f'live_{n}',r.live(n))
        assert len(z)==119
        if n==2: parent=z
        else: data.setdefault(('live','net'),[]).append(z)
    runs = []
    for arm, (folder,lock) in {'ref8':(OLD,None),**RUNS}.items():
        current = list(verify(arm,folder,lock))
        runs.extend(current)
        for m in current:
            net,raw = load(arm,folder,m)
            assert len(net)==len(raw)==m['net']
            data.setdefault((arm,'net'),[]).append(net)
            data.setdefault((arm,'raw'),[]).append(raw)
        if len(current)==10:
            final = t.cache(arm+'_final',clip(folder,history(folder,10),'join'))
            assert len(final)==current[-1]['total']
            data[arm,'final']=[final[m['source_frames']:m['total']] for m in current]
    assert len(set(m['job'] for m in runs)) == len(runs)
    t.write('settings.csv',runs)
    return parent,data

def tag(rows, anchor):
    for f in rows:
        f['ok'] = int(t.valid(f))
        f['center'] = int(t.centered(f))
        f['stable'] = 0
        if f['ok']:
            f['shift'] = np.hypot(f['eye_x']-anchor['eye_x'],f['eye_y']-anchor['eye_y'])
            f['scale_pct'] = 100*(f['eye_px']/anchor['eye_px']-1)
            f['stable'] = int(f['shift']<=16 and abs(f['scale_pct'])<=10)

def stats(seq):
    face = [f for f in seq if f['ok']]
    d = dict(frames=len(seq),ok=len(face),center=sum(f['center'] for f in seq),
             stable=sum(f['stable'] for f in seq))
    for keys,part in [(FULL,seq),(FACE,face)]:
        for k in keys:
            d[k] = np.mean([f[k] for f in part]) if part else ''
    d['shift_p95'] = np.percentile([f['shift'] for f in face],95) if face else ''
    return d

def summarize(parent, data):
    anchor = t.avg(parent[-12:])
    tag(parent,anchor)
    seg = [dict(arm='live',view='net',step=0,start=-119,stop=0,**stats(parent))]
    windows, seconds, frames, pairs = [],[],[],[]
    for (arm,view),groups in data.items():
        seq = []
        for n,q in enumerate(groups,1):
            tag(q,anchor)
            l = len(seq)
            seq.extend(q)
            seg.append(dict(arm=arm,view=view,step=n,start=l,stop=len(seq),**stats(q)))
            for i,f in enumerate(q,l):
                row = dict(arm=arm,view=view,step=n,index=i,t=i/24,source_frame=int(f['frame']))
                row.update({k:f[k] for k in ['ok','center','stable']+FULL})
                if f['ok']:row.update({k:f[k] for k in FACE})
                frames.append(row)
        for i in range(0,len(seq),24):
            seconds.append(dict(arm=arm,view=view,t=i//24,**stats(seq[i:i+24])))
        for label,i,j in [('first4',0,96),('first8.5',0,204),('first20',0,480),
                          ('36_40',864,960),('38.5_42.5',924,1020),('common42.5',0,1020),
                          ('last4',len(seq)-96,len(seq)),('all',0,len(seq))]:
            if 0<=i<j<=len(seq):
                windows.append(dict(arm=arm,view=view,window=label,start=i,stop=j,**stats(seq[i:j])))
        if arm not in RUNS or view=='raw':continue
        for other in ['live','ref8']:
            base = sum(data[other,'net' if other=='live' else view],[])
            uninterrupted = next((i for i,a in enumerate(seq) if not a['ok']),len(seq))
            for label,lim in [('first4',96),('first8.5',204),('continuous',uninterrupted),('all',len(seq))]:
                if lim>len(seq):continue
                for key in ['ok','center','stable']:
                    ix=[i for i,(a,b) in enumerate(zip(base,seq[:lim])) if a[key] and b[key]]
                    for name,arr in [(other,base),(arm,seq)]:
                        pairs.append(dict(experiment=arm,view=view,baseline=other,window=label,filter=key,
                                          arm=name,first=min(ix,default=''),last=max(ix,default=''),
                                          **stats([arr[i] for i in ix])))
    for name,rr in [('segments',seg),('windows',windows),('seconds',seconds),('timeline',frames),('paired',pairs)]:
        t.write(name+'.csv',rr)
    for a in seg:
        if a['view']=='net':
            print(*(round(a[k],2) if isinstance(a[k],float) else a[k] for k in
                    'arm step frames ok center stable E100 Y skinY nose_white eye_x eye_y eye_px'.split()))

if __name__=='__main__':
    summarize(*collect())
