from score import *
sys.path.insert(0,str(L))
from app import director,handoff
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
start=L/'runtime/e368971f49d8'
e=next(j for j in map(json.loads,(start/'events.jsonl').read_text('utf8').splitlines()) if j.get('event')=='segment' and j.get('sequence')==3)
d=e['director_prompt']
assert d['prompt']==read(start/'0003.attempt0.h3.request.json')['prompt']
prompt='The same person. '+director.describe(d['state'])+' Same framing. Quiet breathing, subtle shoulder movement, soft natural blinks, relaxed closed lips.'
assert prompt==read(live(2,'.request.json'))['prompt']
print('director',digest(prompt),flush=True)
rows=[]
def check(arm,keys):
 parent=L/'handoff-cache/e368971f49d8/0003.tail.safetensors'
 for n,k in sorted(keys.items()):
  r=read(D/(k+'.request.json'))
  sub=read(D/(k+'.raw.submitted.json'))
  meta=read(D/(k+'.json'))
  assert sub['prompt']==prompt==r['prompt'] and r['steps']==4 and r['sampler']=='euler_ancestral'
  assert r['_digest']==sha(parent)==sub['parent_sha256'] and Path(r['_context'])==parent
  assert sub['canvas'] and not sub['refs'] and not sub['first_frame'] and sub['prefix_steps']==7
  assert (sub['frames'],sub['skip_frames'],sub['publish_frames'])==(141,22,119)
  out=L/'handoff-cache/h3idle/archived-cast'/(k+'.tail.safetensors')
  assert sha(out)==read(D/(k+'.tail.handoff'))['sha256']
  z=handoff.read_tail(out.read_bytes(),'320x512').astype('d')
  rows.append(dict(arm=arm,n=n,token=k,session=meta['session'],version=meta['version'],seed=r['seed'],job=sub['job_id'],sampler=r['sampler'],steps=r['steps'],prefix=sub['prefix_steps'],prompt_sha=digest(prompt),director_match=1,submitted_match=1,parent=sha(parent),tail=sha(out),mean=z.mean(),sd=z.std(),spatial_sd=z.std((2,3)).mean(),time_sd=z.std(1).mean(),spatial_diff=(np.abs(np.diff(z,axis=2)).mean()+np.abs(np.diff(z,axis=3)).mean())/2))
  parent=out
check('live',K)
variants={}
for label,sid in [('seedA','3c4e474360e6'),('seedB','4bc506b0eb63')]:
 keys={}
 for line in (L/'runtime'/sid/'events.jsonl').read_text().splitlines():
  for a in json.loads(line).get('items',[]):
   if a.get('media_event')!='playing':continue
   k=Path(a['url']).stem
   if len(k)!=24:continue
   m=read(D/(k+'.json'))
   if m['version']==55 and m['segment_index']<=9:keys[m['segment_index']]=k
 print(label,keys,flush=True)
 check(label,keys)
 variants[label]=keys
write('lineage.csv',rows)
for arm,keys in variants.items():
 for n,k in sorted(keys.items()):
  path='frames/'+arm+'_'+str(n)+'.csv'
  if (W/path).exists():continue
  x=score(arm,n,D/(k+'.mp4'),0)
  write(path,x)
  print(arm,n,avg(x)['E100'],flush=True)
