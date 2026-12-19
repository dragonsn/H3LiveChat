"""Native-size synchronized playback. All labels are computed from the displayed source frames."""
from analyze import *
from compare import put,Image,ImageDraw
import subprocess,bisect
from itertools import chain
BG='#0D1520'; muted='#A7BACE'; white='#F0F5FA'; red='#FF9477'
labels={'I2':('原 I2 起步','#FFC082'),'still':('末帧定格起步','#60E3CD')}
width,height,top=688,784,100
def build(N,data,traces,view='final'):
 paths={k:clip(k,N) for k in arms}
 n=min(len(data[view,k]) for k in arms)
 def stream(k):
  if view=='final':return t.frames(paths[k],119,119+n)
  return chain.from_iterable(t.frames(clip(k,q['step']),q['source_frames']) for q in traces if q['arm']==k)
 def xy(i,x,u):
  return x+10+round(299*i/(n-1)),round(736-(u-0)*.28)
 p=Image.new('RGB',(width,height),BG)
 d=ImageDraw.Draw(p)
 put(d,16,26,'SatoDive   /   同一条 B 提示，换父片',20,white,True)
 d.line((16,49,671,49),'#334659',2)
 cuts={};counts={}
 for j,k in enumerate(arms):
  x=16+j*336
  msg,c=labels[k]
  cuts[k]=[r['total']-124-119 if view=='final' else r['source_frames']-119 for r in traces if r['arm']==k]
  d.rectangle((x,60,x+319,748),'#182636')
  d.rectangle((x,60,x+3,98),c)
  put(d,x+14,79,msg,19,c,True)
  put(d,x+12,634,'眼中点 x',15,muted)
  put(d,x+165,634,'眼距',15,muted)
  d.line((x+159,612,x+159,620),white,2)
  a=data[view,k][:n]
  counts[k]=np.cumsum([r['ok'] for r in a])
  for val in [80,160,240]:
   d.line((*xy(0,x,val),*xy(n-1,x,val)),'#8293A6' if val==160 else '#34495C')
  last=None
  for i,r in enumerate(a):
   pt=xy(i,x,r['eye_x']) if r['ok'] else None
   if last and pt:d.line((*last,*pt),c,2)
   if not pt:d.point((xy(i,x,0)[0],741),red)
   last=pt
 put(d,16,766,'眼中点轨迹   /   横线为画面中线 x = 160，橙红色标记测区失效',14,muted)
 put(d,672,766,'累计片' if view=='final' else '净新增',14,white,True,'rm')
 name='compare' if view=='final' else 'compare_net'
 path=W/(name+'.mp4')
 enc=subprocess.Popen(['ffmpeg','-loglevel','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s',f'{width}x{height}','-r','24','-i','-','-an','-c:v','libx264','-preset','veryfast','-threads','6','-crf','13','-pix_fmt','yuv420p','-movflags','+faststart',str(path)],stdin=subprocess.PIPE)
 streams={k:stream(k) for k in arms}
 for i in range(n):
  frame=p.copy();d=ImageDraw.Draw(frame)
  put(d,672,26,f'{i/24:05.2f} / {n/24:.2f} s',19,white,True,'rm',True)
  d.line((16,49,16+round(655*(i+1)/n),49),'#B2C8E1',2)
  for j,k in enumerate(arms):
   x=16+336*j
   a=data[view,k][i];c=labels[k][1]
   put(d,x+307,79,f"#{bisect.bisect_right(cuts[k],i):02d}   有效 {counts[k][i]}/{i+1}",15,white,True,'rm')
   u=xy(i,x,0)[0]
   d.line((u,650,u,742),'#CBD6DD',1)
   if a['ok']:
    put(d,x+84,634,f"{a['eye_x']:.1f}",19,c,True,'lm',True)
    put(d,x+307,634,f"{a['eye_px']:.1f} px",19,white,True,'rm',True)
    _,v=xy(i,x,a['eye_x'])
    d.ellipse((u-4,v-4,u+4,v+4),fill=c,outline=white)
    b=x+round(a['eye_x'])
    d.polygon([(b-5,619),(b+5,619),(b,612)],fill=c)
   else:
    put(d,x+85,634,'失效',15,red,True)
    put(d,x+307,634,'—',19,red,True,'rm')
  canvas=np.asarray(frame)[:,:,::-1].copy()
  for j,k in enumerate(arms):
   x=16+336*j;canvas[top:top+512,x:x+320]=next(streams[k])
  if i==min(430,n-1):cv.imwrite(str(W/(name+'.png')),canvas)
  enc.stdin.write(canvas.tobytes())
 enc.stdin.close()
 assert enc.wait()==0
 dec=cv.VideoCapture(str(path))
 assert tuple(dec.get(z) for z in (3,4,5,7))==(width,height,24,n)
 streams={k:stream(k) for k in arms}
 qc=[]
 for i in range(n):
  ok,img=dec.read();assert ok
  for j,k in enumerate(arms):
   x=16+336*j
   err=cv.absdiff(img[top:top+512,x:x+320],next(streams[k])).mean()
   qc.append(dict(arm=k,index=i,mae=err))
 assert not dec.read()[0]
 dec.release()
 t.write(name+'_qc.csv',qc)
 result=dict(frames=n,fps=24,seconds=n/24,sha256=t.sha(path),max_mae=max(r['mae'] for r in qc))
 t.save(W/(name+'.json'),result)
 print(result)
 assert result['max_mae']<6
if __name__=='__main__':
 N=int(sys.argv[1])
 data,traces=score(N,True)
 build(N,data,traces)
 if 'net' in sys.argv:build(N,data,traces,'net')

