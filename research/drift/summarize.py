"""Aggregate by segment, adjacent edge and maximal consecutive run, never by independent frame."""
from measure import *
from itertools import groupby
def load(name):
    def num(k,v):
        if k in ('case','mode','static','context','args_diff'):return v
        return float(v) if v else np.nan
    with (out/(name+'.csv')).open(encoding='utf-8') as f:
        return [{k:num(k,v) for k,v in r.items()} for r in csv.DictReader(f)]
old=['41a897c89b8d','4fb59603d5b2','8c0ff4ea9233']
z=load(main.name); b=load('bench')
for item in z:
    if item['valid']<6:item['eyes']=np.nan
metrics='Yall C RG BG H F Fn FY FC FRG FBG FP95 HL HG eyes raw_Yall raw_H raw_F tail_Y tail_RG tail_BG tail_H'.split()
scenes=[(1,35,'indoor','neutral indoor background'),(36,43,'bamboo','bamboo forest'),(44,52,'islands','floating islands'),(53,74,'cabin','wooden cabin')]
def scene(i):return next(n for a,t,n,q in scenes if a<=i<=t)
def runs(indices):
    for _,g in groupby(enumerate(indices),lambda t:t[1]-t[0]):
        group=[x for _,x in g]
        yield (group[0]-1,group[-1])
def edges():
    outrows=[]
    for i,(a,x) in enumerate(zip(z,z[1:]),2):
        same=bool(x['static'] and x['static']==a['static'])
        adjacent=x['edge']==1 and scene(i)==scene(i-1)
        ratio=max(x['eyes']/a['eyes'],a['eyes']/x['eyes'])
        motion=max(x['side_motion'],a['side_motion'])
        suit=adjacent and a['valid']>=6 and x['valid']>=6
        def keep(border,move,scale):
            return suit and x['side_change']<=border and motion<=move and ratio<=scale
        outrows.append(dict(i=i,scene=scene(i),mode=x['mode'],prior=int(x['edge']),static=int(same),ratio=ratio,side=x['side_change'],motion=motion,
                        strict=int(same and keep(20,25,1.15)),relaxed=int(same and keep(25,45,1.25)),
                        geometry=int(keep(20,25,1.15)),RF=int(adjacent and x['mode']=='RF'),
                        **{k:x[k]-a[k] for k in metrics}))
    return outrows
e=edges()
def summarize():
    for a,t,n,term in scenes:
        for i in range(a,t+1):
            assert term in read(main/f'{i:04d}.attempt0.h3.request.json')['prompt'].lower(),i
    write('edges.csv',e)
    summaries=[]
    for tag in ['strict','geometry','relaxed','RF']:
        keep=[x for x in e if x[tag]]
        groups=list(runs([x['i'] for x in keep]))
        print(tag,groups)
        for k in metrics:
            v=np.array([x[k] for x in keep]);v=v[np.isfinite(v)]
            slopes=np.array([(z[t-1][k]-z[a-1][k])/(t-a) for a,t in groups])
            slopes=slopes[np.isfinite(slopes)]
            rng=np.random.default_rng(1312)
            boot=np.median(rng.choice(slopes,(20000,len(slopes))),axis=1)
            lo,hi=np.percentile(boot,[2.5,97.5])
            summaries.append(dict(set=tag,key=k,n=len(v),median=np.median(v),mean=v.mean(),up=sum(v>0),down=sum(v<0),
                groups=len(slopes),group_med=np.median(slopes),lo=lo,hi=hi))
    write('changes.csv',summaries)
    trend=[]
    def add(tag,series,coord='i'):
        for k in metrics:
            u=np.array([(x[coord],x[k]) for x in series if np.isfinite(x[k])])
            if len(u)<2:continue
            slope,intercept=np.polyfit(*u.T,1)
            trend.append(dict(group=tag,key=k,n=len(u),mean=u[:,1].mean(),slope=slope,first=u[0,1],last=u[-1,1]))
    add('all',z);add('first18',z[:18]);add('last18',z[-18:])
    add('drop_scene_start', [x for x in z if x['i'] not in [1,36,44,53]])
    add('linked', [x for x in z if x['edge']])
    for a,t,n,_ in scenes:add(n,z[a-1:t])
    for a,t in [(6,8),(37,39),(65,74),(59,62)]:add(f'{a}-{t}',z[a-1:t])
    for name in old:
        series=load(name)
        assert sum(x['portrait'] for x in series)==10 and sum(x['edge'] for x in series)==9
        for p in Path('runtime',name).glob('*request.json'):
            q=read(p)
            assert Path(q['refs'][0]).name=='einstein.png' and q['seed']==43 and q['steps']==4
            assert 'Fixed focal length and fixed framing' in q['prompt']
        add(name,series);add(name+'-odd',series[::2]);add(name+'-even',series[1::2])
    write('trends.csv',trend)
def paired():
    keys='Yall C RG BG H F Fn FY FC FP95 HL HG clip tail_Y tail_H tail_RG tail_BG wall dit decode'.split()
    pairs=[];stats=[]
    for case in sorted({x['case'] for x in b}-{'base'}):
        for base in ['base']+([] if case=='end' else ['end'])+({'vk10':['k10'],'vstack0':['stack0'],'vkref':['kref'],'k10':['low'],'all10':['k10'],'stack':['kref'],'kref':['k10']}.get(case,[])):
            v=[]
            for a in b:
                if a['case']!=case:continue
                u=next(r for r in b if r['case']==base and a['steps']==r['steps'] and a['j']==r['j'])
                diff={k:((a[k]/u[k]-1)*100 if k in ['H','F','Fn','HG','tail_H'] else a[k]-u[k]) for k in keys}
                pairs.append(dict(case=case,base=base,steps=a['steps'],trial=a['j'],**diff))
                v.append(diff)
            for k in keys:
                vec=np.array([x[k] for x in v])
                stats.append(dict(case=case,base=base,key=k,median=np.median(vec),mean=vec.mean(),min=vec.min(),max=vec.max(),down=sum(vec<0),n=len(vec)))
    write('pairs.csv',pairs);write('effects.csv',stats)
if __name__=='__main__':
    summarize()
    paired()
