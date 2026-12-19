from score import *
def edgezones(b):
 v=cv.cvtColor(b,cv.COLOR_BGR2GRAY)
 g=grad(v)
 f=max(net.detect(b)[1],key=lambda q:q[2]*q[3])
 # use the complete detected box, in native pixels
 a,c,w,h=np.rint(f[:4]).astype(int)
 mask=np.zeros_like(v,bool);mask[c:c+h,a:a+w]=1
 m=dict(box=100*mask.mean(),E_in=100*((g>100)&mask).mean(),E_out=100*((g>100)&~mask).mean(),in_rate=100*(g[mask]>100).mean(),out_rate=100*(g[~mask]>100).mean())
 a,c,t=f[4:10].reshape(3,2)
 dx,dy=(c-a)/80
 mat=np.float32([[dx,-dy,a[0]-60*dx+100*dy],[dy,dx,a[1]-60*dy-100*dx]])
 tx,ty=cv.transform(t.reshape(1,1,2),cv.invertAffineTransform(mat)).ravel()
 nose=(y>=99)&(y<=ty+2)&(np.abs(x-100-(tx-100)*(y-100)/max(ty-100,1))<=9)
 u=cv.warpAffine(v,mat,(200,200),flags=cv.INTER_LINEAR|cv.WARP_INVERSE_MAP)
 gg=grad(u)
 for name,roi in [('fh',fh),('nose',nose),('cheek',cheek)]:
  hot=roi&(u>=240)
  count,_,stats,_=cv.connectedComponentsWithStats(hot.astype('uint8'))
  biggest=stats[1:,cv.CC_STAT_AREA].max() if count>1 else 0
  m[name+'_largest']=100*biggest/roi.sum()
  m[name+'_grad95']=np.percentile(gg[roi],95)
  m[name+'_Y95']=np.percentile(u[roi],95)
 return m
rows=[]
for arm in ['live','off','latent']:
 for n in range(2 if arm=='live' else 3,10):
  p=live(n) if arm=='live' else W/arm/f'{n}.mp4'
  cap=cv.VideoCapture(str(p));r=[]
  while True:
   ok,b=cap.read()
   if not ok:break
   r.append(edgezones(b))
  cap.release()
  assert len(r) in (119,124)
  rows.append(dict(arm=arm,n=n,**avg(r)))
  write('spatial.csv',rows)
  print(arm,n,round(rows[-1]['E_out'],2),flush=True)
