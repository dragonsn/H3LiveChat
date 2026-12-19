"""Build compact reader tables and a plot of first-export measurements."""
from compare import *
names={'live':'线上','same':'同词视频起步','direct':'同词尾张量起步','ref':'加视频引用','post':'线上原片离线调色'}
def number(r,k):return float(r.get(k) or 'nan')
def compact():
    meta={r['label']:r for r in rows('settings.csv')}
    rec=[]
    for r in rows('segments.csv'):
        arm=r['arm'];n=int(r['step']);m=meta.get('I'+str(n+2) if arm=='live' else arm+str(n),{})
        d={'分支':names[arm],'编号':arm,'段':m.get('label','I'+str(n+2)),'新增序号':n,'起始秒':round(int(r['start'])/24,3),
           '结束秒_不含':round((int(r['end'])+1)/24,3),'帧数':r['frames'],'可用脸框帧':r['box_n'],'眼距合格帧':r['faces'],
           '测区完整帧':r['ok_n'],'完整且居中帧':r['center_n'],'完整且皮肤亮度低于160帧':r['dark']}
        for title,k in [('E100_pct','E100'),('全帧σ','sigma'),('全帧亮度','Y'),('框外E100_占全图pct','E_out'),
                        ('有框帧全图E100_pct','E100_when_box'),('框外自身强边率pct','out_rate'),
                        ('皮肤近白pct','ok_white240'),('鼻梁近白pct','ok_nose_white'),('额头近白pct','ok_fh_white'),
                        ('鼻部亮差P99_pct','ok_nose_p99'),('额头亮差P99_pct','ok_fh_p99'),('肤色R减B','ok_R_B'),('皮肤亮度','ok_skinY')]:
            v=number(r,k)
            d[title]=round(v,4) if np.isfinite(v) else ''
        d['重叠替换帧']=m.get('replace',22)
        d['渲染秒']=round(float(m['seconds']),2) if m.get('seconds') else ''
        rec.append(d)
    with (W/'逐段.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rec[0]));w.writeheader();w.writerows(rec)
def chart(arms):
    import matplotlib as mpl
    mpl.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import fontManager
    fontManager.addfont('C:/Windows/Fonts/msyh.ttc')
    mpl.rcParams.update({'font.family':'Microsoft YaHei','axes.unicode_minus':False,'font.size':11})
    fig,axs=plt.subplots(2,2,figsize=(13.2,7.6),dpi=135)
    fig.subplots_adjust(top=.80,bottom=.14,left=.07,right=.97,hspace=.41,wspace=.18)
    fig.patch.set_facecolor('#f6f8fb')
    colors={'live':'#B13E18','same':'#00766F','direct':'#4D59C2','ref':'#A83280'}
    metrics=[('E100','全图强边面积  (%)',0,35),('coverage','测区完整帧占比  (%)',0,100),('ok_skinY','皮肤平均亮度  (Y′)',0,255),('ok_nose_white','鼻梁近白面积  (%)',0,20)]
    secs=rows('seconds.csv')
    for ax,(key,title,lo,hi) in zip(axs.ravel(),metrics):
        for arm in arms:
            seq=[r for r in secs if r['arm']==arm and r['view']=='net' and int(r['t'])<42]
            vals=[]
            for r in seq:
                ratio=int(r['ok_n'])/int(r['frames'])
                v=100*ratio if key=='coverage' else number(r,key)
                vals.append(np.nan if key.startswith('ok_') and ratio<.5 else v)
            ax.plot(np.arange(len(vals))+.5,vals,label=names[arm],linewidth=1.8,color=colors[arm],marker='.',markersize=4,alpha=.92)
        ax.set_xlim(0,42);ax.set_ylim(-.025*hi,hi*1.04)
        ax.set_xticks([0,10,20,30,40],['0','10','20','30','40 秒'])
        ax.grid(axis='y',color='#e1e7ee')
        ax.set_axisbelow(True)
        for s in ax.spines.values():s.set_visible(False)
        ax.tick_params(length=0,colors='#465668',pad=6,labelsize=10)
        ax.set_title(title,loc='left',fontweight='bold',color='#192a41',pad=9)
    fig.text(.046,.93,'同一 I2 之后的 42 秒',fontsize=20,weight='bold',color='#192a41')
    fig.legend(*axs[0,0].get_legend_handles_labels(),ncol=4,frameon=False,loc='upper right',bbox_to_anchor=(.98,.982))
    fig.text(.046,.875,'各段首次导出的净新增帧，每秒取均值。皮肤与鼻梁测区完整的帧少于一半时，下排留空。',fontsize=11,color='#465668')
    fig.text(.046,.035,'强边按原始尺寸计算。人物离开画面或整体变暗都会降低读数，需结合右上图和视频判断。',color='#465668',fontsize=10)
    fig.savefig(W/'trends.png');plt.close(fig)
if __name__=='__main__':
    compact()
    chart(sys.argv[1:] or ['live','same','direct','ref'])
