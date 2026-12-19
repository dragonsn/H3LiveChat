"""Post-only sensitivity on real ref exports. No new sampling, no cascading lossy encode."""
from tables import *
def stats(x):
    vals=x.reshape(-1,3).astype('d')
    return vals.mean(0).astype('f'),vals.std(0,ddof=1).astype('f')
def run_all():
    data=[];first=np.stack(list(frames(live(2)))).astype('f')
    prev=dict.fromkeys(['off','mean','contrast'],first)
    for n in range(1,11):
        k='ref'+str(n)
        if not (out/(k+'_raw.csv')).exists():break
        p=video(k,'raw')
        raw=np.stack(list(frames(p))).astype('f')
        net=length(video(k,'join'))-length(live(2) if n==1 else video('ref'+str(n-1),'join'))
        drop=len(raw)-net
        a,b=stats(raw[:8])
        for mode,tail in prev.items():
            cut=len(tail)-drop
            x,y=stats(tail[cut:cut+8])
            gain=np.clip(y/b,.5,2.) if mode=='contrast' else np.ones(3,'f')
            z=raw if mode=='off' else np.clip((raw-a)*gain+x,0,255)
            prev[mode]=z
            key=k+'_memory_'+mode
            target=out/(key+'.csv')
            checksum=out/(key+'.sha256')
            digest=hashlib.sha256(z.tobytes()).hexdigest()
            if mode=='off':rr=get(k+'_raw')[-net:]
            else:
                if not target.exists() or not checksum.exists() or checksum.read_text()!=digest:
                    write(target,[dict(frame=i,**measure(v)) for i,v in enumerate(np.rint(z[drop:]).astype('uint8'),drop)])
                    checksum.write_text(digest)
                rr=get(key)
            data.append(dict(step=n,mode=mode,gain=gain.mean(),seam=np.mean(abs(tail[cut-1]-z[0])),
                overlap=np.mean(abs(tail[cut:cut+8]-z[:8])),**safe(rr)))
            print(n,mode,*[round(data[-1][t],2) for t in ['seam','gain','E100','ok_skinY','ok_white240','ok_nose_white']],flush=True)
        write('ref_rejoin.csv',data)
if __name__=='__main__':run_all()
