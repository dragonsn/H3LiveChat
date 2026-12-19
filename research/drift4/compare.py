"""Compare exported shots without counting repeated guide frames."""
from charts import *
from score_sato import video,readframes,mae,base
from colour import cv_frames
import measure as m
def change(file,drop):
    v=readframes(file)[drop:]
    return [round(np.mean([mae(a,b) for a,b in zip(v,v[j:])]),3) for j in (1,24)]
def summarize():
    results=[]
    for key in ['early7','fix','v','ref']:
        if key=='early7':
            seq=[dict(n=int(t['n']),label=key+t['n'],raw=124,drop=22,net=102) for t in rows('early7/summary.csv') if t['window']=='all']
        else:
            seq=rows('sato/'+key+'.seams.csv')
        for t in seq:
            label=t['label']
            n=int(label[len(key):])
            if key=='early7':
                p=HERE/key/f'{n}.raw.mp4'
                x=next(v for v in rows('early7/summary.csv') if int(v['n'])==n and v['window']=='new')
                effective=int(x['detected'])
            else:
                p=video(label,'raw')
                x=next(v for v in rows('sato/'+key+'.valid.csv') if int(v['n'])==n and v['kind']=='raw')
                effective=int(x['new_valid'])
            m1,m24=change(p,int(t['drop']))
            results.append(dict(key=key,n=n,new_frames=t['net'],motion1=m1,motion24=m24,effective=effective))
    m.write(HERE/'motion.csv',results)
def report():
    root=HERE/'sato'
    keys=['v','fix','ref']
    common=min(len(rows(f'sato/{k}.seams.csv')) for k in keys)
    stats=[]
    for key in keys:
        colors=rows(f'sato/{key}.colour.csv')
        first=cv_frames(base/'input/I1.mp4',0,80)
        for i,t in enumerate(colors,2):
            label=t['label']
            assert label==key+str(i)
            graph=read(root/f'{label}.api.json')
            assert graph['328']['inputs']['prompt']==request(1)['prompt']+(' <Video 1>' if key=='ref' else '')
            assert graph['343']['inputs']['seed']==43
            assert graph['328']['inputs']['context_length']==22
            h=read(root/f'{label}.history.json')
            assert h['status']['status_str']=='success'
            assert not (h['live_before']['jobs_queued'] or h['live_before']['jobs_in_progress'])
            # Always reference I1 for incremental (single-shot) scoring.
            head=cv_frames(video(label,'join'),0,80)
            t['first80_mae']=mae(head,first)
            t['first80_full_y_shift']=(head.mean((0,1,2))-first.mean((0,1,2)))@np.array([.114,.587,.299])
            path=root/'parts'/f'{label}.colour.csv'
            if path.exists():m.write(path,[t])
        m.write(root/f'{key}.colour.csv',colors)
        motion=[r for r in rows('motion.csv') if r['key']==key][:common]
        seg=rows(f'sato/{key}.seams.csv')[:common]
        for kind in ['raw','join']:
            group=[r for r in rows(f'sato/{key}.valid.csv') if r['kind']==kind][:common]
            assert len(group)==len(motion)==common
            def avg(col):return np.nansum(line(group,col)*line(group,'usable'))/line(group,'usable').sum()
            t=dict(key=key,kind=kind,until=common+1,total=sum(int(r['total']) for r in group),
                good=sum(int(r['usable']) for r in group),new=sum(int(r['new_valid']) for r in group),
                dark=sum(int(r['dark']) for r in group),joint=sum(int(r['joint']) for r in group),
                y=avg('Y'),white=avg('white'),nose=avg('nose'),mean_segment_cos1=np.nanmean(line(group,'cos1')),
                direct=line(seg,'seam_direct').mean(),seam=line(seg,'seam_actual').mean(),
                seconds=line(seg,'seconds').mean(),raw_change24=line(motion,'motion24').mean())
            stats.append(t)
    m.write(root/'common.csv',stats)
    if common>1:
        strip([video(k+str(common+1),'join') for k in keys],
            [int(r['cut'])+90 for r in rows('sato/fix.seams.csv')[:common]],'sato/together.jpg',144)
    strip([video('fix'+str(n),'raw') for n in [2,4,6,7,8,9,10]],[0,30,60,90,123],'sato/chain.jpg',126)
    strip([video(n+'7','raw') for n in ('short','same','dual')],[0,30,60,90,123],'sato/i6.jpg',150)
def show():
    fig,(a,b)=plt.subplots(2,1,figsize=(11.2,6.5),sharex=True,gridspec_kw={'height_ratios':[1.3,1]})
    fig.subplots_adjust(left=.08,right=.96,bottom=.1,top=.82,hspace=.17)
    fig.text(.04,.93,'同一 I1 起步，原始续段与拼接成片分开看',fontsize=17,weight='bold')
    fig.text(.04,.866,'上图为末 24 帧平均亮度，实线为原始续段，虚线为当次拼接输出。末秒有缺帧就断开。',fontsize=10)
    for j,(key,caption,col) in enumerate([('v','原样加载器','#718297'),('fix','LoRA 生效','#cb493d'),('ref','LoRA 生效并引用视频','#008975')]):
        seq=rows('sato/'+key+'.valid.csv')
        raw=[x for x in seq if x['kind']=='raw']
        for kind in ['raw','join']:
            group=[x for x in seq if x['kind']==kind]
            y=[float(x['endY']) if int(x['last_n'])==24 else np.nan for x in group]
            a.plot(line(group,'n'),y,ls='-' if kind=='raw' else '--',marker='o' if kind=='raw' else 's',markersize=4.5,color=col,lw=1.9)
        b.bar(line(raw,'n')+.24*(j-1),line(raw,'usable'),width=.21,color=col,label=caption)
        for t in raw:
            if int(t['usable'])==0:b.text(int(t['n'])+.24*(j-1),3,'0',ha='center',color=col,fontsize=9)
    for ax in a,b:
        ax.grid(axis='y',color='#e2e8ef',lw=.8);ax.set_axisbelow(True);ax.tick_params(length=0,pad=7)
    a.set(ylim=(min(125,a.get_ylim()[0]-3),245),ylabel='皮肤亮度 Y')
    a.axhline(160,color='#ae7e79',ls=':',lw=.9)
    b.set(ylim=(0,145),yticks=[0,31,62,93,124],ylabel='可靠帧数 / 124')
    b.set_xticks(range(2,11),[f'B{i}' for i in range(2,11)])
    fig.legend(loc='upper right',bbox_to_anchor=(.987,.977),frameon=False,ncol=3,columnspacing=1.3,handlelength=1.4)
    fig.savefig(HERE/'sato/compare.png',dpi=124)
if __name__=='__main__':
    show();summarize();report()

