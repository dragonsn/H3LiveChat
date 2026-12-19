"""Remux the four published segments, then compose on the union of the original PTS."""
from run import *
from batch import tags
import av, statistics
from PIL import Image,ImageDraw,ImageFont
VIDEO=D/'video'
exact={'x17':(107,85,Fraction(120,7)),'x21':(124,102,Fraction(144,7))}
def mode_of(tag):return exact[tag] if tag in exact else modes[tag[-2:]]
VIDEO.mkdir(exist_ok=True)
def join(tag):
    dest=VIDEO/(tag+'.mp4')
    paths=[segment(tag,n).with_suffix('.mp4') for n in range(7,11)]
    _,c,fps=mode_of(tag)
    if dest.exists():
        with av.open(str(dest)) as check:
            v=check.streams.video[0]
            remux=v.duration*v.time_base!=4*c/fps
    else:remux=True
    if remux:
        with av.open(str(dest),'w',options={'movflags':'+faststart','movie_timescale':'14400'}) as sink:
            for j,path in enumerate(paths):
                with av.open(str(path)) as inp:
                    s=inp.streams.video[0]
                    if not j:
                        template=s.codec_context.extradata
                        out=sink.add_stream_from_template(s)
                    assert template==s.codec_context.extradata
                    offset=Fraction(j*c,fps)/s.time_base
                    assert offset.denominator==1
                    for packet in inp.demux(s):
                        if packet.dts is None:continue
                        packet.pts+=int(offset)
                        packet.dts+=int(offset)
                        packet.stream=out
                        sink.mux(packet)
    with av.open(str(dest)) as inp:
        s=inp.streams.video[0]
        assert s.frames==4*c and s.duration*s.time_base==4*c/fps and s.average_rate==fps
        for i,f in enumerate(inp.decode(s)):
            assert f.pts*f.time_base==i/fps
        assert i+1==4*c
    # Require a decoded match across all four joins, including B-frame ordering.
    cap=cv.VideoCapture(str(dest))
    for p in paths:
        seg=cv.VideoCapture(str(p))
        for _ in range(c):
            ok,b=cap.read()
            assert ok and np.array_equal(b,seg.read()[1]),p
        assert not seg.read()[0]
        seg.release()
    assert not cap.read()[0]
    cap.release()
    return dest
def rate(tag):
    return f'{float(mode_of(tag)[2]):.2f}'.removesuffix('.00')+' fps'
def quant(tag):return 'INT4' if tag.startswith('i') else 'INT8'
def switch(tag):return {'q':'关','s':'12,288','a':'4,096','x':'关'}[tag[-3]]
def label(tag):
    return rate(tag)+'   ·   '+quant(tag)
def font(n,bold=False):
    return ImageFont.truetype('C:/Windows/Fonts/msyh'+('bd' if bold else '')+'.ttc',n)
palette=['#60E6CE','#FECA72','#A7BCFF','#FFA996','#D9A9FF','#91DCFD']
def card(i,tag,seg):
    im=Image.new('RGB',(320,72),'#162233')
    d=ImageDraw.Draw(im)
    d.rectangle((0,0,4,71),fill=palette[i])
    d.text((16,7),label(tag),font=font(21,True),fill='#F8FAFF')
    d.text((16,39),'Spark  '+switch(tag),font=font(16),fill=palette[i])
    d.text((302,37),'I'+str(seg),font=font(18,True),fill='#E4E9F2',anchor='rt')
    return np.asarray(im)
panels={
    'exact':('同一原片，两种时间轴','每对左侧按整数帧率抽帧，右侧保留全部新帧',['q20','x21','q16','x17']),
    'fps':('帧率对照','同一 I6 分叉    /    INT8    /    Spark 关',['q24','q20','q16','q14']),
    'compare':('四段连续回放','上排   帧率对照         下排   16 fps 开关对照',['q24','q20','q16','s16','iq16','is16']),
    'switch16':('16 fps   ·   默认门槛','同一显存预算    /    12,288 行未触发稀疏注意力',['lq16','ls16','iq16','is16']),
    'active16':('16 fps   ·   降低门槛','同一显存预算    /    4,096 行启用稀疏注意力',['lq16','la16','iq16','ia16']),
}
def compare(name):
    title,subtitle,keys=panels[name]
    n=len(keys)
    cols=3 if n==6 else 4
    gap=8
    W,H=cols*328+8,(n//cols)*600+72
    back=Image.new('RGB',(W,H),'#091321')
    d=ImageDraw.Draw(back)
    d.text((16,11),title,font=font(28,True),fill='#F3F6FB')
    d.text((W-16,21),subtitle,font=font(17),fill='#AEC2D9',anchor='rt')
    cards=[[card(i,k,j) for j in range(7,11)] for i,k in enumerate(keys)]
    board=np.array(back)
    tb=Fraction(1,14400)
    rates=[mode_of(k)[2] for k in keys]
    assert all((1/f/tb).denominator==1 for f in rates)
    lengths=[4*mode_of(k)[1] for k in keys]
    caps=[cv.VideoCapture(str(VIDEO/(k+'.mp4'))) for k in keys]
    last=[-1]*n
    ticks=sorted({int(j/f/tb) for f,c in zip(rates,lengths) for j in range(c)})
    end=max(int(c/f/tb) for f,c in zip(rates,lengths))
    durations=dict(zip(ticks,np.diff(ticks+[end])))
    dest=D/(name+'.mp4')
    with av.open(str(dest),'w',options={'movflags':'+faststart','video_track_timescale':str(tb.denominator)}) as out:
        stream=out.add_stream('libx264',rate=48 if n==6 else 30)
        stream.width=W
        stream.height=H
        stream.pix_fmt='yuv420p'
        stream.time_base=stream.codec_context.time_base=tb
        cap=str(n*425)+'k'
        stream.options={'preset':'medium','crf':'26','bf':'0','threads':'6','g':'120','maxrate':cap,'bufsize':cap}
        def mux(packets):
            for p in packets:
                p.duration=int(durations[p.pts])
                out.mux(p)
        for t in ticks:
            for i,f in enumerate(rates):
                j=min(lengths[i]-1,int(t*tb*f))
                if last[i]==j:continue
                assert j==last[i]+1
                last[i]=j
                ok,b=caps[i].read()
                assert ok
                x,y=8+328*(i%cols),64+600*(i//cols)
                seg,idx=divmod(j,lengths[i]//4)
                board[y:y+72,x:x+320]=cards[i][seg]
                board[y+72:y+584,x:x+320]=b[:,:,::-1]
                board[y+584:y+588,x:x+320]=[41,54,71]
                board[y+584:y+588,x:x+int(320*(idx+1)/(lengths[i]//4))]=[104,222,203]
            v=av.VideoFrame.from_ndarray(board,format='rgb24')
            v.pts=t
            v.time_base=tb
            mux(stream.encode(v))
            if t==int(16/tb):Image.fromarray(board).save(D/(name+'.jpg'),quality=90)
        mux(stream.encode())
    for c in caps:c.release()
    with av.open(str(dest)) as inp:
        s=inp.streams.video[0]
        pts=[f.pts*f.time_base for f in inp.decode(s)]
        assert pts==[t*tb for t in ticks] and abs(s.duration*s.time_base-end*tb)<.001
        print(name,len(pts),float(end*tb),dest.stat().st_size,flush=True)

if __name__=='__main__':
    for k in tags:
        if segment(k,10).with_suffix('.json').exists():join(k)
    for name in sys.argv[1:]:compare(name)
