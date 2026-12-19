from comfy_host import *
def graph(label,src,latent=None,tag=False,seconds=5,sage=True,control=False,window=22):
    g={}
    def add(i,ty,**x):
        if ty.startswith('Easy'):ty='MiniMaxH3'+ty+'_SatoDive'
        g[str(i)]=dict(class_type=ty,inputs=x)
        return [str(i),0]
    load=add(264,'LoadVideo',file=src)
    video=add(265,'GetVideoComponents',video=load)
    slicer=add(375,'EasyVideoTailSlicer',video=video,slice_mode='last_seconds',seconds=8.,fps=24.)
    model=add(190,'UNETLoader',unet_name='minimax_h3_fl2va_pruned_int8_convrot.safetensors',weight_dtype='default')
    clip=add(191,'CLIPLoader',clip_name='qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors',type='minimax',device='default')
    vae=add(192,'VAELoader',vae_name='minimax_h3_video_vae_int8_convrot.safetensors')
    audio=add(193,'VAELoader',vae_name='minimax_h3_audio_vae_fp32.safetensors')
    bundle=add(327,'EasyModelAdapter',text_encoder=clip,video_vae=vae,audio_vae=audio,ref2va_model=model)
    defaults={}
    schema=read(HERE/'schema.json')
    for key,entry in schema['MiniMaxH3EasyContextSegments_SatoDive'].items():
        if len(entry)>1 and 'default' in entry[1]:defaults[key]=entry[1]['default']
    defaults.update(h3_bundle=bundle,mode='context_segments',audio_mode='generated',prompt=request(1)['prompt']+(' <Video 1>' if tag else ''),resolution='custom',width=320,height=512,seconds=seconds,segment_seconds=str(seconds),context_length=window,continuity_mode='native_guide',transition_seconds=0.,advanced=False,fps=24.,seed_video=['375',3],seed_ref_video=['375',3],seed_video_strength=1.,seed_video_reserved_seconds=0.,prompt_optimizer_prompt_connected=True)
    if latent:defaults.update(seed_latent=add(356,'EasyLoadLatent',latent_file=latent))
    m=add(328,'EasyContextSegments',**defaults)
    ctx=['328',1]
    if sage:m=add(18,'MiniMaxH3MemoryEfficientSageAttentionPatch',model=m)
    lora=r'h3\minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors' if not control else r'h3\minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors'
    m=add(339,'MiniMaxH3TurboLoRA',model=m,lora_name=lora,strength=.75 if not control else 1.,low_vram=False)
    sigmas=add(293,'BasicScheduler',model=m,scheduler='simple',steps=7 if not control else 4,denoise=1.)
    sampler=add(294,'KSamplerSelect',sampler_name='res_multistep' if not control else 'euler_ancestral')
    seg=add(343,'EasySegmentRender',h3_context=ctx,model=m,sampler=sampler,sigmas=sigmas,seed=43,segment_seeds='default')
    add(355,'EasySaveLatent',filename_prefix=label,segments=seg)
    dec=add(330,'EasySegmentDecode',segments=seg)
    stitched=add(335,'EasyStitchContinuation',source_video=load,continuation_video=dec,h3_context=ctx,alignment='auto',overlap_frames=window,search_frames=20,match_window=8,window_audio='from source',color_match='mean + contrast')
    joined=add(336,'CreateVideo',images=stitched,fps=['335',2],audio=['335',1])
    for i,key,src in [(373,'raw',dec),(374,'join',joined)]:
        add(i,'SaveVideo',video=src,filename_prefix=label+'_'+key,format='auto',**{'format.codec':'auto'})
    return g
def submit(label,g):
    folder=HERE/'sato';folder.mkdir(exist_ok=True)
    (folder/f'{label}.api.json').write_text(json.dumps(g,indent=2))
    status=idle()
    t0=time.perf_counter()
    q=c.post(url+'/prompt',json={'prompt':g},timeout=40)
    if not q.is_success:raise ValueError(q.text[:3000])
    pid=q.json()['prompt_id']
    print(label,pid,flush=True)
    for _ in range(450):
        time.sleep(1)
        x=c.get(url+'/history/'+pid).raise_for_status().json().get(pid)
        if x:break
    else:raise TimeoutError()
    x.update(seconds=time.perf_counter()-t0,live_before=status)
    (folder/f'{label}.history.json').write_text(json.dumps(x,indent=2))
    if x['status']['status_str']!='success':raise RuntimeError(str(x['status']['messages'][-1])[:1100])
    print(label,round(x['seconds'],2),str(x['outputs'])[:480],flush=True)
    return x
def chain_sato(prefix,first,last,**opts):
    for n in range(first,last+1):
        label=prefix+str(n)
        if (HERE/'sato'/f'{label}.history.json').exists() and read(HERE/'sato'/f'{label}.history.json')['status']['status_str']=='success':continue
        if (HERE/'sato'/f'{prefix}.stop').exists():break
        if n==first:src=f'I{n-1}.mp4';lat=None
        else:
            prev=prefix+str(n-1)
            lat=read(HERE/'sato'/f'{prev}.history.json')['outputs']['355']['text'][0]
            src=prev+'.mp4'
            shutil.copyfile(sorted((base/'output').glob(prev+'_join*.mp4'))[-1],base/'input'/src)
        submit(label,graph(label,src,lat,**opts))
        if n<last:time.sleep(12)
if __name__=='__main__' and sys.argv[1:2]==['--run']:
    with start(compat=sys.argv[2]!='v'):chain_sato(sys.argv[2],int(sys.argv[3]),int(sys.argv[4]),**dict((k,json.loads(v)) for k,v in (s.split('=') for s in sys.argv[5:])))


