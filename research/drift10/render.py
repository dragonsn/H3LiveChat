from pathlib import Path
import sys, subprocess, shutil, time
W=Path(__file__).resolve().parent
D9=W.parent/'drift9'
sys.path.insert(0,str(D9))
import replay as b
r=b.r
b.setup(W)
src=b.OLD/'lab/input/I2.mp4'
dst=W/'still.mp4'
if not dst.exists():
 subprocess.run(['ffmpeg','-loglevel','error','-i',str(src),'-map','0:v','-map','0:a?','-vf','trim=start_frame=118,setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop=118','-c:v','libx264','-qp','0','-preset','veryfast','-c:a','copy',str(dst)],check=True)
import cv2 as cv
cap=cv.VideoCapture(str(src))
cap.set(1,118)
last=cap.read()[1]
cap.release()
cap=cv.VideoCapture(str(dst))
assert cap.get(7)==119 and cap.get(5)==24
for i in range(119):assert (cap.read()[1]==last).all()
cap.release()
print('verified identical',r.sha(dst))
build=r.graph
def graph(arm,n):
 g=b.locked(build(arm,n),b.PREFIX)
 assert g==r.read(D9/f'B/jobs/ref{n}.api.json')
 return g
r.graph=graph
with r.host():
 shutil.copyfile(dst,r.base/'input/I2.mp4')
 for n in range(1,7):
  if (W/'STOP').exists():break
  r.run('ref',n)

