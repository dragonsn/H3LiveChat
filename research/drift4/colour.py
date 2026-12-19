"""Estimate overlap correction on decoded exports, plus retained first 80 frames."""
from score_sato import *
def cv_frames(p,i,j):
    cap=cv.VideoCapture(str(p));cap.set(1,i)
    z=[cap.read()[1] for k in range(i,j)]
    cap.release()
    return np.stack(z)
def skin_mean(x):
    try:return float(m.features(x)[0]['skin_y'])
    except ValueError:return np.nan
def run(prefix,first,last):
    rows=[]
    # Incremental scoring may begin at any shot. Compare against the chain's
    # original seed, even when processing a single later segment.
    seed=next(i for i in range(1,first+1) if (s/f'{prefix}{i}.api.json').exists())
    root=cv_frames(base/'input'/read(s/f'{prefix}{seed}.api.json')['264']['inputs']['file'],0,80)
    for n in range(first,last+1):
        label=prefix+str(n)
        src=base/'input'/read(s/f'{label}.api.json')['264']['inputs']['file']
        p=video(label,'raw');q=video(label,'join')
        j=int(cv.VideoCapture(str(q)).get(7));r=int(cv.VideoCapture(str(p)).get(7));cut=j-r
        ref=cv_frames(src,cut,cut+8).astype('f')
        cur=cv_frames(p,0,8).astype('f')
        def stats(x):
            flat=x.reshape(-1,3).astype('d')
            return flat.mean(0),flat.std(0,ddof=1)
        m1,s1=stats(ref);m2,s2=stats(cur)
        gain=np.clip(s1/s2,.5,2)
        raw=cv_frames(p,r-24,r)
        joined=cv_frames(q,j-24,j)
        estimated=np.round(np.clip((raw.astype('f')-m2)*gain+m1,0,255)).astype('uint8')
        initial=cv_frames(q,0,80)
        prev=cv_frames(src,0,80)
        def sy(z):return np.nanmean([skin_mean(x) for x in z])
        def y(z):return z.mean((0,1,2))@np.array([.114,.587,.299])
        def diff(a,b):return np.mean(abs(a.astype('f')-b))
        rows.append(dict(label=label,gain=gain.mean(),blue=gain[0],green=gain[1],red=gain[2],
            endRawY=sy(raw),endEstimatedY=sy(estimated),endJoinedY=sy(joined),
            endFullRaw=y(raw),endFullEstimated=y(estimated),endFullJoined=y(joined),
            final_mae=diff(joined,raw),residual_mae=diff(joined,estimated),first80_full_y=y(initial),
            first80_full_y_shift=y(initial)-y(root),first80_mae=diff(root,initial),first80_step=diff(prev,initial)))
    m.write(s/(prefix+'.colour.csv'),rows)
if __name__=='__main__':run(sys.argv[1],int(sys.argv[2]),int(sys.argv[3]))

