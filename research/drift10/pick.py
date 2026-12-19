import cv2 as cv,numpy as np,threading,csv,concurrent.futures as cf
from pathlib import Path
W=Path(__file__).resolve().parent
D=W.parents[1]/'releases/latent-20261214-live/runtime/h3idle/archived-cast'
cv.setNumThreads(1)
local=threading.local()
def test(p,step=12):
 if not hasattr(local,'net'): local.net=cv.FaceDetectorYN.create(str(W.parents[1]/'tools/vision/face_detection_yunet_2026may.onnx'),'',(320,512),.65)
 c=cv.VideoCapture(str(p),cv.CAP_FFMPEG,[cv.CAP_PROP_N_THREADS,1])
 try:
  if [round(c.get(i)) for i in (3,4,5,7)]!=[320,512,24,119]:return
  a=[]
  for i in range(119):
   if not c.grab():return
   if i%step and i!=118:continue
   f=local.net.detect(c.retrieve()[1])[1]
   if f is None:return
   l,r,n=max(f,key=lambda k:k[2]*k[3])[4:10].reshape(3,2)
   x,y=(l+r)/2
   if abs(x-160)>34 or not 64<r[0]-l[0]<106:return
   a.append([x,y,np.linalg.norm(r-l),n[0],n[1],np.degrees(np.arctan2(*(r-l)[::-1]))])
  a=np.array(a);m=a.mean(0);s=a.std(0)
  return dict(token=p.stem,rank=s[:5].sum()+.12*abs(m[0]-160)+.12*abs(m[3]-160)+.2*abs(m[5]),**{k+'_'+b:v for b,arr in zip(['mean','sd','range'],[m,s,np.ptp(a,axis=0)]) for k,v in zip(['x','y','dist','nx','ny','angle'],arr)})
 finally:c.release()
def write(name,rr):
 rr=sorted(filter(None,rr),key=lambda t:t['rank'])
 with (W/name).open('w',newline='') as f:
  w=csv.DictWriter(f,fieldnames=list(rr[0]));w.writeheader();w.writerows(rr)
 print(name,len(rr),rr[0],flush=True)
 return rr
with cf.ThreadPoolExecutor(10) as pool:
 paths=[p for p in D.glob('*.mp4') if len(p.stem)==24]
 print(len(paths),test(D/'3fdb708b778702e1600815cc.mp4',1))
 rr=write('screen.csv',pool.map(test,paths))
 write('shortlist.csv',pool.map(lambda t:test(D/(t['token']+'.mp4'),1),rr[:24]))
