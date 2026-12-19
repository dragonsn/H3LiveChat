from audit import *
def rows(name):return list(csv.DictReader((D/(name+'.csv')).open(encoding='utf8')))
def v(rs,k):return np.array([float(r[k]) for r in rs])
def group(r):
    if r['block']=='e08-0006':return 'post6'
    return r['block'][:3]
def stats():
    z=[];nodes=rows('chain')
    assert len(set(r['id'] for r in nodes))==len(nodes)==76
    assert all(a['id']==b['src'] for a,b in zip(nodes,nodes[1:]))
    assert all(r['raw_max' if r['n']=='0' else 'pub_max']=='0' for r in nodes)
    for g in ['ffa','e08','post6','all','example']:
        def valid(r):
            if r['n']=='0':return False
            if g=='example':return r['block']=='e08-0004' and int(r['n'])>1
            return g=='all' or group(r)==g
        def record(stage,k,x):
            assert np.isfinite(x).all()
            z.append(dict(group=g,stage=stage,key=k,count=len(x),positive=int((x>0).sum()),negative=int((x<0).sum()),median=np.median(x),total=x.sum(),minimum=x.min(),maximum=x.max()))
        rs=[r for r in rows('ends') if valid(r)]
        for k in 'C Y S E100 H S2 S_C RG R250 R255 Y250 D10 nearY nearR nearAny'.split():
            x=np.array([v([r for r in rs if r['pos']==p],k) for p in ('input','raw0','raw123','pub123')])
            for name,d in zip(['join','inside','publish','net'],[*np.diff(x,axis=0),x[3]-x[0]]):record(name,k,d)
        for name,col,metrics in [('paired','phase','peak norm width O halo halo12 step'),('controls','test','C Y S E100 H_pct RG R250 peak norm width O halo mae')]:
            rs=[r for r in rows(name) if valid(r)]
            for phase in dict.fromkeys(r[col] for r in rs):
                for k in metrics.split():record(name+'_'+phase,k,v([r for r in rs if r[col]==phase],k))
    save('summary.csv',z)
    m=rows('matched');out=[]
    for arm in ['spark','end','low','k10','dec4']:
        a=[r for r in m if r['arm']==arm];b=[r for r in m if r['arm']=='base']
        assert [(x['n'],x['j']) for x in a]==[(x['n'],x['j']) for x in b]
        for r,p in zip(a,b):
            out.append(dict(arm=arm,n=r['n'],j=r['j'],**{k:float(r[k])-float(p[k]) for k in ['C','S','E100','R250','Y250']},H_pct=100*(float(r['H'])/float(p['H'])-1)))
    save('matched_delta.csv',out)
def chart():
    import matplotlib as mpl
    mpl.use('Agg')
    import matplotlib.pyplot as pl
    pl.rcParams.update({'font.family':'Microsoft YaHei','font.size':10,'axes.spines.top':False,'axes.spines.right':False,'axes.edgecolor':'#c2ccd7','text.color':'#172d48','axes.labelcolor':'#42536a','xtick.color':'#42536a','ytick.color':'#42536a','axes.unicode_minus':False})
    blue,teal,red='#25589a','#008574','#c14b28'
    def example(name,pos):
        return [r for r in rows(name) if r['block']=='e08-0004' and r['n']!='0' and r['pos']==pos]
    pub=example('ends','pub123')
    fig,axs=pl.subplots(2,2,figsize=(11.8,6.7),layout='constrained')
    for ax,title in zip(axs.flat,['同一提示词下，尾帧高频持续上升','强边比例上升，灰度接近 255 的面积下降','图像右侧脸旁的暗带加宽','发布时的亮峰在下一段首帧回落']):
        ax.set_title(title,loc='left',pad=12,fontweight='bold',fontsize=12)
        ax.grid(axis='y',color='#dfe6ee',linewidth=.7);ax.set_axisbelow(True)
    a,b,c,d=axs.flat
    for pos,l,col in [('raw0','原片首帧',blue),('raw123','原片尾帧',red),('pub123','发布尾帧',teal)]:
        a.plot(range(1,8),v(example('ends',pos),'H'),'-o',ms=4,label=l,color=col)
    a.set(ylabel='高频残差均方 H',xlabel='第 4 段对白后的待机序号')
    for k,l,col in [('R250','R ≥ 250',red),('E100','强边 E100',blue),('Y250','Y ≥ 250',teal)]:
        b.plot(range(1,8),v(pub,k),'-o',ms=4,label=l,color=col)
    b.set(ylabel='全帧占比（%）',xlabel='待机序号')
    for ax in [a,b]:ax.legend(frameon=False,fontsize=9,loc='upper left',ncol=1)
    for ax,lo,hi,vals in [(c,236,282,[('1','pub123','待机 1',blue),('7','pub123','待机 7',red)]),(d,264,278,[('5','raw123','待机 5 原片尾帧',blue),('5','pub123','发布尾帧',red),('6','raw0','待机 6 原片首帧',teal)])]:
        for n,pos,l,col in vals:
            r=next(r for r in example('scan310',pos) if r['n']==n)
            x=np.arange(lo,hi+1);ax.plot(x,[float(r[f'x{i}']) for i in x],'-o',color=col,label=l,ms=3)
        ax.set(xlabel='横坐标 x（像素，y = 310）',ylabel='灰度码值 Y',ylim=(-5,255))
        ax.legend(frameon=False,fontsize=9,loc='upper left' if ax is d else 'lower right')
    fig.savefig(D/'evidence.png',dpi=135)
if __name__=='__main__':stats();chart()
