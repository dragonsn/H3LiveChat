"""Independent frame measurements. Preserve all detections and explicit failures."""
import json,sys,cv2,numpy as np
from pathlib import Path

root=Path(sys.argv[1]);detector=cv2.FaceDetectorYN.create('tools/vision/face_detection_yunet_2026may.onnx','',(512,320),.7,.3,5000)
cv2.setNumThreads(2)
def face(frame):
 detector.setInputSize((frame.shape[1],frame.shape[0]));_,found=detector.detect(frame)
 boxes=[b[:4] for b in found] if found is not None else []
 boxes=[tuple(map(int,b)) for b in boxes if b[1]<frame.shape[0]*.8]
 return max(boxes,key=lambda b:b[2]*b[3]) if boxes else None
def red(frame,box):
 h,w=frame.shape[:2]
 if box:
  x,y,fw,fh=box;cx=x+fw/2;x0=max(0,int(cx-fw));x1=min(w,int(cx+fw));y0=min(h,int(y+fh*1.25));y1=min(h,int(y+fh*3.0))
 else:x0,x1,y0,y1=int(w*.3),int(w*.7),int(h*.58),h
 roi=frame[y0:y1,x0:x1];hsv=cv2.cvtColor(roi,cv2.COLOR_BGR2HSV)
 mask=((hsv[:,:,0]<=10)|(hsv[:,:,0]>=170))&(hsv[:,:,1]>=100)&(hsv[:,:,2]>=60)
 return {'ratio':float(mask.mean()),'roi':[x0,y0,x1,y1]}
allrows=[]
for case in sorted(root.glob('*/case.json')):
 d=json.loads(case.read_text('utf-8'));video=case.parent/'video.mp4'
 if not video.exists():continue
 cap=cv2.VideoCapture(str(video));rows=[];i=0
 while True:
  ok,f=cap.read()
  if not ok:break
  b=face(f);row={'frame':i,'time':i/24,'face_box':b,'face_area_ratio':b[2]*b[3]/(f.shape[0]*f.shape[1]) if b else None}
  if case.parent.name.startswith('01-red'):row['red']=red(f,b)
  rows.append(row);i+=1
 cap.release();summary={'case':d['case'],'frame_count':len(rows),'frames':rows}
 areas=[r['face_area_ratio'] for r in rows[-12:] if r['face_area_ratio'] is not None]
 start=[r['face_area_ratio'] for r in rows[:8] if r['face_area_ratio'] is not None]
 if start and areas:summary.update(face_first_median=float(np.median(start)),face_last_median=float(np.median(areas)),face_change=float(np.median(areas)/np.median(start)-1))
 if case.parent.name.startswith('01-red'):
  baseline=cv2.imread(str(case.parent/'first-frame.png'));summary['red_input']=red(baseline,face(baseline));summary['red_output_median']=float(np.median([r['red']['ratio'] for r in rows]));summary['red_output_last']=rows[-1]['red']
 if case.parent.name in ('07-close','08-wide','09-face'):
  cap=cv2.VideoCapture(str(video));samples=[]
  for idx in [0,len(rows)-1]:
   cap.set(cv2.CAP_PROP_POS_FRAMES,idx);ok,f=cap.read();b=rows[idx]['face_box']
   if b:
    x,y,w,h=b;cv2.rectangle(f,(x,y),(x+w,y+h),(0,0,255),2);cv2.putText(f,f'face {w*h/(f.shape[0]*f.shape[1]):.4f}',(5,22),cv2.FONT_HERSHEY_SIMPLEX,.6,(0,0,255),2)
   samples.append(f)
  cap.release();cv2.imwrite(str(case.parent/'face-area.jpg'),cv2.hconcat(samples))
 (case.parent/'measurements.json').write_text(json.dumps(summary,indent=2),'utf-8');allrows.append({k:v for k,v in summary.items() if k!='frames'})
(root/'measurements.json').write_text(json.dumps(allrows,indent=2),'utf-8');print(json.dumps(allrows,indent=2))
