"""CPU-only audit of existing MP4 files. Run from repo root with .venv/Scripts/python.exe -B.
Does not import app, call services, generate video, save frames or access h3idle.
"""
import os
os.environ.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", OPENCV_OPENCL_RUNTIME="disabled")
from pathlib import Path
import json, csv, hashlib, itertools
import av
import cv2 as cv
import numpy as np

cv.setNumThreads(1)
cv.ocl.setUseOpenCL(False)
DEST = Path(__file__).resolve().parent
ROOT = Path("releases/director-20261213-live/runtime").resolve()
MAIN = ROOT / "4f6711f07cdb"
# Freeze inputs at the audit snapshot. Same-size 3-step RF with both endpoints
# available, excluding 4108efb59d02/1 (parent size) and 4d4d8d879806/1 (incomplete).
SAMPLE = {
    MAIN.name: range(1,75), "0966e8547a5f": [5,7,9,12], "100381a8656f": [1,3],
    "4ffb58963c70": [3,8,9,10,14,15], "5aa3fa928a18": [1,5,7],
    "9b69f3001593": [3], "ba6439c993cf": [1], "e3d736065733": [17],
}
det = cv.FaceDetectorYN.create("tools/vision/face_detection_yunet_2026may.onnx", "", (320,512), .75,
                               .3, 5000, cv.dnn.DNN_BACKEND_OPENCV, cv.dnn.DNN_TARGET_CPU)

def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))

def save(name, rows):
    with (DEST/name).open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, list(dict.fromkeys(k for x in rows for k in x)))
        w.writeheader()
        w.writerows(rows)

def base(a):
    b,g,r = cv.mean(a)[:3]
    return dict(Y=.299*r+.587*g+.114*b, RG=r/g, BG=b/g, R_G=r-g, B_G=b-g)

def endpoint(f):
    assert f.format.name == 'yuv420p'
    bgr = f.to_ndarray(format='bgr24')
    yuv = f.to_ndarray(format='yuv420p')
    y,u,v = [np.frombuffer(p,np.uint8).reshape(p.height,p.line_size)[:,:p.width].mean() for p in f.planes]
    alt = base(cv.cvtColor(yuv,cv.COLOR_YUV2BGR_I420))
    return bgr,dict(**base(bgr), yplane=y, cb=u, cr=v, altY=alt['Y'], altRG=alt['RG'])

def crop(a):
    face=det.detect(a)[1]
    if face is None or len(face)!=1: return {}
    left,right,nose=face[0,4:10].reshape(3,2)
    u=right-left
    d=np.linalg.norm(u)
    mid=(left+right)/2
    yaw=np.dot(nose-mid,u)/d**2
    if abs(yaw)>.30 or d<32: return {}
    A=np.array([[u[0],u[1]],[-u[1],u[0]]])*32/d**2
    M=np.column_stack([A,[40,32]-A@mid])
    # Aligned forehead, cheeks and nose. Exclude lips, silhouette, eyes and most hair.
    y,x=np.ogrid[:80,:80]
    mask=(((x-40)/16)**2+((y-14)/6)**2<1) | (((x-40)/23)**2+((y-46)/8)**2<1)
    if cv.warpAffine(np.full(a.shape[:2],255,np.uint8),M,(80,80))[mask].min()!=255: return {}
    big=M*4
    big[:,2]+=1.5
    im=cv.resize(cv.warpAffine(a,big,(320,320)),(80,80),interpolation=cv.INTER_AREA)
    l=cv.cvtColor(im,cv.COLOR_BGR2GRAY).astype(np.float32)
    smooth=cv.GaussianBlur(l,(0,0),2)
    grad=cv.magnitude(cv.Sobel(l,cv.CV_32F,1,0),cv.Sobel(l,cv.CV_32F,0,1))
    p50,p95=np.percentile(l[mask],[50,95])
    b,g,r=im[mask].mean(axis=0)
    return dict(d=d,yaw=yaw,skin_y=l[mask].mean(),skin_RG=r/g,skin_BG=b/g,
                shade=smooth[mask].std(),shine=p95-p50,bright_grad=grad[mask & (l>=p95)].mean(),
                texture=(l-smooth)[mask].std())

def movie(p,full=False):
    vals=[]
    faces=[]
    with av.open(str(p)) as c:
        stream=c.streams.video[0]
        stream.thread_count=1
        n=stream.frames
        assert stream.width==320 and stream.height==512
        idx=set(np.rint(np.linspace(0,n-1,11)).astype(int))
        for i,f in enumerate(c.decode(video=0)):
            if i in (0,n-1):
                a,m=endpoint(f)
                if i==0: head=m
                else: tail=m
            if full:
                img=f.to_ndarray(format='bgr24')
                vals.append(cv.mean(cv.cvtColor(img,cv.COLOR_BGR2GRAY))[0])
                if i in idx:
                    face=crop(img)
                    if face: faces.append(face)
        assert i+1==n
    result=dict(frames=n,codec=stream.codec_context.name,valid=len(faces))
    if vals: result['Yall']=np.mean(vals)
    if len(faces)>=6:
        result.update({k:np.median([x[k] for x in faces]) for k in faces[0]})
    return result,head,tail,a

