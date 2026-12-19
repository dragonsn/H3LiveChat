"""Frame and segment statistics, CPU only. All coordinates follow the eyes."""
from source import *
import csv,sys,cv2 as cv,numpy as np,hashlib
cv.setNumThreads(1)
net=cv.FaceDetectorYN.create(str(ROOT/'tools/vision/face_detection_yunet_2026may.onnx'),'',(320,512),.65)
y,x=np.mgrid[:200,:200]
def oval(cx,cy,w,h):return ((x-cx)/w)**2+((y-cy)/h)**2<=1
fh=oval(100,51,34,19)
cheek=oval(58,134,18,14)|oval(142,134,18,14)
def write(name,rows):
 with (W/name).open('w',newline='') as fp:
  w=csv.DictWriter(fp,fieldnames=list(rows[0]));w.writeheader()
  for r in rows:w.writerow({k:round(float(v),6) if isinstance(v,(np.floating,float)) else v for k,v in r.items()})
def grad(a):return cv.magnitude(cv.Sobel(a,cv.CV_32F,1,0),cv.Sobel(a,cv.CV_32F,0,1))
def metrics(b):
 v=cv.cvtColor(b,cv.COLOR_BGR2GRAY)
 g=grad(v)
 m=dict(Y=v.mean(),sigma=v.std(),E100=100*(g>100).mean(),E100norm=100*(g*75/v.std()>100).mean())
 fs=net.detect(b)[1]
 if fs is None:return m
 f=max(fs,key=lambda k:k[2]*k[3])
 a,c,t=f[4:10].reshape(3,2)
 dx,dy=(c-a)/80
 if not 0.55<dx<1.65:return m
 mat=np.float32([[dx,-dy,a[0]-60*dx+100*dy],[dy,dx,a[1]-60*dy-100*dx]])
 tx,ty=cv.transform(t.reshape(1,1,2),cv.invertAffineTransform(mat)).ravel()
 nose=(y>=99)&(y<=ty+2)&(np.abs(x-100-(tx-100)*(y-100)/max(ty-100,1))<=9)
 mask=fh|nose|cheek
 r=cv.warpAffine(b,mat,(200,200),flags=cv.INTER_LINEAR|cv.WARP_INVERSE_MAP)
 u=cv.cvtColor(r,cv.COLOR_BGR2GRAY).astype('f')
 s=cv.cvtColor(r,cv.COLOR_BGR2HSV)[:,:,1].astype('f')
 def blur(z,k):return cv.GaussianBlur(z,(0,0),k)
 lo=blur(u,6); rel=100*(blur(u,.85)-lo)/(lo+1)
 spec=(rel>10)&((blur(s,6)-blur(s,.85))>6)
 B,G,R=r[mask].mean(0)
 m.update(conf=f[-1],eye_px=np.linalg.norm(c-a),skinY=u[mask].mean(),skinSD=u[mask].std(),skinS=s[mask].mean(),R_B=R-B,R_G=R-G,white240=100*(u[mask]>=240).mean(),hot225=100*(u[mask]>=225).mean(),spec=100*spec[mask].mean(),skinE100=100*(grad(u)[mask]>100).mean())
 for name,roi in [('fh',fh),('nose',nose),('cheek',cheek)]:
  m.update({name+'_p99':np.percentile(rel[roi],99),name+'_white':100*(u[roi]>=240).mean(),name+'_Y':u[roi].mean(),name+'_spec':100*spec[roi].mean()})
 return m
def score(arm,n,path,skip):
 cap=cv.VideoCapture(str(path));rows=[]
 i=-1
 while True:
  ok,b=cap.read()
  if not ok:break
  i+=1
  if i<skip:continue
  assert b.shape==(512,320,3)
  rows.append(dict(arm=arm,n=n,f=i-skip,**metrics(b)))
 cap.release()
 assert len(rows)==(124 if arm.startswith('off') else 119),(arm,n,len(rows))
 keys=max(rows,key=len).keys()
 for row in rows:
  for k in keys:row.setdefault(k,float('nan'))
 return rows
def avg(rows):
 return {k:np.nanmean([r[k] for r in rows]) for k in rows[0] if k not in ('arm','n','f')}
def summarize(allrows):
 out=[];jumps=[];bins=[]
 for arm,groups in allrows.items():
  prev=None
  for n,rows in groups.items():
   tag=dict(arm=arm,n=n)
   out.append(dict(**tag,frames=len(rows),faces=sum(np.isfinite(r['conf']) for r in rows),**avg(rows)))
   for j in range(0,len(rows),12):bins.append(dict(**tag,start=j,end=min(j+11,len(rows)-1),**avg(rows[j:j+12])))
   for window in (1,12):
    head=avg(rows[:window]);end=avg(rows[-window:])
    for kind,a,b in [('seam',avg(prev[-window:]) if prev else None,head),('inside',head,end)]:
     if a:jumps.append(dict(**tag,window=window,kind=kind,**{k:b[k]-a[k] for k in a}))
   prev=rows
 write('segments.csv',out);write('steps.csv',jumps);write('windows.csv',bins)
if __name__=='__main__':
 for arm in sys.argv[1:]:
  for n in (range(1,12) if arm.startswith('live') else range(3,10)):
   target=f'{arm}_{n}.csv'
   if (W/'frames'/target).exists():continue
   ext='.raw.mp4' if arm.endswith('raw') else '.mp4'
   path=live(n,ext) if arm.startswith('live') else W/arm.split('_')[0]/(str(n)+ext)
   if not arm.startswith('live') and not (path.parent/f'{n}.json').exists():continue
   rows=score(arm,n,path,22 if ext=='.raw.mp4' and not arm.startswith('off') else 0)
   (W/'frames').mkdir(exist_ok=True)
   write('frames/'+target,rows)
   print(arm,n,*[round(avg(rows)[k],2) for k in ['Y','sigma','E100','white240','R_B','fh_p99','nose_p99']],flush=True)
 groups={}
 for arm in ['live','live_raw','off','off_raw','latent','latent_raw','seedA','seedB']:
  g={}
  for n in range(1,12):
   path=W/'frames'/f'{arm}_{n}.csv'
   if path.exists():
    g[n]=[{k:float(v) if k!='arm' else v for k,v in r.items()} for r in csv.DictReader(path.open())]
  if g:groups[arm]=g
 summarize(groups)

