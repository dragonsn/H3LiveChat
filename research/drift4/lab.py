from bench import *
import subprocess,contextlib
@contextlib.contextmanager
def engine():
    health=idle()
    assert health['vram_free_mb']>7800,health
    env=dict(os.environ,COMFYUI_MODELS='D:/AI/models',TELA_MODELS=str(HERE/'models'),TELA_OUTPUT_DIR=str(HERE/'bin'))
    env['PATH']=str(REL/'bin')+os.pathsep+env['PATH']
    (HERE/'models').mkdir(exist_ok=True)
    args=f"""serve --listen 127.0.0.1:18774 --checkpoint D:/AI/models/diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors --text-encoder {ROOT.as_posix()}/runtime/models/qwen32-int4.safetensors --lora D:/AI/models/loras/h3/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors:1:fold --quant dit=w4a4 --quant text=w4a8 --quant vae-video-dec=int8 --quant vae-video-enc=int8 --steps 4 --cfg 1 --sampler euler --shift 6/3 --spark off --cuda-graph off --step-cache off --encode-cache on --ref-cache off --vram-budget 6gb --preview off --ram-budget 46gb --preload-codecs off --qkv-chunk off""".split()
    with (HERE/'lab.log').open('ab') as f:
        p=subprocess.Popen([str(HERE/'bin/tela.exe')]+args,env=env,cwd=HERE,stdout=f,stderr=f,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            for _ in range(140):
                if p.poll() is not None:raise RuntimeError('startup failed')
                try:
                    a=c.get(lab+'/health').json()
                    if a['ready']:break
                except httpx.HTTPError:pass
                time.sleep(1)
            else:raise TimeoutError()
            print(a,flush=True)
            yield
        finally:
            if p.poll() is None:p.terminate()
            p.wait(timeout=10)
if __name__=='__main__' and sys.argv[1:]==['--run']:
    with engine():
        parent=chain('full',2,lab,start=6,end=6)
        assert read(HERE/'full/6.json')['tail_match']
        chain('cross',2,lab,end=7)
        assert read(HERE/'cross/7.json')['tail_match']
        chain('p4',4,lab)
        chain('p12',12,lab,parent=parent)
        chain('p17',17,lab,parent=parent)


