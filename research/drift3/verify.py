"""Audit source chain, local jobs, and image-to-log agreement. No service calls."""
from measure import *
import sys,datetime as dt
sys.path.insert(0,str(REL))
from app import handoff
def audit():
    rows=[]
    for n in range(1,12):
        req=request(n);sub=read(live(n,'.raw.submitted.json'))
        p=tail(n-1) if n>1 else REL/'handoff-cache'/SESSION/'0003.tail.safetensors'
        assert Path(req['_context'])==p and req['_digest']==sha(p)==sub['parent_sha256']
        assert sub['prompt']==req['prompt']==request(1)['prompt']
        assert sub['canvas'] and not sub['refs'] and not sub['first_frame']
        assert sub['tail_header']=='7'
        assert sha(tail(n))==read(live(n,'.tail.handoff'))['sha256']
        t=handoff.read_tail(p.read_bytes(),'320x512')
        buf=handoff.canvas(p.read_bytes(),'320x512',124)
        parts=np.frombuffer(buf,dtype='<f4',offset=8+int.from_bytes(buf[:8],'little')).reshape(24,37,32,20)
        assert np.array_equal(t[:,-2:],parts[:,:2]) and not np.any(parts[:,2:])
        rows.append(dict(n=n,token=K[n],job_id=sub['job_id'],parent=sha(p),tail=sha(tail(n)),
                         head_prefix_rms=np.sqrt((t[:,-2:]**2).mean()),
                         mp4=sha(live(n)),seed=req['seed'],steps=req['steps']))
    write('lineage.csv',rows)
    jobs=[];diff=[]
    for f in sorted(W.glob('*/jobs.jsonl')):
        for line in f.read_text().splitlines():
            a=json.loads(line);n=a['n'];mode=a['label'];dr=f.parent
            raw=dr/f'{n}.raw.mp4';dest=dr/f'{n}.mp4'
            sub=read(dr/f'{n}.raw.submitted.json');q=read(dr/f'{n}.request.json')
            assert sub['job_id']==a['id'] and sha(raw)==a['raw'] and sha(dest)==a['published']
            assert a['queued']==a['busy']==0
            assert sub['handoff']==a['mode'] and sub['canvas']==(a['mode']=='latent')
            assert sub['refs']==sub['first_frame']==(a['mode']=='off')
            if a['mode']=='latent':
                assert q['_digest']==sha(dr/f'{n-1}.tail.safetensors')
                assert sha(dr/f'{n}.tail.safetensors')==a['tail']
            else:
                assert Path(q['first_frame']).name==f'{n-1}.tail.png' and q['refs']==[q['first_frame']]
                assert np.array_equal(frame(dest,123),cv.imread(str(dr/f'{n}.tail.png')))
                assert sha(dr/f'{n}.tail.png')==a['tail']
            if mode=='latent':
                assert a['raw']==sha(live(n,'.raw.mp4')) and a['tail']==sha(tail(n))
                assert {**q,'_context':request(n)['_context']}==request(n)
                l=cv.VideoCapture(str(live(n)));r=cv.VideoCapture(str(dest))
                ms=[]
                for j in range(124):
                    x=l.read()[1];y=r.read()[1]
                    ms.append(cv.absdiff(x,y).mean())
                l.release();r.release()
                diff.append(dict(n=n,exact_raw=True,exact_tail=True,exact_pub=sha(dest)==sha(live(n)),
                                 mean_bgr_mae=np.mean(ms),max_frame_mae=np.max(ms)))
            jobs.append(dict(mode=mode,n=n,job_id=a['id'],seed=q['seed'],prompt=a['prompt_sha'],seconds=a['seconds'],
                        engine_ms=a['tela']['wall_ms'],dit_ms=a['tela']['dit_ms'],cache=a['tela']['cache_hit'],
                        raw=a['raw'],tail=a['tail'],canvas=sub['canvas'],first_frame=sub['first_frame']))
    write('verified.csv',jobs);write('publish_diff.csv',diff)
    print(len(jobs),sum(j['seconds'] for j in jobs),sum(j['engine_ms'] for j in jobs))
    print('pub error',np.mean([a['mean_bgr_mae'] for a in diff]))
def clocks():
    starts=starts_by_token()
    a=list(csv.DictReader((W/'alignment.csv').open()))
    mid=[float(r['offset']) for r in a if 12<=int(r['frame'])<=110]
    delta=np.median(mid)
    print('mid',len(mid),'offset',delta,'MAD',np.median(abs(np.array(mid)-delta)))
    zero=starts[1]+delta
    rows=[]
    for n,t in sorted(starts.items()):
        q=[r for r in a if t-zero<=float(r['t'])<starts.get(n+1,t+6)-zero]
        good=[r for r in q if int(r['idle'])==n]
        rows.append(dict(n=n,token=K[n],playing_local=dt.datetime.fromtimestamp(t).isoformat(timespec='milliseconds'),
             estimated_start=t-zero,count=len(q),matched=len(good),median_mae=np.median([float(r['mae']) for r in good]) if good else '',
             next_gap=starts[n+1]-t-124/24 if n+1 in starts else ''))
    write('timing.csv',rows)
    print(sum(z['matched'] for z in rows),len(a))
if __name__=='__main__':audit();clocks()
