"""Read existing outputs only. Run from H3LiveChat with the project venv."""
import os
os.environ.update(OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',OPENCV_LOG_LEVEL='ERROR')
from pathlib import Path
import json,csv,hashlib,sys
import numpy as np
import cv2 as c
c.setNumThreads(1)
c.ocl.setUseOpenCL(False)
out=Path(__file__).resolve().parent
live=Path('releases/director-20261213-live')
main=live/'runtime/4f6711f07cdb'
lat=Path('research/res-20261213/latency')
read=lambda p:json.loads(p.read_text('utf-8-sig'))
det=c.FaceDetectorYN.create('tools/vision/face_detection_yunet_2026may.onnx','',(320,512),.75)
def write(name,rows):
    with (out/name).open('w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        for r in rows:w.writerow({k:round(float(v),6) if isinstance(v,(float,np.floating)) else v for k,v in r.items()})
def high(y):
    f=y.astype('float32')
    d=f-c.GaussianBlur(f,(7,7),1.)
    return c.norm(d,c.NORM_L2SQR)/d.size
def global_m(a):
    y=c.cvtColor(a,c.COLOR_BGR2GRAY)
    b,g,r=c.mean(a)[:3]
    hist=np.bincount(y.ravel(),minlength=256).cumsum()
    return dict(Y=y.mean(),C=y.std(),R=r,G=g,B=b,RG=r/g,BG=b/g,H=high(y),P99=np.searchsorted(hist,.99*y.size),clip=(y>=250).mean()*100)
def face(a):
    det.setInputSize(a.shape[1::-1])
    faces=det.detect(a)[1]
    if faces is None:return {}
    u=max(faces,key=lambda b:b[2]*b[3])
    x,y,w,h=u[:4]
    ret=dict(faces=len(faces),score=u[-1],width=w,cx=x+w/2,cy=y+h/2)
    l,r,n=u[4:10].reshape(3,2)
    v=r-l; d=np.linalg.norm(v); mid=(l+r)/2
    ret.update(eyes=d)
    if len(faces)!=1 or d<14 or abs(np.dot(n-mid,v))>.36*d*d:return ret
    m=np.array([[v[0],v[1]],[-v[1],v[0]]])*24/(d*d)
    A=np.column_stack([m,[32,25]-m@mid])
    # 4x sampling then area reduction limits aliasing on close-ups.
    big=A*4
    big[:,2]+=1.5
    crop=c.resize(c.warpAffine(a,big,(256,288)),(64,72),interpolation=c.INTER_AREA)
    yy,xx=np.ogrid[:72,:64]
    roi=((xx-32)/24)**2+((yy-35)/29)**2<1
    if not c.warpAffine(np.full(a.shape[:2],255,np.uint8),A,(64,72))[roi].min()==255:return ret
    f=c.cvtColor(crop,c.COLOR_BGR2GRAY).astype('float32')
    patch=f[roi];p50,p95=np.percentile(patch,[50,95])
    lap=c.Laplacian(f,c.CV_32F)[roi]
    grad=c.magnitude(c.Sobel(f,c.CV_32F,1,0),c.Sobel(f,c.CV_32F,0,1))[roi]
    b,g,r=crop[roi].mean(axis=0)
    return dict(**ret,F=lap.var(),Fn=lap.var()/max(patch.var(),1),FY=patch.mean(),FC=patch.std(),FRG=r/g,FBG=b/g,FP95=p95,HL=p95-p50,HG=grad[patch>=p95].mean())
def video(path):
    cap=c.VideoCapture(str(path),c.CAP_FFMPEG,[c.CAP_PROP_N_THREADS,1])
    assert cap.isOpened(),path
    N=int(cap.get(c.CAP_PROP_FRAME_COUNT));idx=set(np.rint(np.linspace(0,N-1,11)).astype(int))
    frames=[]; thumbs=[]; ys=[]
    for j in range(N):
        ok,a=cap.read()
        assert ok and a.shape in [(512,320,3),(320,512,3)],(path,j,a.shape)
        ys.append(c.mean(c.cvtColor(a,c.COLOR_BGR2GRAY))[0])
        if j in idx:
            if j==0:first=a
            frames.append(dict(frame=j,**global_m(a),**face(a)))
            thumbs.append(c.resize(a,(20,32),interpolation=c.INTER_AREA).astype(float))
    cap.release()
    res=dict(N=N,Yall=np.mean(ys),valid=sum('F'in r for r in frames))
    for k in ['Y','C','R','G','B','RG','BG','H','P99','clip','eyes','width','cx','cy','F','Fn','FY','FC','FRG','FBG','FP95','HL','HG']:
        vals=[r[k] for r in frames if k in r]
        if len(vals)>=6:res[k]=np.median(vals) if k in ('eyes','width','cx','cy','F','Fn','FY','FC','FRG','FBG','FP95','HL','HG') else np.mean(vals)
    return res,frames,np.array(thumbs),first,a
def side(t):return t[..., [0,1,2,3,16,17,18,19],:]
def mae(a,b):return np.mean(np.abs(a.astype(float)-b))
def session(d):
    rows=[];samples=[];prev=None;depth=0
    for i,p in enumerate(sorted(d.glob('*.attempt0.h3.request.json')),1):
        assert int(p.name[:4])==i
        q=read(p);pr=q['prompt'].lower()
        paths=[Path(z) for z in q.get('refs',[]) + ([q['first_frame']] if 'first_frame' in q else [])]
        edge=d.resolve()/f'{i-1:04d}.tail.png' in paths
        depth=depth+1 if edge else 0
        mode=('R' if 'refs'in q else '')+('F' if 'first_frame'in q else '') or 'none'
        row=dict(i=i,mode=mode,edge=int(edge),depth=depth,steps=q['steps'],seed=q['seed'],prompt_len=len(pr),porcelain=pr.count('porcelain skin'),soft=pr.count('soft, natural lighting'),warm=pr.count('warm lighting'),context=hashlib.sha256(pr.split('<picture 1>.')[-1].split('clean live-action')[0].strip().encode()).hexdigest()[:10])
        if d==main:
            static=pr.split('clean live-action')[0].strip()
            for prefix in ['the person in <picture 1>. ','one person. ','one woman. ','one man. ']:
                if static.startswith(prefix):
                    row['static']=hashlib.sha256(static[len(prefix):].encode()).hexdigest()[:10]
                    break
        row['frames']=q['frames']
        row['portrait']=int(bool(q.get('refs')) and 'characters' in paths[0].parts)
        tail=c.imread(str(d/f'{i:04d}.tail.png'))
        for src,suf in [('pub','.mp4'),('raw','.attempt0.h3.mp4')]:
            m,f,t,head,last=video(d/f'{i:04d}{suf}')
            samples.extend(dict(i=i,src=src,**k) for k in f)
            row.update({('' if src=='pub' else 'raw_')+k:v for k,v in m.items()})
            row[src+'_tail_mae']=mae(last,tail)
            if src=='pub':
                avg=np.median(t,axis=0)
                row['side_motion']=mae(side(t[0]),side(t[-1]))
                if prev is not None:
                    row['side_change']=mae(side(avg),side(prev))
                    row['jump']=mae(old,head)
                prev=avg;old=last
            else:
                row['png_exact']=int(np.array_equal(last,tail))
                if edge:
                    row['in_head']=mae(anchor,head)
                    row['in_tail']=mae(anchor,tail)
                    row['dYhead']=f[0]['Y']-prior['Y']
        prior=global_m(tail);anchor=tail
        row.update({'tail_'+k:v for k,v in prior.items()})
        rows.append(row)
    write(d.name+'.csv',rows);write(d.name+'_frames.csv',samples)
    print(d.name,len(rows),flush=True)
def bench():
    rows=[]
    for n in [3,4]:
        base=read(lat/f'base-{n}/plan.json')
        for case in ['base','end','dec4','spark','k10','ref','reuse','vstack0','vk10','vconfirm','all10','kref','vkref','low','stack0','stack']:
            d=lat/f'{case}-{n}'; plan=read(d/'plan.json')
            assert plan['anchor_sha256']==base['anchor_sha256'] and plan['jobs'][:3]==base['jobs'][:3],d
            diff=' '.join(str(k)+'='+v for k,(u,v) in enumerate(zip(base['args'],plan['args'])) if u!=v)
            for j in [1,2]:
                m,f,t,head,last=video(d/f'{j:02d}-change.mp4')
                perf=read(d/'rows.json')[j]
                rows.append(dict(case=case,steps=n,j=j,args_diff=diff,wall=perf['wall_s'],dit=perf['dit_ms'],decode=perf['decode_ms'],**m,tail_Y=f[-1]['Y'],tail_H=f[-1]['H'],tail_RG=f[-1]['RG'],tail_BG=f[-1]['BG']))
            write('bench.csv',rows)
            print(d.name,flush=True)
if __name__=='__main__':
    session(main)
    for name in ['41a897c89b8d','4fb59603d5b2','8c0ff4ea9233']:
        session(Path('runtime')/name)
    bench()
