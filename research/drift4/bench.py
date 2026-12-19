"""Independent replay. No writes outside this experiment."""
import sys,base64,time,struct,os,httpx
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'drift3'))
from common import *
import numpy as np
c=httpx.Client(trust_env=False,timeout=12)
liveurl='http://127.0.0.1:8766'
lab='http://127.0.0.1:18774'
def idle():
    for _ in range(45):
        a=c.get(liveurl+'/health').json()
        if a['ready'] and not (a['jobs_in_progress'] or a['jobs_queued']):return a
        time.sleep(1)
    raise RuntimeError('busy')
def grid(data):
    i=int.from_bytes(data[:8],'little')+8
    h=json.loads(data[8:i])['video']
    z=np.frombuffer(data,dtype='<f4',offset=i).reshape(h['shape'])
    assert z.shape[0]==24 and z.shape[2:]==(32,20) and h['dtype']=='F32' and np.isfinite(z).all()
    return z
def canvas(z,k,t):
    assert k<=z.shape[1] and k<t
    x=np.zeros((24,t,32,20),'<f4')
    x[:,:k]=z[:,-k:]
    h=json.dumps(dict(__metadata__={'h3_live_prefix_v1':str(k)},video=dict(dtype='F32',shape=x.shape,data_offsets=[0,x.nbytes]))).encode()
    h+=b' '*(-len(h)%8)
    return struct.pack('<Q',len(h))+h+x.tobytes()
def job(name,n,parent,k,server=liveurl,change=None,frames=124,seed=43,body=None):
    dest=HERE/name
    dest.mkdir(exist_ok=True)
    raw=dest/f'{n}.raw.mp4'
    out=dest/f'{n}.tail.safetensors'
    log=dest/f'{n}.json'
    if log.exists():
        r=read(log)
        assert (r['parent'],r['k'],r['frames'],r['seed'],r['raw'],r['out'])==(sha(parent),k,frames,seed,sha(raw),sha(out))
        return out
    p=request(n)
    assert p['prompt']==request(1)['prompt'] and p['_digest']==sha(tail(n-1))
    wire={key:v for key,v in p.items() if not key.startswith('_')}
    if change:wire['prompt']=read(W/change/'7.request.json')['prompt']
    wire.update(frames=frames,seed=seed)
    t=2+5*((frames-5)//17)
    assert (frames-5)%17==0
    if body is None:body=canvas(grid(parent.read_bytes()),k,t)
    req=dict(wire)
    wire['canvas']='data:application/x-safetensors;base64,'+base64.b64encode(body).decode()
    info=idle()
    status=c.get(server+'/health').json()
    assert status['ready'] and not status['jobs_in_progress'] and not status['jobs_queued']
    start=time.perf_counter()
    j=c.post(server+'/v1/videos',json=wire,headers={'X-H3-Tail':'7'})
    if not j.is_success:raise RuntimeError(j.text[:500])
    u=server+'/v1/videos/'+j.json()['id']
    while True:
        time.sleep(.04)
        a=c.get(u).raise_for_status().json()
        if a['status']=='completed':break
        if a['status'] not in ('queued','in_progress','running') or time.perf_counter()-start>145:raise RuntimeError(a)
    raw.write_bytes(c.get(u+'/content').raise_for_status().content)
    out.write_bytes(c.get(u+'/content?variant=h3-tail').raise_for_status().content)
    dur=time.perf_counter()-start
    z=grid(out.read_bytes())
    if z.shape[1]==t: assert np.array_equal(z[:,:k],grid(body)[:,:k])
    match=np.array_equal(z[:,-7:],grid(tail(n).read_bytes()))
    r=dict(name=name,n=n,k=k,seed=seed,frames=frames,server=server,parent=sha(parent),parent_path=str(parent),canvas=hashlib.sha256(body).hexdigest(),request=req,live=info,health=status,job=a,seconds=dur,raw=sha(raw),out=sha(out),raw_match=sha(raw)==sha(live(n,'.raw.mp4')),tail_match=match)
    log.write_text(json.dumps(r,indent=2))
    print(name,n,round(dur,2),a['id'],r['raw_match'],r['tail_match'],flush=True)
    time.sleep(2.5)
    return out
def chain(name,k,server=liveurl,start=7,end=10,parent=None,**kwargs):
    parent=parent or tail(start-1)
    for n in range(start,end+1):
        parent=job(name,n,parent,k,server,**kwargs)
    return parent
if __name__=='__main__' and sys.argv[1:]==['--live']:
    for k in (2,7):chain('p'+str(k),k)
    for change in ('nobloom','light','neutral'):chain(change,2,end=7,change=change)

