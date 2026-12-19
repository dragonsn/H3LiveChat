"""Extra trace only. Never include profiler runs in latency. Use 1.3s quiet intervals to partition GPU kernels."""
import measure as m
import sqlite3,itertools,re
from pathlib import Path
import sys,os,time,subprocess,tempfile,json,shutil,collections
b=m.b
def inside(folder,cases):
    b.guard()
    board=b.Board()
    try:
        label='diagnostic'
        m.CONFIG[label]={}
        m.HERE=folder
        spec=m.spec_for
        def multi(name,n):
            s=spec('base',n)
            jobs=[]
            for tag in cases:
                key,step=tag.split('-')
                j=spec(key,int(step))['jobs'][1]
                opts={**m.DEFAULT,**m.CONFIG[key]}
                if key!='base':
                    j['wire'].update({k.replace('-','_'):float(v) if k in ('spark-topk','spark-warmup') else int(v) if k=='spark-min-rows' else (v=='on') if k=='spark' else v for k,v in opts.items() if k.startswith('spark')})
                j['role']=tag
                jobs.append(j)
            s['jobs']=jobs;s['design']='Profiler diagnostics only, exclude from benchmark.'
            return s
        old=b.work
        def prof(c,board,j,*args):
            time.sleep(1.3)
            print('trace',j['role'],flush=True)
            try:return old(c,board,j,*args)
            except m.httpx.HTTPStatusError as e:(folder/'error.txt').write_text(e.response.text[:500],'utf8');raise
        b.work=prof
        m.spec_for=multi
        m.one(label,3,board,folder/'weights',float(os.environ['LAT_END']))
    finally:board.close()
def dump(src,out):
    db=sqlite3.connect(src)
    print(db.execute("select name from sqlite_master where type='table' and name like '%KERNEL%'").fetchall())
    if not db.execute("select name from sqlite_master where name='CUPTI_ACTIVITY_KIND_KERNEL'").fetchall():
        db.close();return
    q="""select k.start,k.end,s.value from CUPTI_ACTIVITY_KIND_KERNEL k join StringIds s on k.demangledName=s.id order by k.start"""
    idx=0;prev=0;counts=collections.Counter()
    with (out/'kernels.tsv').open('w',encoding='utf8') as f:
        for start,end,name in db.execute(q):
            if start-prev>1100000000 or not prev:
                idx+=1;print('group',idx,'gap',round((start-prev)/1e9,2))
            prev=end
            counts[idx,name]+=1
            if re.search('spar|atten|attn|topk|fidelity|flash|fused_mha|fmha|blockmask|radix',name,re.I):
                print(idx,start,end,name,sep='\t',file=f)
    with (out/'counts.tsv').open('w',encoding='utf8') as f:
        for (g,name),num in counts.items():print(g,num,name,sep='\t',file=f)
    db.close()
def launch(folder,cases):
    b.guard()
    folder.mkdir()
    nsys=Path('C:/Program Files/NVIDIA Corporation/Nsight Systems 2024.6.2/target-windows-x64/nsys.exe')
    with tempfile.TemporaryDirectory(dir=folder) as td:
        tmp=Path(td)
        staged=folder/'weights'
        try:
            shutil.copyfile(b.WEIGHTS['w4a4_cache']['path'],staged)
            cmd=[str(nsys),'profile','--sample=none','--cpuctxsw=none','--trace=cuda','--cuda-flush-interval=300','--export=sqlite','--output='+str(tmp/'profile'),sys.executable,'-B','-u',str(Path(__file__).resolve()),'child',str(folder),*cases]
            with (folder/'nsys.txt').open('wb') as log:
                r=subprocess.run(cmd,creationflags=subprocess.CREATE_NO_WINDOW,stdout=log,stderr=log)
            print('nsys exit',r.returncode)
            if (tmp/'profile.sqlite').exists():dump(tmp/'profile.sqlite',folder)
        finally:staged.unlink(missing_ok=True)
if __name__=='__main__':
    func=inside if sys.argv[1]=='child' else launch
    func(Path(sys.argv[2]).resolve(),sys.argv[3:])
