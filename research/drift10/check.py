"""Final checks across drift9, drift10 and the comparison exports."""
from analyze import *
import re
settings=t.rows('settings.csv')
baseline=t.rows(D9/'settings.csv')
for q in settings:
 if q['arm']!='I2':continue
 base=next(b for b in baseline if b['arm']=='lockB' and b['step']==q['step'])
 assert base['join']==q['join_sha'] and base['raw']==q['raw_sha'] and base['job']==q['job']
assert len({q['job'] for q in settings})==12
logs=(W/'comfy.log').read_text(encoding='utf8',errors='replace').split('got prompt')
assert len(logs)==7
for n,log in enumerate(logs[1:],1):
 assert all(tag in log for tag in ['Native Guide window: 22 frames','is_injected=True','158 bypass adapters','50 int8 fc2 via merge','Prompt executed in'])
 if n>1:assert 'Chaining from the previous render' in log and '7 tokens (~22 frames)' in log
rows=t.rows('timeline.csv')
old=[r for r in t.rows(D9/'timeline.csv') if r['arm']=='lockB' and r['view']=='net']
new=[r for r in rows if r['arm']=='I2' and r['view']=='net']
assert len(new)==612
diffs=[]
for k in ['ok','center','stable','eye_x','eye_px','E100','sigma','skinY','white240','nose_white','nose_p99','R_B']:
 pairs=[(a[k],b[k]) for a,b in zip(old,new)]
 assert all(bool(x)==bool(y) for x,y in pairs)
 delta=max(abs(float(x)-float(y)) for x,y in pairs if x)
 assert delta<1e-4,(k,delta)
 diffs.append(dict(field=k,n=sum(bool(x) for x,y in pairs),max_abs_delta=delta))
t.write('baseline_check.csv',diffs)
for v,name in [('net','compare_net'),('final','compare')]:
 meta=t.read(W/(name+'.json'))
 assert meta['sha256']==t.sha(W/(name+'.mp4'))
 for arm in arms:
  rr=[r for r in rows if r['arm']==arm and r['view']==v]
  summaryrow=next(r for r in t.rows('summary.csv') if r['arm']==arm and r['view']==v and r['window']=='common')
  assert int(summaryrow['frames'])==meta['frames']
  assert len(rr)==sum(int(r['net']) for r in settings if r['arm']==arm)
  assert int(summaryrow['ok'])==sum(int(r['ok']) for r in rr[:meta['frames']])
  assert all(int(r['index'])==i for i,r in enumerate(rr))
  print(arm,v,len(rr),summaryrow['ok'],summaryrow['loss_s_ok'])
print('PASS')
