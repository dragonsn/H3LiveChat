import os
os.environ.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", OPENCV_OPENCL_RUNTIME="disabled")
from lineage import *
import av,csv,re
D=Path(__file__).resolve().parent
det=cv.FaceDetectorYN.create("tools/vision/face_detection_yunet_2026may.onnx","",(320,512),.65,.3,5000,cv.dnn.DNN_BACKEND_OPENCV,cv.dnn.DNN_TARGET_CPU)
def save(name,rows):
    with (D/name).open('w',encoding='utf8',newline='') as out:
        w=csv.DictWriter(out,fieldnames=list(dict.fromkeys(k for a in rows for k in a)))
        w.writeheader()
        for a in rows:w.writerow({k:round(float(v),6) if isinstance(v,(float,np.floating)) else v for k,v in a.items()})
def mean(rows):return {k:np.mean([r[k] for r in rows]) for k in rows[0]}
def snapshots(p):
    with av.open(str(p)) as a:
        s=a.streams.video[0];s.thread_count=1
        assert s.width==320 and s.height==512
        sel=set(np.rint(np.linspace(0,s.frames-1,11)).astype(int))
        for i,u in enumerate(a.decode(s)):
            if i in sel:yield i,u
        assert i+1==s.frames
def face(b):
    fs=det.detect(b)[1]
    if fs is None:return {}
    f=max(fs,key=lambda x:x[2]*x[3])
    eye=np.linalg.norm(f[4:6]-f[6:8]);mx,my=(f[4:6]+f[6:8])/2
    y=gray(b);yy,xx=np.ogrid[:512,:320]
    roi=((xx-mx)/(.98*eye))**2+((yy-my-.25*eye)/(1.23*eye))**2<1
    return dict(x=f[0],y=f[1],w=f[2],h=f[3],eye=eye,mx=mx,my=my,conf=f[-1],fc=y[roi].std(),fg=grad(y)[roi].mean(),fr250=(b[:,:,2][roi]>=250).mean()*100,fy250=(y[roi]>=250).mean()*100)
def features(b):
    y=gray(b);g=grad(y);l=np.abs(cv.Sobel(y,cv.CV_32F,1,0))+np.abs(cv.Sobel(y,cv.CV_32F,0,1))
    r=b[:,:,2];yf=y.astype('f');hi=yf-cv.GaussianBlur(yf,(7,7),1)
    g2=grad(cv.GaussianBlur(yf,(13,13),2))
    mask=g>100
    def near(m):return cv.dilate(m.astype('uint8'),np.ones((5,5),np.uint8))[mask].mean()*100
    return dict(Y=y.mean(),C=y.std(),S=g.mean(),L1=l.mean(),L60=100*(l>60).mean(),L80=100*(l>80).mean(),E60=100*(g>60).mean(),E80=100*(g>80).mean(),E100=100*mask.mean(),H=(hi**2).mean(),S2=g2.mean(),S_C=g.mean()/y.std(),D10=100*(y<=10).mean(),Y235=100*(y>=235).mean(),Y250=100*(y>=250).mean(),Y255=100*(y==255).mean(),R250=100*(r>=250).mean(),R255=100*(r==255).mean(),RG=r.mean()/b[:,:,1].mean(),nearY=near(y>=250),nearR=near(r>=250),nearD=near(y<=10),nearAny=near((y>=250)|(y<=10)),nearAnyChannel=near((b.max(axis=2)>=250)|(b.min(axis=2)<=5)))
def cohort():
    allp=chain(target(E,7));pp=allp[allp.index(target(F,1)):-1]
    assert len(pp)==76 and pp[57]==target(E,6)
    return pp
