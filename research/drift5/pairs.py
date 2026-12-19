"""Pixel cost of the decoder at fixed latent, compared with a dense repeat."""
from summarize import *
from score import video
def compare_pair(left,right):
    _,count,fps=mode_of(left)
    rows=[]
    for j in range(7,11):
        a,b=rec(left,j),rec(right,j)
        assert a['parent']==b['parent'] and a['tail']==b['tail']
        diff={}
        for suffix,key in [('.raw.mp4','raw'),('.mp4','pub')]:
            values=[]
            frames=zip(video(segment(left,j).with_suffix(suffix)),video(segment(right,j).with_suffix(suffix)),strict=True)
            for k,(x,y) in enumerate(frames):
                if key=='raw' and (k<22 or k-22 in a['drop']):continue
                values.append(cv.absdiff(x,y).mean())
            assert len(values)==count
            diff[key+'_mae']=np.mean(values)
            diff[key+'_p95']=np.percentile(values,95)
        rows.append(dict(left=left,right=right,segment=j,decode_saved=timing(a)['decode']-timing(b)['decode'],**diff))
    return rows
if __name__=='__main__':
    allrows=[]
    for tag in keys:
        if segment('i'+tag,10).with_suffix('.json').exists():
            allrows+=compare_pair('l'+tag,'i'+tag)
        if tag.startswith('q'):
            allrows+=compare_pair('l'+tag,'ls'+tag[-2:])
            allrows+=compare_pair(tag,'l'+tag)
    write('pairs.csv',allrows)
    for pair in sorted({(r['left'],r['right']) for r in allrows}):
        data=[r for r in allrows if (r['left'],r['right'])==pair]
        print(*pair,*[round(mean(data,k),4) for k in ('decode_saved','raw_mae','pub_mae')])
