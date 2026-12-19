"""CPU-only measurements. BGR -> Y' (0..255) and S (0..255)."""
from common import *
import cv2 as cv,numpy as np,csv
cv.setNumThreads(2)
net=cv.FaceDetectorYN.create(str(ROOT/'tools/vision/face_detection_yunet_2026may.onnx'),'',(320,512),.65)
dst=np.float32([[84,226],[150,226],[102,271],[94,306],[145,306]])
Y,X=np.mgrid[100:380,38:238]
def ellipse(x,y,w,h):return ((X-x)/w)**2+((Y-y)/h)**2<=1
regions=dict(fh=ellipse(111,173,37,22),
             nose=(Y>=220)&(Y<=280)&(np.abs(X-(110-.20*(Y-220)))<8),
             cheek=ellipse(154,263,21,17)|ellipse(79,259,10,14))
skin=np.logical_or.reduce(list(regions.values()))
face=ellipse(126,244,67,102)
def align(b):
    _,faces=net.detect(b)
    if faces is None:raise ValueError('no face')
    f=max(faces,key=lambda f:f[2]*f[3])
    src=f[4:14].reshape(5,2)
    a,z=src-src.mean(0),dst-dst.mean(0)
    u,s,v=np.linalg.svd(a.T@z)
    rot=(u@v)*s.sum()/(a*a).sum()
    xy=dst.mean(0)-src.mean(0)@rot
    tr=np.column_stack([rot.T,xy-[38,100]])
    err=np.sqrt(((src@rot+xy-dst)**2).mean())
    return cv.warpAffine(b,tr,(200,280)),float(f[-1]),float(err)
def blur(a,s):return cv.GaussianBlur(a,(0,0),s)
def features(b):
    crop,conf,err=align(b)
    y=cv.cvtColor(crop,cv.COLOR_BGR2GRAY).astype('f')
    s=cv.cvtColor(crop,cv.COLOR_BGR2HSV)[:,:,1].astype('f')
    ys=blur(y,.85);yl=blur(y,6)
    rel=100*(ys-yl)/(yl+1)
    ds=blur(s,6)-blur(s,.85)
    shine=(rel>10)&(ds>6)
    v=cv.cvtColor(b,cv.COLOR_BGR2GRAY)
    g=cv.magnitude(cv.Sobel(v,cv.CV_32F,1,0),cv.Sobel(v,cv.CV_32F,0,1))
    m=dict(conf=conf,rmse=err,full_y=v.mean(),sigma=v.std(),e100=100*(g>100).mean(),
        rg=b[...,2].mean()/b[...,1].mean(),face_y=y[face].mean(),fixed_y=v[160:325,75:164].mean(),
        skin_y=y[skin].mean(),skin_s=s[skin].mean(),white=100*(y[skin]>=240).mean(),
        hot=100*(y[skin]>=225).mean(),clip=100*(y[skin]>=250).mean(),
        spec=100*shine[skin].mean(),spec8=100*((rel>8)&(ds>6))[skin].mean(),
        spec12=100*((rel>12)&(ds>6))[skin].mean(),p99=np.percentile(rel[skin],99),
        abs99=np.percentile((ys-yl)[skin],99),rim=v[200:420,0:40].mean(),bg=v[:43,:55].mean())
    for k,z in regions.items():
        m[k+'_y']=y[z].mean()
        m[k+'_s']=s[z].mean()
        m[k+'_spec']=100*shine[z].mean()
        m[k+'_p99']=np.percentile(rel[z],99)
        m[k+'_abs99']=np.percentile((ys-yl)[z],99)
        m[k+'_white']=100*(y[z]>=240).mean()
        m[k+'_q99']=np.percentile(y[z],99)
    return m,crop,y,shine
def write(name,rows):
    with (W/name).open('w',newline='') as fp:
        w=csv.DictWriter(fp,fieldnames=rows[0]);w.writeheader()
        for a in rows:w.writerow({k:round(float(v),5) if isinstance(v,(float,np.floating)) else v for k,v in a.items()})
def sample(mode,n):
    if mode=='online':return live(n)
    if mode=='raw':return live(n,'.raw.mp4') if n else D/'0003.attempt0.h3.mp4'
    return W/mode/f'{n}.raw.mp4'
def frame(path,j):
    cap=cv.VideoCapture(str(path));cap.set(1,j);ok,b=cap.read();cap.release()
    assert ok
    return b
def analyze():
    rows=[];summ=[];bounds=[]
    for mode,seq in [('online',range(11)),('raw',range(11)),('latent',range(5,11)),('off',range(5,11))]+[(m,[7]) for m in ['nobloom','neutral','seed44','pixel7','literal','light','scene']]:
        prev=None
        if seq[0]:
            src='online' if mode in ('off','pixel7','literal') else 'raw'
            prev=features(frame(sample(src,seq[0]-1),123))
        for n in seq:
            cap=cv.VideoCapture(str(sample(mode,n)));part=[]
            while True:
                ok,b=cap.read()
                if not ok:break
                res=features(b)
                m,crop,y,shine=res
                if not part and prev is not None:
                    pm,_,py,ps=prev
                    a=(py>=240)&skin;z=(y>=240)&skin
                    bounds.append(dict(mode=mode,n=n,prev_y=pm['skin_y'],head_y=m['skin_y'],
                        step=m['skin_y']-pm['skin_y'],mae=np.abs(y-py)[skin].mean(),
                        white_prev=pm['white'],white_head=m['white'],spec_prev=pm['spec'],spec_head=m['spec'],
                        white_iou=(a&z).sum()/max(1,(a|z).sum()),
                        spec_iou=(ps&shine&skin).sum()/max(1,((ps|shine)&skin).sum())))
                part.append(m);rows.append(dict(mode=mode,n=n,f=len(part)-1,**m))
                prev=res
            cap.release()
            assert len(part)==(124 if n else (107 if mode=='raw' else 100))
            for key,group in [('all',part),('first12',part[:12]),('last12',part[-12:]),('last24',part[-24:])]:
                summ.append(dict(mode=mode,n=n,window=key,**{k:np.mean([a[k] for a in group]) for k in part[0]}))
            print(mode,n,'Y/S/white/spec:',*[round(float(summ[-4][k]),2) for k in ('skin_y','skin_s','white','spec')],flush=True)
    write('frames.csv',rows);write('windows.csv',summ);write('boundaries.csv',bounds)
if __name__=='__main__':analyze()