def run():
    pp=cohort()
    logs=(R/'tela-current.log').read_text(encoding='utf8',errors='replace').splitlines()
    renders=[i for i,t in enumerate(logs,1) if t.startswith('render · render')]
    health={}
    for n,t in enumerate((R/'h3idle/events.jsonl').read_text(encoding='utf8').splitlines(),1):
        if 'idle_render_done' in t:
            a=json.loads(t);health[a['id']]=(n,a)
    data=[];rows=[];m=[];frames=[];block='';index=0
    for p in pp:
        req,raw,pub=files(p);d=read(req);src=parent(d);inp=cv.imread(str(src));tail=cv.imread(str(p))
        idle='h3idle' in p.parts
        if not idle:block=key(p);index=0
        else:index+=1
        assert d.get('refs')==[str(src)] and bool(d.get('first_frame'))==idle
        code=dict(id=key(p),block=block,n=index)
        if idle:ev,h=health[p.name[:-9]]
        else:
            ev='';h=read(path(p,'.quality.json'))[0]['render']
            assert h['job']['id']==read(path(p,'.attempt0.h3.submitted.json'))['job_id']
        before=h['health_before']['renders'];after=h['health_after']['renders']
        line=renders[after-1];log=logs[line-1]
        assert 'ViT3DDecoder int8' in log
        meta=dict(**code,src=key(src),request=req.relative_to(R).as_posix(),anchorSHA=hashlib.sha256(src.read_bytes()).hexdigest(),mode='RF' if idle else 'R',spark=d.get('spark','inherit'),steps=d['steps'],seed=d['seed'],audio=d['audio'],size=d['size'],frames=d['frames'],sampler=d['sampler'],prompt=digest(d['prompt']),utf8=len(d['prompt'].encode()),hdr=d['prompt'].lower().count('high dynamic range'),cin=d['prompt'].lower().count('cinematic lighting'),macro=d['prompt'].lower().count('macro detail'),white=d['prompt'].lower().count('pure white'),event=ev,before=before,after=after,log=line)
        if not idle:meta.update(dit_ms=h['job']['tela']['dit_ms'],decode_ms=h['job']['tela']['decode_ms'])
        for kind,q in [('raw',raw),('pub',pub)]:
            feats=[]
            with av.open(str(q)) as a:
                st=a.streams.video[0];cc=st.codec_context
                meta[kind+'_fmt']=f'{cc.name}/{cc.pix_fmt}/{cc.color_range}/{cc.colorspace}/{cc.color_trc}/{cc.color_primaries}'
                meta[kind+'_bytes']=q.stat().st_size
                sei=re.search(rb'crf=([0-9.]+)',q.read_bytes())
                meta[kind+'_crf']=sei.group(1).decode() if sei else ''
            for i,u in snapshots(q):
                b=u.to_ndarray(format='bgr24');a=features(b);feats.append(a)
                frames.append(dict(**code,kind=kind,i=i,**a))
                if i in (0,123):
                    rows.append(dict(**code,pos=kind+str(i),**a,**face(b),mae=cv.absdiff(b,inp).mean(),nearTail=cv.absdiff(b,tail).mean()))
                if i==123:
                    meta[kind+'_max']=cv.absdiff(tail,b).max()
                    meta[kind+'_mae']=cv.absdiff(tail,b).mean()
            m.append(dict(**code,kind=kind,**mean(feats),Cmin=min(r['C'] for r in feats),Cmax=max(r['C'] for r in feats)))
        assert meta['pub_max' if idle else 'raw_max']==0
        rows.append(dict(**code,pos='input',**features(inp),**face(inp)))
        data.append(meta)
    save('chain.csv',data);save('ends.csv',rows);save('segments.csv',m);save('frames.csv',frames)
    print(len(pp),len(frames),len(renders))
def bench():
    lat=Path('research/res-20261213/latency');rows=[]
    for n in [3,4]:
        base=read(lat/f'base-{n}/plan.json')
        for case in ['base','spark','end','low','k10','dec4']:
            dr=lat/f'{case}-{n}';plan=read(dr/'plan.json')
            assert base['jobs'][:3]==plan['jobs'][:3] and base['anchor_sha256']==plan['anchor_sha256']
            for j in [1,2]:
                vals=[features(u.to_ndarray(format='bgr24')) for i,u in snapshots(dr/f'{j:02d}-change.mp4')]
                rows.append(dict(arm=case,n=n,j=j,**mean(vals)))
    save('matched.csv',rows)
if __name__=='__main__':run();bench()
