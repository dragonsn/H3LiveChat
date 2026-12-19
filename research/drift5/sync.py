"""Offline pulse test of trim and tempo only. No speech or frontend."""
from movies import *
from summarize import write
rows=[]
sr=48000
for tag in ('q24','q20','q16','q14','x21','x17'):
    n,c,f=mode_of(tag)
    t=float(c/f)
    tempo=((n-22)/24)/t
    x=np.zeros(int(sr*n/24),dtype='<f4')
    locations=[5, (n-22)//2, n-22-6]
    for j in [-10]+locations:
        num=round(sr*(22+j)/24)
        w=np.arange(-1200,1201)
        x[num+w]=np.cos(2*np.pi*850*w/sr)*np.hanning(len(w))
    af=f'atrim=start={22/24},asetpts=PTS-STARTPTS,atempo={tempo},apad,atrim=duration={t}'
    result=subprocess.run(['ffmpeg','-v','error','-f','f32le','-ac','1','-ar',str(sr),'-i','pipe:0',
        '-af',af,'-f','f32le','pipe:1'],input=x.tobytes(),capture_output=True,check=True)
    y=np.frombuffer(result.stdout,'<f4')
    assert abs(len(y)/sr-t)<1e-5
    where=np.flatnonzero(abs(y)>.08)
    groups=np.split(where,np.flatnonzero(np.diff(where)>sr*.1)+1)
    assert len(groups)==3
    for j,g in zip(locations,groups):
        actual=np.average(g,weights=y[g]**2)/sr
        expected=j/(24*tempo)
        rows.append(dict(tag=tag,output_s=t,tempo=tempo,src_index=j+22,expected_s=expected,
                      actual_s=actual,offset_ms=1000*(actual-expected)))
write('sync.csv',rows)
print(max(abs(r['offset_ms']) for r in rows))
