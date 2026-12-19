from pathlib import Path
import json,hashlib,cv2 as cv,numpy as np,os
cv.setNumThreads(1);cv.ocl.setUseOpenCL(False)
R=Path('releases/director-20261213-live/runtime').resolve()
E,F='e08f561241bc','ffa73344a1c6'
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def key(p):return (p.name[:8] if p.parent.parent.name=='h3idle' else p.parent.name[:3]+'-'+p.name[:4])
def path(p,ext):return p.with_name(p.name[:-9]+ext)
def files(p):
    idle=p.parent.parent.name=='h3idle'
    return tuple(path(p,x) for x in (('.request.json','.raw.mp4','.mp4') if idle else ('.attempt0.h3.request.json','.attempt0.h3.mp4','.mp4')))
def parent(d):return Path(d['first_frame']) if d.get('first_frame') else Path(d['refs'][0]) if d.get('refs') else None
def chain(p):
    seen=[]
    while p and p.exists() and files(p)[0].exists() and p not in seen:
        seen.append(p)
        p=parent(read(files(p)[0]))
    return seen[::-1]
def target(s,j):return R/s/f'{j:04d}.tail.png'
def gray(im):return cv.cvtColor(im,cv.COLOR_BGR2GRAY)
def grad(y):return cv.magnitude(cv.Sobel(y,cv.CV_32F,1,0),cv.Sobel(y,cv.CV_32F,0,1))
def digest(s):return hashlib.sha256(s.encode()).hexdigest()[:8]
if __name__=='__main__':
    seen=set()
    for s,n in [(F,4),(E,6)]:
        for j in range(1,n+1):
            ch=chain(target(s,j))
            print(s[:3],j,len(ch),'src',key(parent(read(files(ch[0])[0]))) if parent(read(files(ch[0])[0])) else '-')
            for p in ch:
                if p in seen:continue
                seen.add(p)
                d=read(files(p)[0]);im=cv.imread(str(p));y=gray(im);g=grad(y)
                print(key(p),d.get('spark','-'),'RF' if 'first_frame' in d else 'R' if 'refs' in d else '0',d['steps'],digest(d['prompt']), ' '.join(f'{x:.1f}' for x in (y.mean(), y.std(),g.mean(),np.mean(g>80)*100,np.mean(g>100)*100,np.mean(g>120)*100,np.mean(y>=250)*100,np.mean(y<10)*100,np.mean(im[:,:,2]>=250)*100)))
