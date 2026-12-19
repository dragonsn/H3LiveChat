"""Export synchronized, unscaled stills from each step's first joined encode."""
from analyze import *
from compare import Image,ImageDraw,put
def snapshots():
 points=[0,48,237,430]
 rows=t.rows('timeline.csv')
 p=Image.new('RGB',(1350,1196),'#0D1520')
 d=ImageDraw.Draw(p)
 put(d,20,32,'B 提示   /   同一续写时刻的净新增帧',25,'#F2F6FA',True)
 put(d,1330,32,'320 × 512    ·    24 fps',18,'#BDCADA',False,'rm')
 for j,arm in enumerate(arms):
  y=112+562*j
  col=['#FFC082','#60E3CD'][j]
  title=['原 I2','末帧定格'][j]
  for k,i in enumerate(points):
   r=next(r for r in rows if r['arm']==arm and r['view']=='net' and int(r['index'])==i)
   frame=int(r['source_frame'])
   b=next(t.frames(clip(arm,int(r['step'])),frame,frame+1))
   x=20+330*k
   p.paste(Image.fromarray(b[:,:,::-1]),(x,y))
   put(d,x,y-23,title,18,col,True)
   put(d,x+157,y-23,f"{i/24:.2f} s",18,'#F2F6FA',True,'mm',True)
   valid=r['ok']=='1'
   put(d,x+320,y-23,f"x {float(r['eye_x']):.1f}" if valid else '测区失效',17,'#C0D0DA' if valid else '#FF9477',False,'rm')
 p.save(W/'samples.png')
if __name__=='__main__':snapshots()
