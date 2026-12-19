"""CPU-only in-memory distortion tests. No model or video file output."""
from profiles import *
from fractions import Fraction
def rt(im,crf=None,limited=False):
    f=av.VideoFrame.from_ndarray(cv.cvtColor(im,cv.COLOR_BGR2RGB),format='rgb24').reformat(format='yuv420p')
    for quality in (crf if isinstance(crf,tuple) else ([] if crf is None else [crf])):
        c=av.CodecContext.create('libx264','w');c.thread_count=1
        c.width,c.height,c.pix_fmt=320,512,'yuv420p';c.time_base=Fraction(1,24);c.framerate=Fraction(24)
        c.options={'crf':str(quality),'preset':'medium' if quality==16 else 'veryfast'}
        packets=c.encode(f)+c.encode(None)
        dec=av.CodecContext.create('h264','r');dec.thread_count=1
        fs=[q for pkt in packets for q in dec.decode(pkt)]+dec.decode(None)
        assert len(fs)==1
        f=fs[0]
    return decode(f,limited)
def decode(f,limited):
    if limited:return cv.cvtColor(f.to_ndarray(format='yuv420p'),cv.COLOR_YUV2BGR_I420)
    return f.to_ndarray(format='bgr24')
def soften(b,strength=.25):
    y=gray(b).astype('f');delta=strength*(cv.GaussianBlur(y,(5,5),.85)-y)
    return np.clip(b.astype('f')+np.rint(np.clip(delta,-5,5))[:,:,None],0,255).astype('uint8')
def compare(a,b):
    ini=features(a);fin=features(b)
    z=dict(**{k:fin[k]-ini[k] for k in 'Y C S E100 H RG D10 Y250 R250'.split()},
           H_pct=100*(fin['H']/ini['H']-1),mae=cv.absdiff(a,b).mean())
    p,q=get_profiles([gray(a),gray(b)]);v,w=analyze(p),analyze(q)
    z.update(N=len(p),**{k:(w[k]-v[k]).mean() for k in v})
    return z
def main():
    out=[]
    for r,p in zip(csv.DictReader((D/'chain.csv').open()),cohort()):
        if not r['block'].startswith('e08') or r['n']=='0':continue
        idk={k:r[k] for k in ('id','block','n')}
        req,raw,pub=files(p);a=cv.imread(str(parent(read(req))))
        b=cv.imread(str(p))
        def add(tag,x,y):out.append(dict(**idk,test=tag,**compare(x,y)))
        with av.open(str(raw)) as c:
            st=c.streams.video[0];st.thread_count=1
            first,tail=[f for i,f in enumerate(c.decode(st)) if i in [0,123]]
        h=decode(first,False);t=decode(tail,False)
        add('observed',a,h);add('raw_vs_pub',b,t);add('i420_read',t,decode(tail,True))
        add('pub_soft',b,soften(b));add('raw_soft',b,soften(t));add('raw_soft40',b,soften(t,.4))
        add('format',a,rt(a))
        u=a
        for i in range(1,8):
            u=rt(u,16)
            if i in (1,7):add('crf16x'+str(i),a,u)
        v=a
        for i in range(1,8):
            v=rt(v,(16,27))
            if i in (1,7):add('crf16_27x'+str(i),a,v)
        add('soft_to_pub',a,soften(a))
    save('controls.csv',out)
if __name__=='__main__':main()
