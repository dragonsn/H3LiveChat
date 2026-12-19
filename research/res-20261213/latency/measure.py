"""Isolated v0.5.19 benchmark. Run with .venv Python -B, names from CONFIG and optional step suffix."""
import sys,os,time,shutil,subprocess,secrets,traceback,threading,tempfile,json,copy,re
from pathlib import Path
import httpx
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import bench as b, exclusive as ex, trial
b.TARGETS=['320x512']
CONFIG=dict(base={},spark={'spark':'on'},low={'spark':'on','spark-min-rows':'4096'},
            auto={'cuda-graph':'auto'},graph={'cuda-graph':'on'},ref={'ref-cache':'on'},
            reuse={'step-cache':'reuse'},tea={'step-cache':'tea'},taylor={'step-cache':'taylor'},
            uncached={'encode-cache':'off'},bf={'dec':'int8:bf16'},fp={'enc':'fp16'},
            park={'residency':'park'},lazy={'preload-codecs':'off'},end={},again={},nofp={'enc':'fp16','encode-cache':'off'})
for name,k,w in [('k10','.1','.2'),('k40','.4','.2'),('w0','.2','0'),('all10','.1','0'),('w50','.2','.5')]:
    CONFIG[name]={**CONFIG['low'],'spark-topk':k,'spark-warmup':w}
for name in ('park','lazy','auto','graph'):
    CONFIG[name+'2']=CONFIG[name]
DEFAULT={'spark':'off','spark-min-rows':'12288','spark-warmup':'0.2','spark-topk':'0.2','cuda-graph':'off','step-cache':'off','encode-cache':'on','ref-cache':'off','residency':'keep','preload-codecs':'on'}
def spec_for(name,n):
    cfg={**DEFAULT,**CONFIG[name]}
    s=b.plan('ancestral3' if n==3 else 'euler4')
    a=s['args']
    a[a.index('vae-video-enc=int8')]='vae-video-enc='+cfg.pop('enc','int8')
    a[a.index('vae-video-dec=int8')]='vae-video-dec='+cfg.pop('dec','int8')
    for k,v in cfg.items():
        if '--'+k in a:a[a.index('--'+k)+1]=v
        else:a.extend(['--'+k,v])
    s['jobs']=s['jobs'][:3]
    if name in ('base','uncached','end'):
        for i in [2,2,1]:
            j=copy.deepcopy(s['jobs'][i]);j['role']='repeat' if i==2 else 'return'
            s['jobs'].append(j)
    s['design']='320x512 only, 100 requested, generated audio. Cold W, then changed A,B. Optional repeat B,B and return A.'
    return s

def one(name,n,board,staged,deadline):
    b.guard()
    s=spec_for(name,n)
    folder=HERE/(name+'-'+str(n));folder.mkdir()
    b.save(folder/'plan.json',s)
    print(time.strftime('%T'),folder.name,'launch',flush=True)
    with tempfile.TemporaryDirectory(dir=folder,prefix='work-') as tmp:
        private=Path(tmp)
        d=private/'cache/w4a4';d.mkdir(parents=True)
        os.link(staged,d/Path(b.WEIGHTS['w4a4_cache']['path']).name)
        token=secrets.token_hex(24)
        env={k:v for k,v in os.environ.items() if not k.upper().startswith('TELA_')}
        env.update(TELA_API_KEY=token,TELA_MODELS=str(b.ROOT/'runtime/models'),COMFYUI_MODELS='D:/AI/models',
            TELA_CACHE=str(private/'cache'),TELA_OUTPUT_DIR=str(folder),TMP=tmp,TEMP=tmp,CUDA_CACHE_PATH=str(private/'cuda'))
        stderr=folder/'server.log'
        with stderr.open('wb') as log,httpx.Client(base_url=f'http://{b.HOST}:{b.PORT}',headers={'Authorization':'Bearer '+token},trust_env=False,timeout=60) as c:
            start=time.monotonic()
            child=subprocess.Popen(s['args'],env=env,cwd=folder,stdout=log,stderr=log,creationflags=subprocess.CREATE_NO_WINDOW)
            def stop():
                if child.poll() is None:child.terminate()
            timer=threading.Timer(min(180,deadline-time.time()),stop);timer.start()
            try:
                b.ready(c,child)
                head=stderr.read_text(encoding='utf8',errors='replace')
                parked=CONFIG[name].get('residency')=='park'
                b.check(('GB parked' if parked else '50/50') in head and 'w4a4 cache hit' in head,'Check header')
                init=time.monotonic()-start
                b.save(folder/'ready.json',b.get(c,'/health').json())
                print(time.strftime('%T'),child.pid,'ready',round(init,2),flush=True)
                rows=[]
                for i,j in enumerate(s['jobs']):
                    if time.time()>deadline-15 or (HERE/'stop').exists():break
                    paired=ex.Paired(board,child.pid)
                    begin=len(stderr.read_bytes().splitlines())+1
                    try:
                        run=trial.work if parked or CONFIG[name].get('preload-codecs')=='off' else b.work
                        row=run(c,paired,j,folder,stderr,i,child)
                    finally:paired.close(folder/f"{i:02d}-{j['role']}.pdh.csv")
                    loglines=stderr.read_bytes().splitlines()
                    samples=paired.samples
                    row.update(case=name,n=n,pid=child.pid,seed=j['wire']['seed'],ready_s=init,
                               log_start=begin,log_end=len(loglines),peak_dedicated_MiB=max(v[2] for v in samples)/2**20,
                               pdh_gap_ms=1000*max(b1[1]-a[1] for a,b1 in zip(samples,samples[1:])))
                    rows.append(row);b.save(folder/'rows.json',rows)
                    print(time.strftime('%T'),folder.name,i,round(row['wall_s'],4),row['text'],row['cuda_graph'],row['peak_board_MiB'],flush=True)
                    b.check(row['min_free_MiB']>=1536 and row['streamed_blocks']=='0/50','Pressure')
            finally:
                timer.cancel();stop();child.wait(timeout=30)
                print(time.strftime('%T'),child.pid,'exit',child.returncode,flush=True)
def main(args):
    b.guard()
    board=b.Board()
    deadline=float(os.environ.get('LAT_END',time.time()+3200))
    try:
        with tempfile.TemporaryDirectory(dir=HERE,prefix='stage-') as work:
            staged=Path(work)/'weights'
            b.check(shutil.disk_usage(HERE).free>20*2**30,'space')
            shutil.copyfile(b.WEIGHTS['w4a4_cache']['path'],staged)
            for case in args:
                name,_,steps=case.partition(':')
                for n in map(int,steps or '34'):
                    if time.time()>deadline-65 or (HERE/'stop').exists():return
                    time.sleep(1)
                    b.check(board.sample()[3]>=20*1024,'Not idle')
                    try:one(name,n,board,staged,deadline)
                    except Exception:traceback.print_exc()
    finally:board.close()
if __name__=='__main__':main(sys.argv[1:])
