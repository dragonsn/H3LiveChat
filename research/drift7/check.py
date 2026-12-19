from score import *
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def readcsv(name):return list(csv.DictReader((W/name).open()))
rows=[]
for arm in ['off','latent']:
 parent=live(2,'.tail.png') if arm=='off' else L/'handoff-cache/h3idle/archived-cast'/(K[2]+'.tail.safetensors')
 for n in range(3,10):
  p=W/arm/str(n)
  a=read(p.with_suffix('.json'));r=a['request']
  s=read(p.with_suffix('.raw.submitted.json'))
  assert a['parent']==sha(parent)
  assert r['prompt']==s['prompt'] and r['prompt'].replace('The person in <Picture 1>.','The same person.')==read(live(n,'.request.json'))['prompt']
  assert r['seed']==43 and r['steps']==4 and s['handoff']==arm and r['sampler']=='euler_ancestral'
  assert s['endpoint']=='http://127.0.0.1:18797/v1/videos' and s['job_id']==a['job']
  if arm=='off':
   assert s['first_frame'] and s['refs'] and r['refs']==[str(parent)] and r['first_frame']==str(parent)
   parent=p.with_suffix('.tail.png')
  else:
   assert a['parent']==s['parent_sha256'] and s['canvas'] and s['prefix_steps']==7
   parent=p.with_suffix('.tail.safetensors')
   assert sha(parent)==sha(L/'handoff-cache/h3idle/archived-cast'/(K[n]+'.tail.safetensors'))
  assert sha(parent)==a['tail'] and sha(p.with_suffix('.mp4'))==a['published'] and sha(p.with_suffix('.raw.mp4'))==a['raw']
  rows.append(dict(arm=arm,n=n,job=a['job'],parent=a['parent'],tail=a['tail'],raw=a['raw'],pub=a['published'],raw_match=int(a['raw']==sha(live(n,'.raw.mp4'))) if arm=='latent' else '',tail_match=1 if arm=='latent' else '',pub_match=int(a['published']==sha(live(n))) if arm=='latent' else '',seed=r['seed'],prompt_body_match=1,seconds=a['seconds']))
write('verified.csv',rows)
print('raw_matches',sum(r['raw_match']==1 for r in rows),flush=True)
s=readcsv('segments.csv')
assert len(s)==67 and all(r['faces']==r['frames'] for r in s)
for r in readcsv('spatial.csv'):
 a=next(a for a in s if (a['arm'],a['n'])==(r['arm'],r['n']))
 assert abs(float(a['E100'])-float(r['E_in'])-float(r['E_out']))<.0001
steps=readcsv('steps.csv')
parts=[]
for arm in ['live','live_raw','off','off_raw','latent','latent_raw']:
 for w in (1,12):
  for kind in ['seam','inside']:
   rr=[r for r in steps if r['arm']==arm and r['kind']==kind and int(r['window'])==w and 3<=int(r['n'])<=9]
   for k in ['E100','sigma','white240','nose_white','Y','skinY']:
    v=[float(r[k]) for r in rr]
    parts.append(dict(arm=arm,window=w,kind=kind,metric=k,count=len(v),positive=sum(a>0 for a in v),total=sum(v),median=np.median(v)))
write('split.csv',parts)
# split the endpoint change exactly from I2 tail window to I9 tail window
cap=cv.VideoCapture(str(MOV));F=[]
while True:
 ok,b=cap.read()
 if not ok:break
 v=cv.cvtColor(b[410:1110,32:508],cv.COLOR_BGR2GRAY)
 F.append(dict(Y=v.mean(),sigma=v.std(),E100=100*(grad(v)>100).mean()))
assert len(F)==1215
rows=[dict(start=i/30,end=min(i+135,len(F))/30,**avg(F[i:i+135])) for i in range(0,len(F),135)]
write('screen.csv',rows)
print('screen',rows[0],rows[4],rows[-1])
print('ok',len(s),sum(int(a['frames']) for a in s))
