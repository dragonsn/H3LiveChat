"""Plot equal-time net frames. Omit facial measurements after a failed validity check."""
from analyze import *
from compare import Image,ImageDraw,put
from itertools import groupby
def chart():
 rows=t.rows('timeline.csv')
 series={k:[r for r in rows if r['arm']==k and r['view']=='net'] for k in arms}
 n=min(map(len,series.values()))
 end=n/24
 labels={'I2':('原 I2 起步','#B45114'),'still':('末帧定格起步','#00796D')}
 ink='#152B43';muted='#52687A';rule='#D9E1E9'
 im=Image.new('RGB',(1260,880),'#F6F8FB');d=ImageDraw.Draw(im)
 put(d,44,48,'静止父片能让脸留在中线吗？',32,ink,True)
 put(d,44,93,f'B 提示   /   24 fps   /   前 {n} 帧净新增画面，逐帧对齐',20,muted)
 for j,(k,(lab,c)) in enumerate(labels.items()):
  x=790+j*188
  d.line((x,53,x+26,53),c,5)
  put(d,x+34,53,lab,19,c,True)
 x0,x1=119,1204
 def xx(t):return x0+(x1-x0)*t/end
 for j,(key,title,lo,hi,step) in enumerate([('eye_x','眼中点横坐标  /  px',40,200,40),('eye_px','眼距  /  px',64,96,8),('E100','全图强边 E100  /  %',0,20,5)]):
  top=175+224*j;bottom=top+144
  yy=lambda v:bottom-(v-lo)/(hi-lo)*144
  put(d,44,top-31,title,21,ink,True)
  d.rectangle((x0,top,x1,bottom),'white')
  for v in range(lo,hi+1,step):
   y=yy(v)
   d.line((x0,y,x1,y),('#8392A2' if v==160 else rule),2 if v==160 else 1)
   put(d,x0-16,y,str(v),17,muted,False,'rm',True)
  for sec in range(0,int(end)+1,4):
   if 0<end-sec<1.7:continue
   x=xx(sec)
   d.line((x,top,x,bottom),rule)
   put(d,x,bottom+19,str(sec),17,muted,False,'mm',True)
  put(d,x1,bottom+19,f'{end:.2f} s',17,muted,False,'rm',True)
  for k,rr in series.items():
   lab,c=labels[k]
   first=next((int(r['index']) for r in rr[:n] if r['ok']=='0'),None)
   if first!=None:
    x=xx(first/24)
    for y in range(top,bottom,9):d.line((x,y,x,y+4),c,1)
    if j==0:put(d,x,top-25,f'{first/24:.2f} s',18,c,True,'mm',True)
   last=None
   for i,r in enumerate(rr[:n]):
    if not r.get(key):last=None;continue
    v=float(r[key])
    pt=(xx(i/24),yy(v))
    if last:d.line((*last,*pt),c,3)
    else:d.ellipse((pt[0]-1,pt[1]-1,pt[0]+1,pt[1]+1),fill=c)
    last=pt
 put(d,44,840,'竖虚线标出首次测区失效。眼中点与眼距只绘制有效脸帧，x = 160 为画面中线。',19,muted)
 im.save(W/'trajectory.png')
if __name__=='__main__':chart()
