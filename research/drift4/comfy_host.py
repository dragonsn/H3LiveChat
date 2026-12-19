"""Launch only a private loopback ComfyUI and run the author's nodes via its API."""
from bench import *
import subprocess,shutil,contextlib
comfy=Path("C:/AI/ComfyUI_41/ComfyUI-Easy-Install/ComfyUI")
py=comfy.parent/"python_embeded/python.exe"
base=HERE/"comfy_lab"
url='http://127.0.0.1:18775'
def setup(compat=False):
    for name in ('user','input','temp','output','custom_nodes'):
        (base/name).mkdir(exist_ok=True,parents=True)
    for src in (HERE/'author',comfy/'custom_nodes/comfyui-minimax-h3-turbo',comfy/'custom_nodes/comfyui-kjnodes'):
        tgt=base/'custom_nodes'/src.name
        if not tgt.exists():shutil.copytree(src,tgt,ignore=shutil.ignore_patterns('.git','__pycache__','*.pt'))
    # Only the experimental copy of the third-party LoRA loader is adapted.
    name='comfyui-minimax-h3-turbo/__init__.py'
    s=(comfy/'custom_nodes'/name).read_text('utf8')
    if compat:
        old='modules = sorted({k.rsplit(".lora_", 1)[0] for k in lora})'
        assert s.count(old)==1
        s=s.replace(old,'lora = {k.removeprefix("diffusion_model."): v for k,v in lora.items()}\n        modules = sorted({k.rsplit(".lora_", 1)[0] for k in lora if ".lora_" in k})')
    (base/'custom_nodes'/name).write_text(s,'utf8')
    for n in (1,6):
        shutil.copyfile(live(n,'.raw.mp4'),base/f'input/I{n}.mp4')
@contextlib.contextmanager
def start(compat=False):
    setup(compat)
    idle()
    import socket
    with socket.socket() as s:s.bind(('127.0.0.1',18775))
    with (HERE/'comfy.log').open('ab') as log:
        args=['--listen','127.0.0.1','--port','18775','--base-directory',str(base),'--disable-auto-launch','--disable-api-nodes','--database-url','sqlite:///:memory:','--reserve-vram','2.5','--vram-headroom','1.6','--preview-method','none']
        env=dict(os.environ,PYTHONUTF8='1',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',TEMP=str(base/'temp'),TMP=str(base/'temp'))
        p=subprocess.Popen([str(py),'-B','-s','-u',str(comfy/'main.py'),*args],cwd=comfy,stdout=log,stderr=log,env=env,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            for i in range(100):
                if p.poll() is not None:raise RuntimeError('ComfyUI startup failed')
                try:
                    if c.get(url+'/system_stats').is_success:break
                except httpx.HTTPError:pass
                time.sleep(1)
            else:raise TimeoutError()
            yield
        finally:
            if p.poll() is None:p.terminate()
            p.wait(timeout=12)
def inspect():
    types=['MiniMaxH3Easy'+k+'_SatoDive' for k in ('ContextSegments','ModelAdapter','SaveLatent','LoadLatent','SegmentRender','SegmentDecode','VideoTailSlicer','StitchContinuation')]+['MiniMaxH3MemoryEfficientSageAttentionPatch','MiniMaxH3TurboLoRA','LoadVideo','SaveVideo','CreateVideo','GetVideoComponents','KSamplerSelect','CLIPLoader','UNETLoader','VAELoader','BasicScheduler']
    info={}
    for key in types:
        q=c.get(url+'/object_info/'+key).raise_for_status().json()
        if not q:print('missing',key);continue
        req=q[key]['input']['required']
        for k,x in req.items():
            if isinstance(x[0],list) and len(x[0])>30:x[0]=[s for s in x[0] if ('minimax_h3' in str(s).lower() or s in ('res_multistep','euler_ancestral','minimax'))][:30]
        info[key]=req
    (HERE/'schema.json').write_text(json.dumps(info,indent=2))
if __name__=='__main__' and sys.argv[1:]==['inspect']:
    with start():inspect()


