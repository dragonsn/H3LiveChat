from bench import *
import measure as m
import cv2 as cv,csv
cv.setNumThreads(3)
face=cv.FaceRecognizerSF.create(str(ROOT/'releases/latent-handoff/sface-int8.onnx'),'')
def desc(b):
    fs=m.net.detect(b)[1]
    if fs is None:return None
    f=max(fs,key=lambda v:v[2]*v[3])
    v=face.feature(face.alignCrop(b,f)).copy().ravel()
    return v/np.linalg.norm(v)
def ref(n):return desc(m.frame(live(n,'.raw.mp4'),123))
r1=ref(1)
r6=ref(6)
def readframes(p):
    cap=cv.VideoCapture(str(p));v=[]
    while True:
        ok,b=cap.read()
        if not ok:break
        v.append(b)
    cap.release()
    assert len(v)
    return v
def mae(a,b):return cv.absdiff(a,b).mean()
def analyze(group,n,v,prior,skip=0,sec=0):
    rows=[]
    for j,b in enumerate(v):
        try:z=m.features(b)[0]
        except ValueError:continue
        d=desc(b) if j%8==0 or j==len(v)-1 else None
        fields={k:z[k] for k in ['skin_y','white','nose_p99','nose_abs99','fh_p99','spec','bg','conf','rmse','face_y','skin_s']}
        rows.append(dict(group=group,n=n,f=j,**fields,cos1=r1@d if d is not None else '',cos6=r6@d if d is not None else ''))
    def avg(key,part):
        seq=[r[key] for r in part if r[key]!='']
        return np.mean(seq) if seq else float('nan')
    summary=[]
    for name,start,end in [('all',0,len(v)),('last24',len(v)-24,len(v)),('first12',0,12),('new',skip,len(v))]:
        part=[r for r in rows if start<=r['f']<end]
        tmp=[False]*(end-start)
        for r in part:tmp[r['f']-start]=r['skin_y']<160
        import itertools
        summary.append(dict(group=group,n=n,window=name,frames=len(v),detected=len(part),skip=skip,
            dark=sum(tmp),joint=sum(r['skin_y']<160 and r['nose_p99']>30 for r in part),
            consecutive=max([len(list(g)) for t,g in itertools.groupby(tmp) if t]+[0]),minY=min((r['skin_y'] for r in part),default=float('nan')),
            **{k:avg(k,part) for k in ['skin_y','white','nose_p99','nose_abs99','fh_p99','spec','bg','conf','rmse','face_y','skin_s','cos1','cos6']},seam=mae(prior,v[0]),after=mae(prior,v[skip]),seconds=sec))
    a,b=summary[:2]
    print(group,n,'avg/end/nose/white/dark/cos6/seam/skip',*[round(float(k),2) for k in [a['skin_y'],b['skin_y'],b['nose_p99'],b['white'],a['dark'],a['cos6'],a['seam'],a['after']]],flush=True)
    return rows,summary
def run(group):
    rows=[];summary=[]
    if group=='archive':files=[live(n,'.raw.mp4') for n in range(1,12)]
    else:files=sorted((HERE/group).glob('*.raw.mp4'),key=lambda x:int(x.name.split('.')[0]))
    prev=None
    for i,p in enumerate(files):
        if group=='archive':
            n=i+1;sec=0;k=2
        else:
            n=int(p.name.split('.')[0])
            if not (p.parent/f'{n}.json').exists():continue
            info=read(p.parent/f'{n}.json')
            sec=info['seconds'];k=info['k']
        if prev is None:prev=m.frame(live(n-1,'.raw.mp4'),123) if n>1 else m.frame(D/'0003.attempt0.h3.mp4',106)
        v=readframes(p)
        rr,ss=analyze(group,n,v,prev,sum([1,4,4,4,4][j%5] for j in range(k)),sec)
        rows+=rr;summary+=ss
        prev=v[-1]
    if summary:
        d=HERE/group;d.mkdir(exist_ok=True)
        m.write(d/'frames.csv',rows);m.write(d/'summary.csv',summary)
if __name__=='__main__':
    for group in sys.argv[1:]:run(group)

