"""Find display scale and translation by SIFT, then compare with every published frame."""
from source import *
import cv2 as cv,numpy as np,datetime as dt,csv
from collections import Counter
cv.setNumThreads(3)
cv.setRNGSeed(42)
sift=cv.SIFT_create(240)
def desc(g):
    kp,d=sift.detectAndCompute(g,None)
    return np.float32([k.pt for k in kp]),d
def sample(g):
    return cv.resize(g[98:410,36:284],(62,78),interpolation=cv.INTER_AREA).astype(np.float32).ravel()
def frames(p):
    cap=cv.VideoCapture(str(p))
    while True:
        ok,b=cap.read()
        if not ok:break
        yield cv.cvtColor(b,cv.COLOR_BGR2GRAY)
    cap.release()
def run():
    starts=starts_by_token()
    ref=starts[1]
    rows=[];keys=[];pts=[];des=[];indexed=[]
    for n in range(1,12):
        for j,g in enumerate(frames(live(n))):
            rows.append(sample(g));keys.append((n,j))
            if j%12==0 or j==118:
                kp,ds=desc(g);pts.append(kp);des.append(ds);indexed.append((n,j))
    flann=cv.FlannBasedMatcher(dict(algorithm=1,trees=5),dict(checks=60))
    flann.add(des);flann.train()
    X=np.array(rows)
    sel=np.array([v[0] for v in keys])
    found=[]
    for f,g in enumerate(frames(MOV)):
        if f%15 and f!=1214:continue
        small=cv.resize(g[160:1010],(324,510),interpolation=cv.INTER_AREA)
        kp,ds=desc(small)
        pairs=flann.knnMatch(ds,k=2)
        best=Counter(m.imgIdx for m,b in pairs if m.distance<.92*b.distance).most_common(4)
        candidates=[]
        for idx,_ in best:
            matches=cv.BFMatcher().knnMatch(ds,des[idx],k=2)
            good=[m for m,b in matches if m.distance<.78*b.distance]
            if len(good)<6:continue
            src=np.array([pts[idx][m.trainIdx] for m in good])
            dst=np.array([kp[m.queryIdx] for m in good])
            a,mask=cv.estimateAffinePartial2D(src,dst,ransacReprojThreshold=2.3)
            if a is None or not .87<a[0,0]<1.55 or abs(a[0,1])>.04:continue
            ix=mask.ravel()>0
            x,y=src[ix],dst[ix]
            u,v=x-x.mean(0),y-y.mean(0)
            s=(u*v).sum()/(u*u).sum()
            tx,ty=(y-s*x).mean(0)
            candidates.append((int(ix.sum()),float(s),float(tx),float(ty)))
        if not candidates:
            print('skip',f);continue
        nin,s,tx,ty=max(candidates)
        a=np.float32([[s,0,tx],[0,s,ty]])
        z=cv.warpAffine(small,a,(320,512),flags=cv.INTER_LINEAR|cv.WARP_INVERSE_MAP)
        vec=sample(z)
        err=np.mean(np.abs(X-vec),axis=1)
        k=err.argmin()
        n,j=keys[k]
        alt=err[sel!=n].min()
        t=f/30
        offset=starts.get(n,ref)-ref+j/24-t
        found.append(dict(mov_frame=f,t=round(t,4),idle=n,key=K.get(n,'speech3'),frame=j,
                          inliers=nin,scale=round(s/.6,4),x=round(tx/.6,2),y=round(ty/.6+160,2),
                          mae=round(float(err[k]),3),other_mae=round(float(alt),3),
                          playing=dt.datetime.fromtimestamp(starts[n],dt.timezone(dt.timedelta(hours=8))).isoformat(timespec='milliseconds') if n in starts else '',
                          offset=round(offset,4)))
    with (W/'alignment.csv').open('w',newline='') as fp:
        w=csv.DictWriter(fp,fieldnames=found[0]);w.writeheader();w.writerows(found)
    print('ref',dt.datetime.fromtimestamp(ref))
    for n in range(1,12):
        q=[v for v in found if v['idle']==n]
        if q:print(n,len(q),q[0]['t'],q[-1]['t'],q[0]['frame'],q[-1]['frame'],*[round(np.median([v[k] for v in q]),3) for k in ('mae','other_mae','scale','offset')])
if __name__=='__main__':run()

