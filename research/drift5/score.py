"""Measure the actual delivered pictures. Secondary raw score uses the identical frame map."""
from run import *
import csv,statistics as stats
sys.path.insert(0,str(D.parent/'drift3'))
import measure as m
cv.setNumThreads(2)
sf=cv.FaceRecognizerSF.create(str(ROOT/'releases/latent-handoff/sface-int8.onnx'),'')
zoom=cv.FaceDetectorYN.create(str(ROOT/'tools/vision/face_detection_yunet_2026may.onnx'),'',(384,384),.65)
def detect(b):
    fs=m.net.detect(b)[1]
    if fs is not None:
        f=max(fs,key=lambda f:f[2]*f[3])
        if f[2]>=25 and 64<=f[0]+f[2]/2<256 and 78<=f[1]+f[3]/2<270:
            return f,1
    fs=zoom.detect(cv.resize(b[78:270,64:256],(384,384)))[1]
    if fs is None:return None,0
    f=max(fs,key=lambda f:f[2]*f[3]).copy()
    f[:14]/=2
    f[:2]+=[64,78]
    f[4:14].reshape(-1,2)[:]+=[64,78]
    if f[2]<25:return None,0
    return f,2
def desc(b,f):
    d=sf.feature(sf.alignCrop(b,f)).copy().ravel()
    return d/np.linalg.norm(d)
def metrics(b,prior):
    v=cv.cvtColor(b,cv.COLOR_BGR2GRAY)
    g=cv.magnitude(cv.Sobel(v,cv.CV_32F,1,0),cv.Sobel(v,cv.CV_32F,0,1))
    f,kind=detect(b)
    r=dict(e100=100*(g>100).mean(),delta=cv.absdiff(b,prior).mean(),detect=kind,rmse='',skin='',white='',nose='',cos='',dark='')
    if not kind:return r
    src=f[4:14].reshape(5,2)
    a,z=src-src.mean(0),m.dst-m.dst.mean(0)
    u,s,w=np.linalg.svd(a.T@z)
    rot=(u@w)*s.sum()/(a*a).sum()
    xy=m.dst.mean(0)-src.mean(0)@rot
    tr=np.column_stack([rot.T,xy-[38,100]])
    err=np.sqrt(((src@rot+xy-m.dst)**2).mean())
    r.update(rmse=err)
    crop=cv.warpAffine(b,tr,(200,280))
    y=cv.cvtColor(crop,cv.COLOR_BGR2GRAY).astype('f')
    lo=m.blur(y,6)
    rel=100*(m.blur(y,.85)-lo)/(lo+1)
    if not (f[0]>=10 and f[0]+f[2]<=310 and f[1]>40 and f[1]+f[3]<482):return r
    skin=y[m.skin].mean()
    r.update(skin=skin,white=100*(y[m.skin]>=240).mean(),nose=np.percentile(rel[m.regions['nose']],99),
             cos=ref@desc(b,f),dark=int(skin<160))
    return r
def video(path):
    cap=cv.VideoCapture(str(path))
    while True:
        ok,b=cap.read()
        if not ok:break
        yield b
    cap.release()
anchor=list(video(segment('anchor',6).with_suffix('.raw.mp4')))[-1]
ref=desc(anchor,detect(anchor)[0])
def write(p,rows):
    with p.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader()
        for r in rows:w.writerow({k:round(float(v),6) if isinstance(v,(np.floating,float)) else v for k,v in r.items()})
def avg(rows,k):
    seq=[float(r[k]) for r in rows if r[k]!='']
    return stats.mean(seq) if seq else float('nan')
def score(tag,raw=False):
    folder=TMP/tag
    fp=folder/('native.csv' if raw else 'frames.csv')
    if fp.exists():return
    prior=anchor if raw else cv.imread(str(segment('anchor',6).with_suffix('.png')))
    rows=[]
    for j in range(7,11):
        p=segment(tag,j)
        r=read(p.with_suffix('.json'))
        seq=video(p.with_suffix('.raw.mp4' if raw else '.mp4'))
        n=0
        for i,b in enumerate(seq):
            if raw and (i<22 or i-22 in r['drop']):continue
            rows.append(dict(tag=tag,segment=j,f=n,**metrics(b,prior)))
            n+=1
            prior=b
        assert n==r['new']
    write(fp,rows)
    print(tag,'raw' if raw else 'pub',len(rows),sum(r['cos']!='' for r in rows),
          sum(int(r['dark'] or 0) for r in rows),*[round(avg(rows,k),3) for k in ('skin','e100','white','nose','cos','delta')],flush=True)
if __name__=='__main__':
    for tag in sys.argv[1:]:
        score(tag)
        score(tag,True)
