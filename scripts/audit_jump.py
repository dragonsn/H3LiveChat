"""Measure both sole positions on a dark stage. Inspect annotated frames for occlusion."""
import csv,json,sys
from pathlib import Path
import cv2
import numpy as np
from app.media import frames_from

def measure(folder,source=None):
    frames=frames_from(source or folder/'video.mp4')
    ref=cv2.cvtColor(frames[0],cv2.COLOR_BGR2GRAY)
    mask=np.full_like(ref,255);mask[:,150:360]=0
    pts=cv2.goodFeaturesToTrack(ref,350,.01,6,mask=mask)
    rows=[];aligned=[]
    for i,f in enumerate(frames):
        gray=cv2.cvtColor(f,cv2.COLOR_BGR2GRAY)
        tracked,status,err=cv2.calcOpticalFlowPyrLK(ref,gray,pts,None)
        valid=(status.ravel()==1)&(err.ravel()<24)
        src=tracked[valid].reshape(-1,2);dst=pts[valid].reshape(-1,2)
        if len(src)<10:raise ValueError(f'no stable background: {i}')
        mat,inliers=cv2.estimateAffinePartial2D(src,dst,ransacReprojThreshold=1.5)
        good=inliers.ravel().astype(bool)
        residual=np.linalg.norm(src@mat[:,:2].T+mat[:,2]-dst,axis=1)
        aligned_frame=cv2.warpAffine(f,mat,(512,320));aligned.append(aligned_frame)
        luma=cv2.cvtColor(aligned_frame,cv2.COLOR_BGR2GRAY)
        # Bright shoes against a black stage. Require a span, not a lone pixel.
        def bottom(x1,x2):
            ys=np.where((luma[215:317,x1:x2]>95).sum(axis=1)>=3)[0]
            return 215+int(ys[-1]) if len(ys) else None
        rows.append(dict(frame=i,seconds=i/24,inliers=int(good.sum()),residual_px=float(np.median(residual[good])),
                         m00=mat[0,0],m01=mat[0,1],tx=mat[0,2],ty=mat[1,2],
                         left=bottom(195,250),right=bottom(250,305)))
    # The two holds must agree. Use the smaller y to avoid overstating height.
    summary={}
    for side in ['left','right']:
        start,end=[float(np.median([r[side] for r in sub])) for sub in [rows[:8],rows[-8:]]]
        summary[side]=dict(start=start,end=end,baseline=min(start,end))
        for r in rows:
            r[side+'_lift']=summary[side]['baseline']-r[side] if r[side] is not None else None
    for r in rows:
        r['both']=min(r['left_lift'],r['right_lift']) if None not in (r['left_lift'],r['right_lift']) else -1
    best=max(range(2,len(rows)-2),key=lambda i:min(r['both'] for r in rows[i-2:i+3]))
    summary.update(peak_frame=best,peak=rows[best],five_frame_min=min(r['both'] for r in rows[best-2:best+3]),
                   min_inliers=min(r['inliers'] for r in rows),max_residual=max(r['residual_px'] for r in rows))
    with (folder/'feet.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    (folder/'feet.json').write_text(json.dumps(summary,indent=2),'utf8')
    samples=[]
    for n in [3,best-2,best,best+2,len(rows)-4]:
        frame=aligned[n].copy()
        for side,x in [('left',195),('right',250)]:
            floor=int(summary[side]['baseline'])
            cv2.line(frame,(x,floor),(x+54,floor),(0,170,255))
            y=rows[n][side]
            if y:cv2.line(frame,(x,y),(x+54,y),(255,255,0))
        crop=cv2.resize(frame[190:,160:340],(360,260))
        tile=cv2.resize(frames[n],(360,225))
        cv2.putText(tile,f'frame {n}',(5,18),cv2.FONT_HERSHEY_SIMPLEX,.48,(255,255,255))
        samples.append(cv2.vconcat([tile,crop]))
    cv2.imwrite(str(folder/'feet.png'),cv2.hconcat(samples))
    print(folder.name,summary)

if __name__=='__main__':
    for path in sys.argv[1:]:measure(Path(path))
