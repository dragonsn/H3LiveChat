"""Score both source chains with drift9's unmodified face, photometric and stability rules."""
from pathlib import Path
import sys, csv, json
import numpy as np
import cv2 as cv
W=Path(__file__).resolve().parent
D9=W.parent/'drift9'
sys.path.insert(0,str(D9))
import metrics as m
t=m.t
m.measure.W=W
m.measure.out=W/'frames'
m.measure.out.mkdir(exist_ok=True)
arms={'I2':D9/'B','still':W}
parents={'I2':m.OLD/'lab/input/I2.mp4','still':W/'still.mp4'}
def clip(arm,n):
 return m.clip(arms[arm],m.history(arms[arm],n),'join')
def verify(arm,N):
 folder=arms[arm]
 source=parents[arm]
 lat=None
 trace=[]
 for n in range(1,N+1):
  h=m.history(folder,n)
  assert h['status']['status_str']=='success'
  g=t.read(folder/f'jobs/ref{n}.api.json')
  assert h['prompt'][2]==g==t.read(D9/f'B/jobs/ref{n}.api.json')
  a=g['328']['inputs']
  assert a['seed_video']==a['seed_ref_video']==['375',3]
  assert t.sha(folder/'lab/input'/g['264']['inputs']['file'])==t.sha(source)
  if lat:assert g['356']['inputs']['latent_file']==lat.name and a['seed_latent']==['356',0]
  else:assert '356' not in g
  prev=lat
  lat=folder/'lab/output/h3_latents'/h['outputs']['355']['text'][0]
  raw=m.clip(folder,h,'raw')
  pub=clip(arm,n)
  s,x,y=map(t.length,[source,raw,pub])
  assert x==124 and 8<=s+x-y<=42
  trace.append(dict(arm=arm,step=n,job=h['prompt'][1],seed=g['343']['inputs']['seed'],prompt_sha=t.digest(a['prompt']),
    source_frames=s,net=y-s,drop=s+x-y,total=y,seconds=h['seconds'],source_sha=t.sha(source),join_sha=t.sha(pub),
    raw_sha=t.sha(raw),latent_sha=t.sha(lat),prev_latent_sha=t.sha(prev) if prev else '',file=pub.name))
  source=pub
 return trace
def stats(seq):
 d=m.stats(seq)
 good=[a for a in seq if a['ok']]
 if good:
  xs=np.array([a['eye_x'] for a in good])
  d.update(x_min=xs.min(),x_max=xs.max(),x_sd=xs.std(),x_mae160=np.abs(xs-160).mean(),
           y_sd=np.std([a['eye_y'] for a in good]),eye_px_sd=np.std([a['eye_px'] for a in good]))
 return d
def summary(seq):
 d=stats(seq)
 for key in ['ok','center','stable']:
  i=next((i for i,f in enumerate(seq) if not f[key]),None)
  d['first_loss_'+key]=i
  d['loss_s_'+key]=i/24 if i!=None else ''
  d['continuous_s_'+key]=(i if i!=None else len(seq))/24
 return d
def score(N,final=False):
 traces=[]; seg=[]; windows=[]; sec=[]; timeline=[]; heads=[]; data={}
 for arm in arms:
  trace=verify(arm,N)
  traces.extend(trace)
  head=t.cache(arm+'_parent',parents[arm])
  anchor=t.avg(head[-12:])
  m.tag(head,anchor)
  heads.append(dict(arm=arm,anchor_x=anchor['eye_x'],anchor_y=anchor['eye_y'],anchor_px=anchor['eye_px'],sha=t.sha(parents[arm]),**stats(head)))
  for view in (['net','final'] if final else ['net']):
   seq=[]
   if view=='final':full=t.cache(arm+'_final'+str(N),clip(arm,N),119)
   for q in trace:
    step=q['step']
    start=len(seq);end=start+q['net']
    a=t.cache(arm+'_net'+str(step),clip(arm,step),q['source_frames']) if view=='net' else full[start:end]
    assert len(a)==q['net']
    m.tag(a,anchor)
    seg.append(dict(arm=arm,view=view,step=step,start=start,stop=end,**stats(a)))
    for i,f in enumerate(a,start):
     record=dict(arm=arm,view=view,step=step,index=i,t=i/24,source_frame=int(f['frame']))
     record.update({k:f[k] for k in ['ok','center','stable']+m.FULL})
     if f['ok']:record.update({k:f[k] for k in m.FACE})
     for k in ['valid_frac','nose_valid','eye_x','eye_y','eye_px']:
      if np.isfinite(f.get(k,np.nan)):record['det_'+k]=f[k]
     timeline.append(record)
    seq.extend(a)
   data[view,arm]=seq
   for i in range(0,len(seq),24):
    sec.append(dict(arm=arm,view=view,t=i//24,**stats(seq[i:i+24])))
 for view in sorted(set(v for v,a in data)):
  left,right=[data[view,a] for a in arms]
  n=min(len(left),len(right))
  if n>430 and view=='net':assert summary(left)['first_loss_ok']==430
  for arm in arms:
   a=data[view,arm]
   for window,arr in [('all',a),('common',a[:n]),('paired',[f for i,f in enumerate(a[:n]) if left[i]['ok'] and right[i]['ok']])]:
    q=dict(arm=arm,view=view,window=window,**(summary(arr) if window!='paired' else stats(arr)))
    windows.append(q)
    if window=='common':print(arm,view,q)
 for key,rr in [('settings',traces),('parents',heads),('segments',seg),('seconds',sec),('timeline',timeline),('summary',windows)]:
  t.write(key+'.csv',rr)
 return data,traces
if __name__=='__main__':
 score(int(sys.argv[1]),'final' in sys.argv)

