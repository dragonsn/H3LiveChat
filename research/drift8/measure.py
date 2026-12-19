"""Read live and local exports. Cache native frame scores with content hashes."""
from run import *
import numpy as np, cv2 as cv
sys.path.insert(0,str(D7))
import score as d
cv.setNumThreads(1)
out=W/'frames'
out.mkdir(exist_ok=True)
def write(path,rows):
    if not rows:return
    keys=dict.fromkeys(k for r in rows for k in r)
    with (W/path).open('w',newline='',encoding='utf8') as fp:
        w=csv.DictWriter(fp,fieldnames=list(keys))
        w.writeheader()
        for r in rows:w.writerow({k:round(float(v),7) if isinstance(v,(np.floating,float)) else v for k,v in r.items()})
def rows(path):
    with (W/path).open('r',encoding='utf8') as fp:return list(csv.DictReader(fp))
def length(p):
    c=cv.VideoCapture(str(p))
    assert c.isOpened() and abs(c.get(5)-24)<.001,p
    n=int(c.get(7));c.release()
    return n
def frames(p,start=0,end=None):
    cap=cv.VideoCapture(str(p))
    if start:cap.set(1,start)
    try:
        for i in range(start,end if end is not None else int(cap.get(7))):
            ok,b=cap.read()
            assert ok and b.shape==(512,320,3),(p,i)
            yield b
    finally:cap.release()
def measure(b):
    m=d.metrics(b)
    fs=d.net.detect(b)[1]
    if fs is None:return m
    f=max(fs,key=lambda q:q[2]*q[3])
    a,c,w,h=np.rint(f[:4]).astype(int)
    v=cv.cvtColor(b,cv.COLOR_BGR2GRAY)
    g=d.grad(v)>100
    box=np.zeros_like(g)
    box[max(0,c):max(0,c+h),max(0,a):max(0,a+w)]=True
    m.update(box=100*box.mean(),E_in=100*(g&box).mean(),E_out=100*(g&~box).mean(),
        in_rate=100*g[box].mean(),out_rate=100*g[~box].mean())
    if 'conf' not in m:return m
    a,c,t=f[4:10].reshape(3,2)
    dx,dy=(c-a)/80
    mat=np.float32([[dx,-dy,a[0]-60*dx+100*dy],[dy,dx,a[1]-60*dy-100*dx]])
    tx,ty=cv.transform(t.reshape(1,1,2),cv.invertAffineTransform(mat)).ravel()
    x,y=d.x,d.y
    nose=(y>=99)&(y<=ty+2)&(np.abs(x-100-(tx-100)*(y-100)/max(ty-100,1))<=9)
    def warp(img):return cv.warpAffine(img,mat,(200,200),flags=cv.INTER_LINEAR|cv.WARP_INVERSE_MAP)
    valid=warp(np.ones_like(v,dtype='f'))>=.999
    u=warp(v)
    gg=d.grad(u)
    mask=d.fh|nose|d.cheek
    m.update(valid_frac=valid[mask].mean(),nose_valid=valid[nose].mean(),eye_x=(a[0]+c[0])/2,eye_y=(a[1]+c[1])/2,
        eye_angle=np.degrees(np.arctan2(dy,dx)),nose_tip_x=tx,nose_tip_y=ty)
    for name,roi in [('nose',nose),('fh',d.fh)]:
        count,_,stats,_=cv.connectedComponentsWithStats((roi&(u>=240)).astype('uint8'))
        m[name+'_largest']=100*(stats[1:,cv.CC_STAT_AREA].max() if count>1 else 0)/roi.sum()
        m[name+'_grad95']=np.percentile(gg[roi],95)
    return m
def cache(key,p,start=0):
    path=out/(key+'.csv')
    hashfile=out/(key+'.sha256')
    digest=sha(p)+' '+str(start)
    if not path.exists() or not hashfile.exists() or hashfile.read_text()!=digest:
        r=[dict(frame=i,**measure(b)) for i,b in enumerate(frames(p,start),start)]
        write(path,r)
        hashfile.write_text(digest)
        print('scored',key,len(r),flush=True)
    return [{k:float(v) if v else np.nan for k,v in a.items()} for a in rows(path)]
def avg(rr):
    keys=dict.fromkeys(k for r in rr for k in r if k!='frame')
    def mean(k):
        vals=[r[k] for r in rr if k in r and np.isfinite(r[k])]
        return np.mean(vals) if vals else np.nan
    return {k:mean(k) for k in keys}
def count(rr,k='conf'):return sum(np.isfinite(r.get(k,np.nan)) for r in rr)
def summary(rr):
    return dict(frames=len(rr),faces=count(rr),covered=sum(r.get('valid_frac',0)>=.99 for r in rr),
        dark=sum(r.get('skinY',np.nan)<160 for r in rr if r.get('valid_frac',0)>=.99),**avg(rr))
def proc(arm,n):
    label=arm+str(n)
    if arm=='live':
        p=live(n);raw=live(n,'.raw.mp4')
        return cache(label,p),cache(label+'_raw',raw,22)
    p=video(label,'join');raw=video(label,'raw')
    return cache(label,p,length(p)-length(raw)-12),cache(label+'_raw',raw)
def scan():
    for n in range(2,12):proc('live',n)
    for arm in ['same','ref','direct']:
        for n in range(1,11):
            if not (jobs/f'{arm}{n}.history.json').exists():break
            proc(arm,n)
            if n==10:cache(arm+'_final',video(arm+'10','join'))
if __name__=='__main__':scan()
