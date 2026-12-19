"""Local parse-only validation against the installed Tela. No server startup, networking or inference."""
from pathlib import Path
import json,subprocess as sp
import bench as b
def dry(arm,trial,tag,replace=None,extra=()):
    spec=b.plan(arm)
    j=spec['jobs'][trial]['wire']
    opts=spec['args'][4:]
    if replace:
        for name,val in replace.items():opts[opts.index(name)]=val
    cmd=[str(b.EXE),'render','--dry-run',*opts,'--size',j['size'],'--frames','100','--seed',str(j['seed']),'--audio','generate','--ref',str(b.ANCHOR),'--first-frame',str(b.ANCHOR),'--prompt',j['prompt'],*extra]
    proc=sp.run(cmd,cwd=b.OUT,capture_output=True,timeout=15,creationflags=sp.CREATE_NO_WINDOW)
    row=dict(tag=tag,arm=arm,size=j['size'],exit_code=proc.returncode,extra=extra)
    if not proc.returncode:
        d=json.loads(proc.stdout)
        assert d['dry_run'] and d['frames']==100 and d['prompt']==j['prompt'] and d['cfg']==1
        assert f"{d['width']}x{d['height']}"==j['size']
        assert 'sampler='+j['sampler'] in d['options'] and 'steps='+opts[opts.index('--steps')+1] in d['options']
        row.update({k:v for k,v in d.items() if k not in ['prompt','prompt_neg','refs','output','checkpoint']})
    else:
        row['reason']=proc.stderr.decode('utf8','replace').splitlines()[:2]
    return row
def main():
    rows=[]
    for arm in ('euler4','ancestral4','ancestral3'):
        for n in range(4):rows.append(dry(arm,n*6+1,'matrix'))
    lora=b.WEIGHTS['lora4']['path']+':1:fold'
    for name,repl,extra in [('spark',{'off':'on'},()),
        ('lora8',{'4':'8',lora:b.WEIGHTS['lora8_candidate']['path']+':1:fold'},()),
        ('graph',{},('--cuda-graph','auto')),('int8',{'dit=w4a4':'dit=int8'},()),
        ('vae_fp16',{'vae-video-enc=int8':'vae-video-enc=fp16'},()),
        ('vae_int4',{'vae-video-dec=int8':'vae-video-dec=int4'},()),
        ('vae_acc',{'vae-video-dec=int8':'vae-video-dec=int8:bf16'},()),
        ('encode_cache',{},('--encode-cache','off')),('no_preload',{},('--preload-codecs','off')),
        ('compile',{},('--compile','on')),('tile',{},('--tile','256')),('prefetch',{},('--prefetch','on')),
        ('offload',{},('--offload','on')),('decode_threads',{},('--decode-threads','2'))]:
        rows.append(dry('euler4',7,name,repl,extra))
    b.save(b.OUT/'cli_validation.json',rows)
    for r in rows:print(r['tag'],r['arm'],r['size'],r['exit_code'],*r.get('reason',[])[:1])
if __name__=='__main__':main()
