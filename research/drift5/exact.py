"""Alternate publication only. Same denoising and VAE calls as the integer-rate controls."""
from movies import *
from score import score
for tag,source in [('x17','q16'),('x21','q20')]:
    n,c,f=exact[tag]
    assert c/f==Fraction(119,24)
    (TMP/tag).mkdir(exist_ok=True)
    for j in range(7,11):
        p=segment(tag,j)
        raw=segment(source,j).with_suffix('.raw.mp4')
        pub=p.with_suffix('.mp4')
        start=clock()
        drop=publish(raw,pub,n,c,f)
        t=clock()-start
        save(p.with_suffix('.json'),dict(tag=tag,source=source,j=j,raw=sha(raw),pub=sha(pub),new=c,drop=drop,fps=str(f),transcode=t))
    join(tag)
    score(tag)
compare('exact')
