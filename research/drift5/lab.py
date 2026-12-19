"""Two private sequential sessions, same GPU budget, instrumented block-0 decision."""
from run import *

@contextlib.contextmanager
def engine(dec):
    h=idle()
    assert h['vram_free_mb']>7800,h
    with socket.socket() as s:
        s.bind(('127.0.0.1',18785))
    models=TMP/'models'
    models.mkdir(exist_ok=True)
    env=dict(os.environ,COMFYUI_MODELS='D:/AI/models',TELA_MODELS=str(models),TELA_OUTPUT_DIR=str(TMP))
    env['PATH']=str(LIVE/'bin')+os.pathsep+env['PATH']
    exe=TMP/'bin/tela.exe'
    args=f"""serve --listen 127.0.0.1:18785 --checkpoint D:/AI/models/diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors --text-encoder {ROOT.as_posix()}/runtime/models/qwen32-int4.safetensors --lora D:/AI/models/loras/h3/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors:1:fold --quant dit=w4a4 --quant text=w4a8 --quant vae-video-dec={dec} --quant vae-video-enc=int8 --steps 4 --cfg 1 --sampler euler --shift 6/3 --spark off --cuda-graph off --step-cache off --encode-cache on --ref-cache off --vram-budget 6gb --preview off --ram-budget 46gb --preload-codecs on --qkv-chunk off""".split()
    with (D/f'{dec}.log').open('ab') as f:
        p=subprocess.Popen([str(exe)]+args,env=env,cwd=TMP,stdout=f,stderr=f,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            for _ in range(150):
                if p.poll() is not None:raise RuntimeError('startup failed')
                try:
                    info=health(LAB)
                    if info['ready']:break
                except httpx.HTTPError:pass
                time.sleep(1)
            else:raise TimeoutError()
            save(D/(dec+'.json'),dict(args=args,sha=sha(exe),pid=p.pid,health=info))
            print('ready',dec,info,flush=True)
            yield
        finally:
            if p.poll() is None:p.terminate()
            p.wait(timeout=15)
            print('closed',dec,p.pid,flush=True)
async def lab(dec,keys):
    with engine(dec):
        label='l' if dec=='int8' else 'i'
        await chain('warm'+label+keys[0],'16',0,LAB,dec,True)
        for k in keys:
            assert len(k)==3
            await chain(label+k,k[1:],{'q':0,'s':12288,'a':4096}[k[0]],LAB,dec)
            item=read(segment(label+k,7).with_suffix('.json'))
            print([v for v in item['proof'] if 'drift5' in v][:6],flush=True)
if __name__=='__main__':
    for dec in sys.argv[1].split(','):
        assert dec in ('int8','int4')
        asyncio.run(lab(dec,sys.argv[2:]))
        time.sleep(2)
