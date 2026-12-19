"""Sensitivity to picking edges on the input alone, range clipping and threshold choice."""
from profiles import *
from summarize import rows,v
def main():
    z=[];guards=[];lines=(R/'tela-current.log').read_text(encoding='utf8',errors='replace').splitlines()
    prev=False
    for r,p in zip(rows('chain'),cohort()):
        code={k:r[k] for k in ('id','block','n')}
        assert int(r['before'])+1==int(r['after'])
        assert 'ViT3DDecoder int8' in lines[int(r['log'])-1]
        req,raw,pub=files(p);d=read(req)
        assert len(d['refs'])==1 and d['cfg']==1
        if r['n']=='0':
            assert not any(k.startswith('spark_') for k in d)
            if r['block'].startswith('e'):assert d['spark']=='on'
            fields=re.search(r'dit=([.0-9]+)s vae=([.0-9]+)s',lines[int(r['log'])])
            assert all(abs(float(x)-float(r[k])/1000)<.01 for x,k in zip(fields.groups(),('dit_ms','decode_ms')))
            continue
        if r['n']=='1':
            baseline=next(x for x in rows('ends') if x['id']==r['id'] and x['pos']=='pub123')
            orig={k:val for k,val in d.items() if k not in ('refs','first_frame')}
            prev=False
        assert orig=={k:val for k,val in d.items() if k not in ('refs','first_frame')}
        end=next(x for x in rows('ends') if x['id']==r['id'] and x['pos']=='pub123')
        e=float(end['E100'])-float(baseline['E100']);s=100*(float(end['S_C'])/float(baseline['S_C'])-1)
        flag=e>=1 and s>=10
        guards.append(dict(**code,dE100=e,S_C_pct=s,signal=int(flag),two=int(flag and prev)))
        prev=flag
        a=gray(cv.imread(str(parent(d))))
        with av.open(str(raw)) as c:
            st=c.streams.video[0];st.thread_count=1
            b=gray(next(c.decode(st)).to_ndarray(format='bgr24'))
        # Input-selected contrast peaks. Prevent selection on the next frame by
        # extracting coordinates through a second index image instead of pixel re-detection.
        pa,ix=on_input(a)
        assert np.array_equal(pa,a.ravel()[ix])
        for test,(x,y) in [('input_only',(pa,b.ravel()[ix].astype('f'))),('joint',get_profiles([a,b]))]:
            for limit in [False,True]:
                ok=np.ones(len(x),bool)
                if limit:ok=(np.minimum(x.min(1),y.min(1))>10)&(np.maximum(x.max(1),y.max(1))<250)
                peak=lambda q:np.diff(q[ok],axis=1)[:,7:12].max(1)
                z.append(dict(**code,test=test,mid=int(limit),N=ok.sum(),peak=(peak(y)-peak(x)).mean() if ok.any() else None))
    save('robust.csv',z);save('guard.csv',guards)
def on_input(a):
    # get_profiles() can return the index map in a second pass with identical geometry.
    return get_profiles([a],indices=True)
if __name__=='__main__':main()
