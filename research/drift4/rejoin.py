"""Fixed cut, fixed decoded ComfyUI raw clips. Simulate joining in memory without another codec pass."""
from valid import *
from colour import cv_frames
def end(frames):
    a=[calc(img) for img in np.rint(frames[-24:]).astype('uint8')]
    ok=[t for t in a if t['valid'] and t['coverage']>=.99 and t['nose_cov']>=.99 and t['rmse']<3.5]
    return np.mean([t['visibleY'] for t in ok]) if len(ok)==24 else float('nan')
def replay(prefix):
    first=cv_frames(live(1,'.raw.mp4'),0,124).astype('f')
    prev={key:first for key in ['off','mean','contrast']}
    def stats(x):
        v=x.reshape(-1,3).astype('d')
        return v.mean(0).astype('f'),v.std(0,ddof=1).astype('f')
    out=[]
    for r in csv.DictReader((s/f'{prefix}.seams.csv').open()):
        y=dict(label=r['label'],actual_seam=r['seam_actual'])
        raw=cv_frames(video(r['label'],'raw'),0,int(r['raw'])).astype('f')
        drop=int(r['drop'])
        m2,s2=stats(raw[:8])
        for mode,tail in prev.items():
            cut=len(tail)-drop
            m1,s1=stats(tail[cut:cut+8])
            gain=np.clip(s1/s2,.5,2.) if mode=='contrast' else 1.
            nxt=raw if mode=='off' else np.clip((raw-m2)*gain+m1,0,255)
            y[mode+'_seam']=mae(tail[cut-1],nxt[0])
            y[mode+'_endY']=end(nxt)
            prev[mode]=nxt
        out.append(y)
        print(y,flush=True)
    m.write(s/f'{prefix}.rejoin.csv',out)
if __name__=='__main__':
    for prefix in sys.argv[1:]:replay(prefix)

