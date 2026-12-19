"""Offline candidate calculations. Neither saves any frames nor invokes generation."""
from summarize import z,runs,main,global_m,write,c,np,old,Path,e
from time import perf_counter
import av
def normalize(a):
    # limited-range 4:2:0, an experimental alternative only for this untagged sample
    return c.cvtColor(a,c.COLOR_YUV2BGR_I420)
def damp(a,target,separate=True):
    mean=np.array(c.mean(a)[:3])
    ref=np.array([target[k] for k in ['B','G','R']])
    y=c.cvtColor(a,c.COLOR_BGR2GRAY)
    gain=1+np.clip(.5*(target['C']/max(1,c.meanStdDev(y)[1][0,0])-1),-.03,.03)
    shift=np.clip(.5*(ref-mean),-3,3)
    if separate:
        # Independent limits keep exposure changes from exhausting the white-balance budget.
        dy=np.dot(ref-mean,[.114,.587,.299])
        shift=np.clip(.5*dy,-3,3)+np.clip(.5*(ref-mean-dy),-3,3)
    lut=(np.arange(256)[:,None]-mean)*gain+mean+shift
    return c.LUT(a,np.uint8(np.clip(np.rint(lut),0,255)).reshape(256,1,3))
def trial():
    result=[]
    for a,t in runs([int(x['i']) for x in z if x['mode']=='RF']):
        anchor=c.imread(str(main/f'{a:04d}.tail.png'))
        target=global_m(anchor)
        for i in range(a+1,t+1):
            raw=c.imread(str(main/f'{i:04d}.tail.png'))
            path=main/f'{i:04d}.attempt0.h3.mp4'
            with av.open(str(path)) as vc:
                vc.streams.video[0].thread_count=1
                for f in vc.decode(video=0):pass
                yuv=f.to_ndarray(format='yuv420p')
            for label,func in [('as_is',lambda:raw),('I420',lambda:normalize(yuv)),('joint',lambda:damp(raw,target,False)),('damp',lambda:damp(raw,target))]:
                v=func()
                tic=perf_counter()
                for j in range(40):func()
                timing=(perf_counter()-tic)*25
                gm=global_m(v)
                result.append(dict(i=i,source=a,strict=e[i-2]['strict'],method=label,
                    mae=np.mean(c.absdiff(raw,v)),ms=timing,
                    **{'err_'+k:abs(gm[k]-target[k]) for k in ['Y','C','RG','BG','H']},
                    delta_clip=gm['clip']-global_m(raw)['clip']))
    write('proxy.csv',result)
    for label in ['as_is','I420','joint','damp']:
        for strict in [False,True]:
            vals=[x for x in result if x['method']==label and (not strict or x['strict'])]
            print(label,strict,len(vals),{k:round(np.median([x[k] for x in vals]),5) for k in ['err_Y','err_C','err_RG','err_BG','err_H','mae','ms','delta_clip']})
def fixed():
    data=[]
    for name in old:
        d=Path('runtime',name)
        target=global_m(c.imread(str(d/'0001.tail.png')))
        for i in range(2,11):
            raw=c.imread(str(d/f'{i:04d}.tail.png'))
            v=damp(raw,target)
            a=global_m(raw);b=global_m(v);joint=global_m(damp(raw,target,False))
            data.append(dict(name=name,i=i,mae=np.mean(c.absdiff(raw,v)),delta_clip=b['clip']-a['clip'],
                **{m+k:abs(src[k]-target[k]) for k in ('Y','C','RG','BG') for m,src in [('before_',a),('joint_',joint),('after_',b)]}))
    write('proxy_fixed.csv',data)
if __name__=='__main__':
    trial()
    fixed()
