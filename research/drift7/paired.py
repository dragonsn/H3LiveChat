"""Descriptive sensitivity checks on existing frame tables only."""
from score import *
def load(arm,n):
 p=W/'frames'/f'{arm}_{n}.csv'
 return [{k:float(v) for k,v in r.items() if k not in ('arm','f','n')} for r in csv.DictReader(p.open())]
rows=[]
for n in range(3,10):
 for kind in ('pub','raw'):
  suffix='' if kind=='pub' else '_raw'
  a=load('latent'+suffix,n);b=load('off'+suffix,n)
  for mode,start,end in [('all',0,None),('first119',0,119),('middle',12,107)]:
   m=avg(a[start:end]);z=avg(b[start:end])
   rows.append(dict(kind=kind,window=mode,n=n,**{k:m[k]-z[k] for k in m}))
write('paired.csv',rows)
for k in ['pub','raw']:
 for w in ['all','first119','middle']:
  g=[v for v in rows if v['kind']==k and v['window']==w]
  print(k,w,*[round(np.mean([v[c] for v in g]),3) for c in ['E100','sigma','white240','nose_white','R_B']])
