"""Measure the recording independently of source-pixel values, using screen geometry only."""
from measure import *
import av
def evaluate():
    samples=list(csv.DictReader((W/'alignment.csv').open()))
    frames=np.array([int(v['mov_frame']) for v in samples])
    geom=np.array([np.interp(np.arange(1573),frames,[float(r[k]) for r in samples]) for k in ['x','y','scale']]).T
    rows=[]
    with av.open(str(MOV)) as source:
        for j,f in enumerate(source.decode(video=0)):
            assert abs(f.time-j/30)<.0001
            b=f.to_ndarray(format='bgr24')
            x,y,s=geom[j]
            # Only use the region with visible face, no outside padding when estimating global statistics.
            M=np.float32([[s,0,x],[0,s,y]])
            im=cv.warpAffine(b,M,(320,512),flags=cv.INTER_LINEAR|cv.WARP_INVERSE_MAP)
            m,crop,yy,shine=features(im)
            screen=b[160:936,20:532] if j<540 else b[197:978,20:520]
            gray=cv.cvtColor(screen,cv.COLOR_BGR2GRAY)
            g=cv.magnitude(cv.Sobel(gray,cv.CV_32F,1,0),cv.Sobel(gray,cv.CV_32F,0,1))
            rows.append(dict(f=j,t=f.time,conf=m['conf'],skin_y=m['skin_y'],face_y=m['face_y'],white=m['white'],
                             skin_s=m['skin_s'],spec=m['spec'],fh_p99=m['fh_p99'],nose_p99=m['nose_p99'],
                             cheek_p99=m['cheek_p99'],sigma=gray.std(),e100=100*(g>100).mean(),
                             rg=screen[...,2].mean()/screen[...,1].mean()))
    assert len(rows)==1573
    write('phone_frames.csv',rows)
    groups=[]
    for low,high in [(t,t+5) for t in range(0,51,5)]+[(35.5,36),(40,40.5),(41.5,46),(47.5,52)]:
        q=rows[int(low*30):int(high*30)]
        stats={k:np.mean([r[k] for r in q]) for k in q[0] if k not in ('f','t')}
        groups.append(dict(start=low,end=min(high,len(rows)/30),**stats))
    write('phone_windows.csv',groups)
if __name__=='__main__':evaluate()
