"""Edit-only presentation. Unscaled, simultaneous 24fps. Read metrics from the actual final encodes."""
from tables import *
from PIL import Image, ImageDraw, ImageFont
from itertools import chain
from functools import lru_cache
import bisect
@lru_cache(None)
def font(size,bold=False,num=False):
    f=('consolab.ttf' if bold else 'consola.ttf') if num else ('msyhbd.ttc' if bold else 'msyh.ttc')
    return ImageFont.truetype('C:/Windows/Fonts/'+f,size)
ink='#F1F5FA';grey='#ACBDD0';bg='#09111C';panel='#121F2F'
labels={'live':('线上 · 7 步 latent','发布片   /   4 次采样','#FFB970'),
        'same':('Sato · 同提示','I2 视频起步   /   7 次采样','#6FDFCA'),
        'direct':('Sato · 同提示直连','I2 尾 latent 起步   /   7 次采样','#A7B6FF'),
        'ref':('Sato · 视频引用','原文追加 <Video 1>   /   7 次采样','#E6A4ED')}
def put(draw,x,y,msg,size,color=ink,strong=False,align='lm',num=False):
    draw.text((x,y),msg,font=font(size,strong,num),fill=color,anchor=align)
def metric(a,k):
    x=a.get(k,np.nan)
    return f'{x:.1f}%' if np.isfinite(x) else '—'
def segment_data(arm):
    if arm=='live':
        a=sum([get('live'+str(n)) for n in range(2,12)],[])
        cuts=[119*i for i in range(1,10)]
        seq=chain.from_iterable(frames(live(n),71 if n==2 else 0) for n in range(2,12))
    else:
        a=get(arm+'_final')
        cuts=[int(r['cut']) for r in rows('settings.csv') if r['arm']==arm]
        seq=frames(video(arm+'10','join'),71)
    return a[71:],cuts,seq
def main(arms):
    data=[segment_data(k) for k in arms]
    N=min(len(a) for a,_,_ in data)
    width=16+336*len(arms);height=864
    colors=[labels[k][2] for k in arms]
    secs=[];bins=[]
    for k,(a,cuts,_) in zip(arms,data):
        bins.append([])
        for i in range(0,N,24):
            q=safe(a[i:min(i+24,N)])
            bins[-1].append(q)
            secs.append(dict(arm=k,t=i//24-2,**q))
    write('video_windows.csv',secs)
    def dashboard(index,steps):
        im=Image.new('RGB',(width,height),bg);d=ImageDraw.Draw(im)
        put(d,16,31,'高光与锐化  /  同一 I2 续写',24,ink,True)
        put(d,width-16,31,('父段末尾' if index<2 else f'续写  {index-2:02d} 秒')+'    ·    24 fps',20,grey,True,'rm')
        for j,k in enumerate(arms):
            x=16+j*336
            name,sub,color=labels[k]
            d.rectangle((x,63,x+319,829),fill=panel)
            d.rectangle((x,63,x+319,66),fill=color)
            put(d,x+10,88,name,20,color,True)
            s=steps[j]
            put(d,x+309,88,('I'+str(2+s) if k=='live' or not s else f'#{s:02d}'),19,ink,True,'rm',True)
            put(d,x+10,116,sub,15,grey)
            r=bins[j][index]
            put(d,x+11,668,'强边 E100',16,grey)
            put(d,x+308,668,metric(r,'E100'),26,color,True,'rm',True)
            ok=r['ok_n']>=r['frames']/2
            put(d,x+11,702,'皮肤近白',16,grey)
            put(d,x+308,702,metric(r,'ok_white240') if ok else '—',23,ink,True,'rm',ok)
            put(d,x+11,734,'鼻梁近白',16,grey)
            put(d,x+308,734,metric(r,'ok_nose_white') if ok else '—',23,ink,True,'rm',ok)
            put(d,x+11,765,'有效面部帧',15,grey)
            put(d,x+308,765,f"{r['ok_n']} / {r['frames']}",18,grey if ok else '#FEA98D',True,'rm',True)
            d.line((x+12,816,x+307,816),'#38495F')
            def xy(i,v):return (x+12+round(295*i/(len(bins[j])-1)),816-round(37*min(v,35)/35))
            pts=[xy(i,q['E100']) for i,q in enumerate(bins[j])]
            d.line(pts,fill='#41536B',width=2)
            if index:d.line(pts[:index+1],fill=color,width=2)
            a,b=pts[index]
            d.ellipse((a-3,b-3,a+3,b+3),fill=color)
        put(d,16,846,'按秒统计   ·   折线为 E100（0–35%）   ·   有效面部帧不足一半时，近白显示为 —',15,grey)
        return np.asarray(im)[:,:,::-1].copy()
    pipe=subprocess.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s',f'{width}x{height}','-r','24','-i','-','-an','-c:v','libx264','-preset','veryfast','-threads','6','-crf','13','-pix_fmt','yuv420p','-movflags','+faststart',str(W/'compare.mp4')],stdin=subprocess.PIPE)
    old=None
    for i in range(N):
        steps=tuple(bisect.bisect_right(cuts,i+71) for _,cuts,_ in data)
        key=(i//24,steps)
        if key!=old:img=dashboard(*key);old=key
        for j,(_,_,seq) in enumerate(data):
            x=16+j*336
            img[134:646,x:x+320]=next(seq)
        img[56:58,16:width-16]=[59,43,31]
        img[56:58,16:16+int((width-32)*(i+1)/N)]=[209,171,137]
        if i==min(48+24*39+12,N-1):cv.imwrite(str(W/'preview.png'),img)
        pipe.stdin.write(img.tobytes())
    pipe.stdin.close()
    assert pipe.wait()==0 and length(W/'compare.mp4')==N
    print(arms,N,N/24,width,height,sha(W/'compare.mp4'))
if __name__=='__main__':main(sys.argv[1:] or ['live','same','direct','ref'])
