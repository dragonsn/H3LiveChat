"""Validate lineage against live submissions and the actual Comfy queue history."""
from measure import *
def tail(n):return L/'handoff-cache/h3idle/archived-cast'/(K[n]['token']+'.tail.safetensors')
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def verify_live():
    for n in range(2,12):
        req=read(live(n,'.request.json'))
        sub=read(live(n,'.raw.submitted.json'))
        assert sub['prompt']==req['prompt']==prompt and sub['job_id']==K[n]['job']
        assert sub['parent_sha256']==req['_digest']==sha(tail(n-1))==K[n-1]['tail']
        assert sha(tail(n))==K[n]['tail'] and req['size']=='320x512'
        assert req['seed']==43 and req['steps']==4 and req['sampler']=='euler_ancestral'
        assert sub['prefix_steps']==7 and sub['handoff']=='latent'
        assert sub['frames']==length(live(n,'.raw.mp4'))==141
        assert sub['publish_frames']==length(live(n))==119 and sub['skip_frames']==22
        yield dict(arm='live',step=n-2,label='I'+str(n),job_id=K[n]['job'],seed=req['seed'],prompt_sha=digest(prompt),
            prompt_exact=1,video_tag=0,guide_frames=22,latent_prefix=7,source=K[n-1]['token'],
            raw_frames=141,net=119,output_frames=119,cut='',replace=0,skip=22,
            sampler=req['sampler'],steps=req['steps'],cfg=req['cfg'],audio=req['audio'],size=req['size'],fps=24,
            lora='fl2v_turbo_4step_v1.0_768p / drift7 lab',strength=1,match='none',
            parent_latent=sha(tail(n-1)),out_latent=sha(tail(n)),raw_sha=sha(live(n,'.raw.mp4')),published_sha=sha(live(n)),
            file=live(n).name)
def verify_local(arm,done):
    source=live(2);prev=None
    if arm=='direct' and done:
        prev=base/'output/h3_latents/I2_direct.h3latent.safetensors'
        def payload(p):
            b=p.read_bytes();i=int.from_bytes(b[:8],'little')+8
            lo,hi=json.loads(b[8:i])['video']['data_offsets']
            return b[i+lo:i+hi]
        assert payload(prev)==payload(tail(2))
    for n in range(1,done+1):
        label=arm+str(n);h=history(label)
        g=read(jobs/(label+'.api.json'))
        assert h['status']['status_str']=='success' and h['prompt'][2]==g
        q={k:v['inputs'] for k,v in g.items()}
        a=q['328'];s=q['335']
        src=base/'input'/q['264']['file']
        assert sha(src)==sha(source)
        if prev:assert prev.name==q['356']['latent_file'] and a['seed_latent']==['356',0]
        else:assert '356' not in g
        assert a['prompt']==prompt+(' <Video 1>' if arm=='ref' else '')
        assert a['seed_video']==a['seed_ref_video']==['375',3] and q['375']['seconds']==8
        assert a['context_length']==s['overlap_frames']==22 and a['continuity_mode']=='native_guide'
        assert a['seed_video_strength']==1 and a['ref_video1_strength']==1
        assert s['alignment']=='auto' and s['color_match']=='mean + contrast' and not a['prompt_optimizer_settings']
        assert q['343']['seed']==43 and q['339']['strength']==.75 and q['293']['steps']==7
        lat=base/'output/h3_latents'/h['outputs']['355']['text'][0]
        data=lat.read_bytes();hdr=json.loads(data[8:8+int.from_bytes(data[:8],'little')])
        tokens=hdr['video']['shape'][2]
        raw=video(label,'raw');pub=video(label,'join')
        orig,r,j=map(length,(src,raw,pub))
        cut=j-r;drop=orig-cut
        assert tokens==37 and r==124 and 8<=drop<=42
        ref=min(orig,192,r)
        ref-= (ref-5)%17
        yield dict(arm=arm,step=n,label=label,job_id=h['prompt'][1],seed=q['343']['seed'],prompt_sha=digest(a['prompt']),
            prompt_exact=int(a['prompt']==prompt),video_tag=int(arm=='ref'),guide_frames=a['context_length'],latent_prefix=7 if prev else 0,
            source=src.name,raw_frames=r,net=j-orig,output_frames=j,cut=cut,replace=drop,skip=0,
            sampler=q['294']['sampler_name'],steps=q['293']['steps'],audio=a['audio_mode'],size=f"{a['width']}x{a['height']}",fps=a['fps'],
            lora=q['339']['lora_name'],strength=q['339']['strength'],match=s['color_match'],
            parent_latent=sha(prev) if prev else '',out_latent=sha(lat),raw_sha=sha(raw),published_sha=sha(pub),file=pub.name,
            seconds=h['seconds'],source_sha=sha(src),source_frames=orig,source_slice=min(orig,192),ref_frames_by_code=ref if arm=='ref' else 0,
            ref_lag_by_code=min(orig,192)-ref if arm=='ref' else '',guide_mode=a['continuity_mode'],guide_strength=a['seed_video_strength'],
            scheduler=q['293']['scheduler'],denoise=q['293']['denoise'],alignment=s['alignment'],search=s['search_frames'],window=s['match_window'],
            saved_tokens=tokens,latent_file=lat.name,raw_file=raw.name,api_sha=sha(jobs/(label+'.api.json')),history_sha=sha(jobs/(label+'.history.json')))
        source=pub;prev=lat
def done(arm):
    return next((n-1 for n in range(1,11) if not (jobs/f'{arm}{n}.history.json').exists() or history(arm+str(n))['status']['status_str']!='success'),10)
def audit():
    data=list(verify_live())
    for arm in ['same','ref','direct']:data.extend(verify_local(arm,done(arm)))
    write('settings.csv',data)
    return data
if __name__=='__main__':
    data=audit()
    for a in data:print(a['label'],a['net'],a['replace'],a.get('seconds',''))
