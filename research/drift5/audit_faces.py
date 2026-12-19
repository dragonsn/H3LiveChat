"""Recheck all detections against a fixed central portrait region, including bright frames."""
from score import *
from batch import tags
from movies import exact
import concurrent.futures

def audit(tag):
    changed=[]
    for raw in ([False] if tag in exact else [True,False]):
        path=TMP/tag/('native.csv' if raw else 'frames.csv')
        with path.open() as fp:rows=list(csv.DictReader(fp))
        prev=anchor if raw else cv.imread(str(segment('anchor',6).with_suffix('.png')))
        index=0
        for j in range(7,11):
            p=segment(tag,j)
            r=read(p.with_suffix('.json'))
            for i,b in enumerate(video(p.with_suffix('.raw.mp4' if raw else '.mp4'))):
                if raw and (i<22 or i-22 in r['drop']):continue
                old=rows[index]
                fs=m.net.detect(b)[1]
                f=max(fs,key=lambda f:f[2]*f[3]) if fs is not None else None
                if f is None or f[2]<25 or not(64<=f[0]+f[2]/2<256 and 78<=f[1]+f[3]/2<270):
                    rm=metrics(b,prev)
                    if old['detect']!=str(rm['detect']) or float(old['skin'] or 0)-float(rm['skin'] or 0)>.01:
                        changed.append(dict(tag=tag,raw=raw,segment=j,f=old['f'],box=' '.join(map(str,f[:4])) if f is not None else '',
                            old=old['skin'],new=rm['skin'],detector=rm['detect'],dark=rm['dark']))
                        old.update(rm)
                index+=1
                prev=b
        assert index==len(rows)
        write(path,rows)
    return changed
if __name__=='__main__':
    cv.setNumThreads(1)
    with concurrent.futures.ProcessPoolExecutor(8) as pool:
        changes=[r for group in pool.map(audit,tags+list(exact)) for r in group]
    if changes:write(D/'face_review.csv',changes)
    print(len(changes))
