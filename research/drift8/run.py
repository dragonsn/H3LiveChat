"""Local SatoDive replay. Only a GET /health touches the live service."""
import os, json, csv, hashlib, socket, subprocess, shutil, time, sys, contextlib
from pathlib import Path
import httpx
W=Path(__file__).resolve().parent
D4=W.parent/'drift4'
D7=W.parent/'drift7'
L=W.parents[1]/'releases/latent-20261214-live'
base=W/'lab'
jobs=W/'jobs'
comfy=Path('C:/AI/ComfyUI_41/ComfyUI-Easy-Install/ComfyUI')
py=comfy.parent/'python_embeded/python.exe'
url='http://127.0.0.1:18798'
c=httpx.Client(trust_env=False,timeout=12)
def read(p):return json.loads(p.read_bytes())
def save(p,obj):p.write_text(json.dumps(obj,indent=2),'utf8')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
K={int(r['n']):r for r in csv.DictReader((D7/'lineage.csv').open()) if r['arm']=='live'}
def live(n,suffix='.mp4'):return L/'runtime/h3idle/archived-cast'/(K[n]['token']+suffix)
prompt=read(live(2,'.raw.submitted.json'))['prompt']
assert hashlib.sha256(prompt.encode()).hexdigest()==K[2]['prompt_sha']
def idle():
    for i in range(150):
        h=c.get('http://127.0.0.1:8766/health').raise_for_status().json()
        if h['ready'] and not h['jobs_in_progress'] and not h['jobs_queued']:return {k:h[k] for k in ['ready','jobs_in_progress','jobs_queued','vram_free_mb']}
        time.sleep(2)
    raise RuntimeError('live busy')
@contextlib.contextmanager
def host():
    for d in [jobs,base/'user',base/'output',base/'input',base/'temp']:d.mkdir(parents=True,exist_ok=True)
    if not (base/'custom_nodes').exists():
        shutil.copytree(D4/'comfy_lab/custom_nodes',base/'custom_nodes',ignore=shutil.ignore_patterns('.git','__pycache__','*.pt'))
    assert 'removeprefix("diffusion_model.")' in (base/'custom_nodes/comfyui-minimax-h3-turbo/__init__.py').read_text('utf8')
    assert sha(base/'custom_nodes/author/nodes.py')==sha(D4/'author/nodes.py')
    shutil.copyfile(live(2),base/'input/I2.mp4')
    idle()
    with socket.socket() as s:s.bind(('127.0.0.1',18798))
    args=['--listen','127.0.0.1','--port','18798','--base-directory',str(base),'--disable-auto-launch','--disable-api-nodes','--database-url','sqlite:///:memory:','--reserve-vram','2.5','--vram-headroom','1.6','--preview-method','none']
    env=dict(os.environ,PYTHONUTF8='1',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',TEMP=str(base/'temp'),TMP=str(base/'temp'))
    with (W/'comfy.log').open('ab') as log:
        p=subprocess.Popen([str(py),'-B','-s','-u',str(comfy/'main.py'),*args],cwd=comfy,stdout=log,stderr=log,env=env,creationflags=subprocess.CREATE_NO_WINDOW)
        print('private',p.pid,args)
        try:
            for i in range(100):
                if p.poll() is not None:raise RuntimeError('startup failure')
                try:
                    if c.get(url+'/system_stats').is_success:break
                except httpx.HTTPError:pass
                time.sleep(1)
            else:raise TimeoutError()
            yield
        finally:
            if p.poll() is None:p.terminate()
            p.wait(timeout=15)
            print('closed',p.pid)
def history(label):return read(jobs/(label+'.history.json'))
def video(label,kind):
    idx={'raw':'373','join':'374'}[kind]
    output=history(label)['outputs'][idx]
    fn=next(v[0]['filename'] for v in output.values() if isinstance(v,list) and v and isinstance(v[0],dict) and 'filename' in v[0])
    return base/'output'/fn
def prepare_bridge():
    """Batch the existing I2 tensor. Preserve all video bytes; one null audio step."""
    src=L/'handoff-cache/h3idle/archived-cast'/(K[2]['token']+'.tail.safetensors')
    assert sha(src)==K[2]['tail']
    data=src.read_bytes()
    pos=int.from_bytes(data[:8],'little')+8
    header=json.loads(data[8:pos])
    assert header['video']==dict(dtype='F32',shape=[24,7,32,20],data_offsets=[0,430080])
    header['video']['shape'].insert(0,1)
    header['audio']=dict(dtype='F32',shape=[1,32,2,1],data_offsets=[430080,430336])
    header['__metadata__']=dict(format='minimax_h3_av_latent_v1',video_shape='(1, 24, 7, 32, 20)')
    h=json.dumps(header).encode()
    h+=b' '*(-len(h)%8)
    dst=base/'output/h3_latents/I2_direct.h3latent.safetensors'
    dst.parent.mkdir(exist_ok=True)
    dst.write_bytes(len(h).to_bytes(8,'little')+h+data[pos:]+bytes(256))
    return dst
def graph(arm,n):
    label=arm+str(n)
    g=read(D4/'sato'/('fix2.api.json' if n==1 and arm!='direct' else 'fix3.api.json'))
    g['328']['inputs']['prompt']=prompt+(' <Video 1>' if arm=='ref' else '')
    for k,suffix in [('355',''),('373','_raw'),('374','_join')]:g[k]['inputs']['filename_prefix']=label+suffix
    src='I2.mp4'
    if arm=='direct' and n==1:
        g['356']['inputs']['latent_file']=prepare_bridge().name
    if n>1:
        prev=arm+str(n-1)
        src=prev+'.mp4'
        shutil.copyfile(video(prev,'join'),base/'input'/src)
        g['356']['inputs']['latent_file']=history(prev)['outputs']['355']['text'][0]
    g['264']['inputs']['file']=src
    return g
def run(arm,n):
    label=arm+str(n)
    dest=jobs/(label+'.history.json')
    if dest.exists() and read(dest)['status']['status_str']=='success':return
    g=graph(arm,n)
    save(jobs/(label+'.api.json'),g)
    health=idle()
    start=time.time()
    q=c.post(url+'/prompt',json={'prompt':g},timeout=40)
    if not q.is_success:raise RuntimeError(q.text[:2000])
    pid=q.json()['prompt_id']
    print(time.ctime(),label,pid,health)
    for _ in range(500):
        time.sleep(1)
        x=c.get(url+'/history/'+pid).raise_for_status().json().get(pid)
        if x:break
    else:raise TimeoutError()
    x.update(seconds=time.time()-start,live_before=health)
    save(dest,x)
    if x['status']['status_str']!='success':raise RuntimeError(str(x['status']['messages'][-1])[:1400])
    print(label,round(x['seconds'],1),video(label,'join'))
    time.sleep(5)
if __name__=='__main__':
    with host():
        for arm in sys.argv[1:] or ['same','ref']:
            for n in range(1,11):
                if (W/'STOP').exists():sys.exit(0)
                run(arm,n)
