"""Measure vertical body motion after removing background camera translation/scale."""
import json,sys,cv2,numpy as np
from pathlib import Path
cv2.setNumThreads(2)
root=Path(sys.argv[1]);orb=cv2.ORB_create(nfeatures=2200);matcher=cv2.BFMatcher(cv2.NORM_HAMMING)
results=[]
for name in ['04-jump','10-spoken-jump']:
 case=root/name;metadata=json.loads((case/'measurements.json').read_text('utf-8'))['frames'];cap=cv2.VideoCapture(str(case/'video.mp4'));frames=[]
 while True:
  ok,f=cap.read()
  if not ok:break
  frames.append(f)
 cap.release();h,w=frames[0].shape[:2];mask=np.ones((h,w),np.uint8)*255;mask[:,int(.28*w):int(.72*w)]=0
 ref=frames[-1];kr,dr=orb.detectAndCompute(cv2.cvtColor(ref,cv2.COLOR_BGR2GRAY),mask);records=[]
 for i in range(48,len(frames)):
  box=metadata[i]['face_box']
  if not box:continue
  k,d=orb.detectAndCompute(cv2.cvtColor(frames[i],cv2.COLOR_BGR2GRAY),mask)
  if d is None or dr is None:continue
  pairs=matcher.knnMatch(d,dr,k=2);good=[a for a,b in pairs if a.distance<.72*b.distance]
  if len(good)<8:continue
  src=np.float32([k[a.queryIdx].pt for a in good]);dst=np.float32([kr[a.trainIdx].pt for a in good]);M,inliers=cv2.estimateAffinePartial2D(src,dst,method=cv2.RANSAC,ransacReprojThreshold=2.5)
  if M is None:continue
  valid=inliers.ravel().astype(bool);errors=np.linalg.norm(src@M[:,:2].T+M[:,2]-dst,axis=1);err=float(np.median(errors[valid]));n=int(valid.sum())
  x,y,fw,fh=box;center=np.array([x+fw/2,y+fh/2]);aligned=M[:,:2]@center+M[:,2]
  records.append(dict(frame=i,time_s=i/24,aligned_face_center_y=float(aligned[1]),background_inliers=n,background_residual_px=err,transform=M.tolist()))
 stable=[r for r in records if r['background_inliers']>=8 and r['background_residual_px']<=1.5]
 floor=float(np.median([r['aligned_face_center_y'] for r in stable if r['frame']>=114]));peak=min(stable,key=lambda r:r['aligned_face_center_y'])
 result=dict(case=name,method='YuNet face center mapped into final-frame coordinates using ORB background-only RANSAC similarity transform; range frames 48-123',grounded_baseline_y=floor,peak=peak,upward_displacement_px=floor-peak['aligned_face_center_y'],upward_fraction_of_height=(floor-peak['aligned_face_center_y'])/h,records=records)
 (case/'vertical-motion.json').write_text(json.dumps(result,indent=2),'utf-8');results.append({k:v for k,v in result.items() if k!='records'})
 images=[]
 for idx in [max(48,peak['frame']-8),peak['frame'],123]:
  f=frames[idx].copy();b=metadata[idx]['face_box']
  if b:x,y,fw,fh=b;cv2.rectangle(f,(x,y),(x+fw,y+fh),(0,0,255),1)
  cv2.putText(f,f'frame {idx}, {idx/24:.2f}s',(5,20),cv2.FONT_HERSHEY_SIMPLEX,.5,(0,0,255),1);images.append(f)
 cv2.imwrite(str(case/'jump-measure.jpg'),cv2.hconcat(images))
(root/'vertical-motion.json').write_text(json.dumps(results,indent=2),'utf-8');print(json.dumps(results,indent=2))
