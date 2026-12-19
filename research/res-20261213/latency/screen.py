"""Flag high contrast white glyphs in the lower part of actual frames. Inspect candidates by eye."""
from qa import *
def scan():
    path=HERE/'screen.json'
    seen=read(path) if path.exists() else {}
    for f in sorted(HERE.glob('*-?/*.mp4')):
        key=f.relative_to(HERE).as_posix()
        if key in seen:continue
        with av.open(str(f)) as c:
            v=c.streams.video[0];v.thread_count=1
            scores=[]
            for x in c.decode(v):
                y=x.to_ndarray(format='yuv420p')[436:503,27:-27]
                edge=cv2.morphologyEx(y,cv2.MORPH_GRADIENT,np.ones((5,5),np.uint8))
                scores.append(int(((y>182)&(edge>115)).sum()))
        assert len(scores)==107
        seen[key]={'max':max(scores),'idx':int(np.argmax(scores)),'hits':sum(v>480 for v in scores)}
    b.save(path,seen)
    print([(k,v) for k,v in seen.items() if v['max']>480])
def crop():
    seen=read(HERE/'screen.json')
    which=[k for k in seen if seen[k]['max']>480]
    if not which:return
    box=Image.new('RGB',(960,134*((len(which)+2)//3)),'#142238')
    draw=ImageDraw.Draw(box)
    font=ImageFont.truetype('C:/Windows/Fonts/consola.ttf',15)
    for j,k in enumerate(which):
        x,y=j%3*320,j//3*134
        i=seen[k]['idx']
        draw.text((x,y),f'{k} #{i}',fill='white',font=font)
        rgb=next(a for t,a in enumerate(frames(HERE/k)) if t==i)
        box.paste(Image.fromarray(rgb[-108:]),(x,y+21))
    box.save(HERE/'flags.png')
if __name__=='__main__':scan();crop()
