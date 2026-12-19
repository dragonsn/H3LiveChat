"""Audit raw counters, job metadata and logs, then export per-trial and paired measurements."""
from pathlib import Path
import csv,json,re,sys,statistics as st
D=Path(__file__).resolve().parent
def load(p):return json.loads(p.read_text('utf8'))
def save(name,rows):
    with (D/name).open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,list(rows[0]));w.writeheader();w.writerows(rows)
def raw():
    out=[]
    for path in sorted(D.glob('*-?/rows.json'),key=lambda p:p.stat().st_mtime):
        folder=path.parent
        plan=load(folder/'plan.json')
        logs=(folder/'server.log').read_text('utf8',errors='replace').splitlines()
        for r,j in zip(load(path),plan['jobs']):
            i=r['trial']
            f=folder/f"{i:02d}-{r['role']}"
            obj=load(f.with_suffix('.json'))
            job=obj['job']
            wire=j['wire']
            assert job['status']=='completed' and job['frames']==107 and job['size']==wire['size']=='320x512'
            assert wire['frames']==100 and wire['seed']==r['seed']
            assert wire['steps']==r['n'] and wire['sampler']==['euler_ancestral','euler'][r['n']-3]
            assert job['tela']['wall_ms']/1000==r['wall_s']
            assert obj['before']['renders']==i==obj['after']['renders']-1
            r['reason']=obj['after']['residency']['degraded_reason']
            with f.with_suffix('.csv').open() as a,f.with_suffix('.pdh.csv').open() as p:
                nv=list(csv.DictReader(a));pd=list(csv.DictReader(p))
                assert [x['epoch'] for x in nv]==[x['nvml_epoch'] for x in pd]
                assert max(int(x['used_MiB']) for x in nv)==r['peak_board_MiB']
                assert max(int(x['dedicated_B']) for x in pd)/2**20==r['peak_dedicated_MiB']
            lines=logs[r['log_start']-1:r['log_end']]
            assert sum('[tela:perf]' in x for x in lines)==1 and r['schedule_logged']
            perf=next(x for x in lines if '[tela:perf]' in x)
            def perfval(k):
                m=re.search(r'\b'+k+'=([^ ]+)',perf);return m[1] if m else ''
            marked=[str(num) for num,x in enumerate(lines,r['log_start']) if re.search('^cache |^text_encoder |^decode video_vae|tela:perf|spark_fallback|[Rr]euse|step_cache|ref_cache|[Tt]ea[Cc]ache',x)]
            out.append(dict(id=folder.name,file=f.relative_to(D).as_posix(),**r,ref=perfval('ref_cache'),graph=perfval('cuda_graph'),
                perf_line=r['log_start']+lines.index(perf),evidence=','.join(marked),samples=len(nv),
                residual_ms=round(r['wall_s']*1000-sum(r[k+'_ms'] for k in ['encode','dit','decode','io']),3),
                parks=obj['after']['residency']['heap_parks'],aux=obj['after']['residency']['aux_tier'],
                preload=obj['before']['preload_codecs'],spill=obj['after']['residency']['spill_bytes']))
    return out
def pair(rows):
    d={}
    for id in dict.fromkeys(r['id'] for r in rows):
        group=[r for r in rows if r['id']==id]
        if len(group)<3:continue
        c,a,b=group[:3];n=c['n'];key=c['case']
        d[id]=dict(id=id,ready=round(c['ready_s'],3),cold=round(c['wall_s'],4),A=round(a['wall_s'],4),B=round(b['wall_s'],4),
          wall=st.median([a['wall_s'],b['wall_s']]),**{k:round(st.median([a[k+'_ms'],b[k+'_ms']]),2) for k in ['dit','encode','decode','io','residual']},
          board=max(a['peak_board_MiB'],b['peak_board_MiB']),pid=round(max(a['peak_dedicated_MiB'],b['peak_dedicated_MiB'])),
          graph=a['graph'],ref=a['ref'],text=a['text'],perfA=a['perf_line'],perfB=b['perf_line'])
    return d
if __name__=='__main__':
    r=raw();p=pair(r)
    save('trials.csv',r);save('pairs.csv',list(p.values()))
    print('jobs',len(r),'gap',max(max(a['pdh_gap_ms'],a['max_sample_interval_ms']) for a in r),'min free',min(a['min_free_MiB'] for a in r))
    print('id          ready   cold     A      B    wall   dit    enc    dec    io    rest  board   pid  graph ref text')
    for k,x in list(p.items())[-int(sys.argv[1] if len(sys.argv)>1 else 100):]:
        print(f"{k:12}"+' '.join(f"{v:6.3f}" if isinstance(v,float) and v<100 else f"{v:6.1f}" if isinstance(v,float) else str(v) for v in list(x.values())[1:-2]))
