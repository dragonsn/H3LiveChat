"""Build and decode-check a synchronized comparison of final clips at native resolution."""
from metrics import t, ROOT, OLD, RUNS, clip, history, stats
from compare import put, Image, ImageDraw
from itertools import chain
from bisect import bisect_right
import numpy as np
import cv2 as cv
import subprocess
import sys

LABELS = {'live':('线上发布片','#FFBC87'), 'ref8':('原版 ref','#ABBFD4'),
          'lock':('Sato  A  ·  末尾加锁','#6FE0C1'), 'lockB':('Sato  B  ·  开头加锁','#B9AFFA')}
BG = '#0E141D'
MUTED = '#AFBECD'
WHITE = '#F3F6FB'
H, TOP = 768, 94

def source(arm):
    if arm=='live':
        yield from chain.from_iterable(t.frames(t.live(i)) for i in range(3,12))
    else:
        folder = OLD if arm=='ref8' else RUNS[arm][0]
        yield from t.frames(clip(folder,history(folder,10),'join'),119)

def prepare(arms):
    settings = t.rows('settings.csv')
    timeline = t.rows('timeline.csv')
    data, cuts = {},{}
    for k in arms:
        data[k] = [dict((a,float(b)) for a,b in f.items() if a not in ('arm','view') and b)
                   for f in timeline if f['arm']==k and f['view']==('net' if k=='live' else 'final')]
        assert data[k] and all(a['index']==i for i,a in enumerate(data[k]))
        cuts[k] = ([119*i for i in range(9)] if k=='live' else
                   [int(q['cut'])-119 for q in settings if q['arm']==k])
    N = min(len(a) for a in data.values())
    bins = {k:[stats(data[k][i:min(i+24,N)]) for i in range(0,N,24)] for k in arms}
    return N,bins,cuts

def panel(arms,N,bins,index,steps):
    width = 16+336*len(arms)
    p = Image.new('RGB',(width,H),BG)
    d = ImageDraw.Draw(p)
    put(d,16,25,'I2 续写   /   锁脸与固定机位',21,WHITE,True)
    put(d,width-16,25,f'{index:02d} – {min(index+1,N/24):g} 秒    ·    24 fps',17,MUTED,False,'rm')
    for j,k in enumerate(arms):
        label,col = LABELS[k]
        x = 16+336*j
        d.rectangle((x,55,x+319,730),'#192330')
        d.rectangle((x,55,x+3,93),col)
        put(d,x+14,74,label,19,col,True)
        put(d,x+306,74,('I'+str(steps[j]+2) if k=='live' else f'#{steps[j]:02d}'),19,WHITE,True,'rm',True)
        a = bins[k][index]
        ok = int(a['ok'])
        colored = col if ok>=a['frames']/2 else '#FFA586'
        put(d,x+12,626,'有效脸帧',15,MUTED)
        put(d,x+307,626,f"{ok} / {a['frames']}",19,colored,True,'rm',True)
        d.line((x+12,644,x+307,644),'#334152')
        for u,(key,title) in enumerate([('E100','强边 E100'),('skinY','皮肤亮度'),('nose_white','鼻梁近白')]):
            xx=x+12+103*u
            put(d,xx,663,title,15,MUTED)
            show = key=='E100' or ok>=a['frames']/2
            msg = (f'{a[key]:.1f}'+('' if key=='skinY' else '%')) if show else '—'
            put(d,xx,698,msg,23,col if key=='E100' else WHITE,True,'lm',show)
    put(d,16,748,'按秒统计，面部有效帧不足一半时隐藏局部数值。',15,MUTED)
    put(d,width-16,748,'320 × 512  /  原速',15,MUTED,False,'rm')
    return np.asarray(p)[:,:,::-1].copy()

def build(arms,name):
    N,bins,cuts = prepare(arms)
    t.write(name+'_seconds.csv',[dict(arm=k,t=i,**a) for k in arms for i,a in enumerate(bins[k])])
    width = 16+336*len(arms)
    path = ROOT/(name+'.mp4')
    streams = [source(k) for k in arms]
    enc = subprocess.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s',
            f'{width}x{H}','-r','24','-i','-','-an','-c:v','libx264','-threads','6','-preset','fast',
            '-crf','12','-pix_fmt','yuv420p','-movflags','+faststart',str(path)],stdin=subprocess.PIPE)
    old = None
    try:
        for i in range(N):
            stamp = (i//24,tuple(bisect_right(cuts[k],i) for k in arms))
            if stamp!=old:
                canvas = panel(arms,N,bins,*stamp)
                old = stamp
            for j,stream in enumerate(streams):
                x = 16+336*j
                canvas[TOP:TOP+512,x:x+320] = next(stream)
            canvas[46:48,16:width-16] = [72,55,45]
            canvas[46:48,16:16+round((width-32)*(i+1)/N)] = [211,205,182]
            if i==222: cv.imwrite(str(ROOT/(name+'.png')),canvas)
            enc.stdin.write(canvas.tobytes())
    finally:
        enc.stdin.close()
    assert enc.wait()==0
    dec = cv.VideoCapture(str(path))
    assert (dec.get(3),dec.get(4),dec.get(5),dec.get(7))==(width,H,24,N)
    streams = [source(k) for k in arms]
    qc=[]
    for i in range(N):
        ok,img = dec.read()
        assert ok
        for j,k in enumerate(arms):
            x=16+336*j
            mae=cv.absdiff(img[TOP:TOP+512,x:x+320],next(streams[j])).mean()
            qc.append(dict(arm=k,index=i,mae=mae))
    assert not dec.read()[0]
    dec.release()
    t.write(name+'_qc.csv',qc)
    worst=max(q['mae'] for q in qc)
    assert worst<6
    result=dict(arms=arms,width=width,height=H,frames=N,fps=24,duration=N/24,
                max_mae=worst,sha256=t.sha(path))
    t.save(ROOT/(name+'.json'),result)
    print(result)

if __name__=='__main__':
    selected = sys.argv[1] if len(sys.argv)>1 else 'lockB'
    build(['live',selected],'compare')
    if selected!='lock':build(['live','lock'],'compare_A')
    build(['live','ref8','lock','lockB'],'all')