def delta(u,v,label):
    return {label+k:v[k]-u[k] for k in u}

def med(x,keys):
    return {k:round(float(np.median([r[k] for r in x if k in r])),6) for k in keys.split()}

def collect():
    seg=[]; edges=[]; seen={}; excluded=[]
    hist={int(r["i"]):r for r in csv.DictReader((DEST/"4f6711f07cdb.csv").open())}
    for p in sorted(ROOT/name/f"{i:04d}.attempt0.h3.request.json" for name,ids in SAMPLE.items() for i in ids):
        q=read(p)
        i=int(p.name[:4])
        main=p.parent==MAIN
        if main: assert i<=74
        if q['size']!='320x512': continue
        rf=q.get('first_frame') and q.get('refs')==[q['first_frame']]
        if not main and not (rf and q['steps']==3 and q['frames']==100): continue
        src=p.with_name(p.name.replace('.request.json','.mp4'))
        png=p.with_name(f'{i:04d}.tail.png')
        if not src.exists() or not png.exists():
            excluded.append([p.parent.name,i,'incomplete']);continue
        prev=Path(q['first_frame']) if rf else None
        if prev and (prev.parent.parent!=ROOT or not prev.name[:4].isdigit() or not prev.name.endswith('.tail.png')):
            excluded.append([p.parent.name,i,'non-dialogue']);continue
        raw,head,tail,a=movie(src,main)
        assert np.array_equal(cv.imread(str(png)),a)
        seen[png]=tail
        if main:
            pub=movie(p.parent/f"{i:04d}.mp4",True)[0]
            assert abs(pub['Yall']-float(hist[i]['Yall']))<.001
            assert abs(raw['Yall']-float(hist[i]['raw_Yall']))<.001
            mode=('R' if q.get('refs') else '')+('F' if q.get('first_frame') else '') or 'none'
            assert mode==hist[i]['mode']
            job=read(p.parent/f"{i:04d}.quality.json")[0]["render"]
            assert job['job']['id']==read(p.with_name(p.name.replace('.request.json','.submitted.json')))['job_id']
            stages=read(p.parent/f"{i:04d}.profile.json")['spans']
            anchor=[s['duration_s'] for s in stages if s['stage']=='anchor_decode']
            seg.append(dict(i=i,mode=mode,**pub,**{'raw_'+k:v for k,v in raw.items()},
                            version=job['health_before']['version'],**job['job']['tela'],http_s=job['http_wall_s'],
                            anchor_ms=1000*anchor[-1] if anchor else None,
                            sha256=hashlib.sha256(src.read_bytes()).hexdigest()))
        if not rf: continue
        if prev not in seen:
            old=prev.with_name(prev.name.replace('.tail.png','.attempt0.h3.mp4'))
            if not old.exists() or not prev.exists():
                excluded.append([p.parent.name,i,'missing parent']);continue
            with av.open(str(old)) as c:
                video=c.streams.video[0]
                if (video.width,video.height)!=(320,512):
                    excluded.append([p.parent.name,i,'parent geometry']);continue
            _,_,before,last=movie(old)
            assert np.array_equal(cv.imread(str(prev)),last)
            seen[prev]=before
        before=seen[prev]
        edges.append(dict(session=p.parent.name,i=i,parent=prev.parent.name,prior=int(prev.name[:4]),
                          **delta(before,head,'cut_'),**delta(head,tail,'inside_'),**delta(before,tail,'total_')))
    assert len(seg)==74 and len(edges)==31 and not excluded,excluded
    save('verified_segments.csv',seg)
    save('verified_links.csv',edges)
    print('Skipped',excluded)
    return seg, edges

if __name__=='__main__':
    seg,edges=collect()
    strict=[int(x['i']) for x in csv.DictReader((DEST/'edges.csv').open()) if int(x['strict'])]
    for label,v in [('main',[e for e in edges if e['session']==MAIN.name]),
                    ('strict',[e for e in edges if e['session']==MAIN.name and e['i'] in strict]),
                    ('other',[e for e in edges if e['session']!=MAIN.name])]:
        print(label,len(v),len({x['session'] for x in v}))
        for k in ['Y','RG','BG','R_G','B_G','yplane','cb','cr','altY','altRG']:
            print(k,[(round(np.median([r[t+k] for r in v]),5),sum(r[t+k]>0 for r in v)) for t in ['cut_','inside_','total_']])
    for prefix in ['', 'raw_']:
        print(prefix, 'n',sum(prefix+'shade'in x for x in seg))
        for i in strict:
            a,b=seg[i-2:i]
            print(i,{k:round(b[prefix+k]-a[prefix+k],5) for k in 'd yaw skin_y skin_RG shade shine bright_grad texture'.split() if prefix+k in b and prefix+k in a})
    print(med([x for x in seg if x['mode']=='RF'],'anchor_ms encode_ms decode_ms dit_ms wall_ms http_s'))
