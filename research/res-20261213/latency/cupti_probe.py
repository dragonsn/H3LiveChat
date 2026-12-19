"""CUPTI Activity capture on a private diagnostic server. Never use these timings as production measurements."""
import measure as m
import sys,os,time,tempfile,shutil,hashlib,re,collections,gzip
from pathlib import Path
b=m.b
def main(name,cases):
    folder=m.HERE/name
    b.guard()
    folder.mkdir()
    pkgs=m.HERE/'profiler_pkgs'
    dll=pkgs/'records.dll'
    lib=next(pkgs.glob('nvidia/cuda_cupti/bin/cupti64*.dll'))
    out=folder/'kernel.tsv'
    script=m.spec_for
    orig=b.work
    label='check'
    m.CONFIG[label]={}
    def spec(_,n):
        s=script('base',3)
        jobs=[]
        for tag in cases:
            key,step=tag.split('-')
            j=script(key,int(step))['jobs'][1]
            opts={**m.DEFAULT,**m.CONFIG[key]}
            j['wire'].update({k.replace('-','_'):v for k,v in opts.items() if k.startswith(('spark','ref-cache','step-cache'))})
            j['role']=tag
            jobs.append(j)
        s['jobs']=jobs;s['design']='CUPTI diagnostic. Same A, reference, first_frame and seed, compare actual CUDA kernels. Not used for timing.'
        return s
    def prof(c,board,j,*args):
        time.sleep(0.75)
        assert out.exists(),'Profiler not active'
        print('trace',j['role'],flush=True)
        start=out.stat().st_size
        z=orig(c,board,j,*args)
        time.sleep(.85)
        with out.open('rb') as f:
            f.seek(start)
            rows=f.read().decode('ascii','replace').splitlines()
        print(len(rows),'GPU records')
        counts=collections.Counter(line.split('\t')[-1] for line in rows)
        with (folder/(j['role']+'.tsv')).open('w') as f:
            for k,num in counts.most_common():print(num,k,sep='\t',file=f)
        with (folder/'offsets.tsv').open('a') as f:print(j['role'],start,out.stat().st_size,len(rows),sep='\t',file=f)
        return z
    m.spec_for=spec;b.work=prof
    board=b.Board()
    m.HERE=folder
    try:
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            staged=Path(tmp)/'weights'
            shutil.copyfile(b.WEIGHTS['w4a4_cache']['path'],staged)
            os.environ.update(CUDA_INJECTION64_PATH=str(dll),H3_BENCH_KERNELS=str(out),H3_BENCH_CUPTI=str(lib))
            m.one(label,3,board,staged,float(os.environ['LAT_END']))
    finally:
        board.close()
        if out.exists():
            with out.open('rb') as src,gzip.open(out.with_suffix('.tsv.gz'),'wb',compresslevel=2) as dest:shutil.copyfileobj(src,dest)
            out.unlink()
if __name__=='__main__':main(sys.argv[1],sys.argv[2:])
