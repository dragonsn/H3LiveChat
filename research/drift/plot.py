"""Numeric charts only. Use Microsoft YaHei for Chinese labels."""
from summarize import *
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator
from matplotlib.lines import Line2D
from matplotlib import font_manager
font=font_manager.FontProperties(fname=r'C:\Windows\Fonts\msyh.ttc').get_name()
plt.rcParams.update({'font.family':font,'font.size':10,'axes.spines.top':False,'axes.spines.right':False,
 'axes.spines.left':False,'axes.spines.bottom':False,'axes.unicode_minus':False,'xtick.major.size':0,
 'ytick.major.size':0,'axes.labelcolor':'#334962','xtick.color':'#435269','ytick.color':'#435269',
 'text.color':'#192f43','axes.titlecolor':'#192f43'})
blue='#205897';teal='#008474';red='#c64d28';gray='#8c9dad';ink='#192f43'
def title(fig,s,sub):
    fig.text(.036,.965,s,weight='bold',fontsize=17,va='top')
    fig.text(.036,.918,sub,fontsize=10.5,color='#44566b',va='top')
def save(fig,name):
    fig.savefig(out/(name+'.png'),dpi=150,facecolor='white')
    plt.close(fig)
def decor(ax):
    ax.set_axisbelow(True)
    ax.grid(axis='y',lw=.65,color='#dce4ea')
    ax.yaxis.set_major_locator(MaxNLocator(nbins=4,min_n_ticks=3))
def full():
    fig,ax=plt.subplots(7,1,figsize=(12,10.8),sharex=True)
    fig.subplots_adjust(left=.16,right=.97,top=.823,bottom=.067,hspace=.22)
    title(fig,'74 段对白  /  画面在变化，接续条件也在变化','曲线为发布视频。竖线为无图重建，绿色粗线为严格同景接续，断点为脸部样本不足。底色按提示词中的环境分区。')
    xx=np.arange(1,75)
    for j,(a,t,n,_) in enumerate(scenes):
        for p in ax:
            p.axvspan(a-.5,t+.5,color=['#f0f5fa','#faf5ec'][j%2],lw=0,zorder=-5)
        ax[0].text((a+t)/2,1.2,['室内 1–35','竹林 36–43','浮岛 44–52','木屋 53–74'][j],transform=ax[0].get_xaxis_transform(),ha='center',fontsize=10)
    for p,ks,label in zip(ax,[['Yall'],['C'],['RG','BG'],['H'],['eyes'],['F'],['HG']],
        ['全帧亮度 Y','对比度 σ','R/G  与  B/G','高频能量 H','眼距 / 像素','脸部清晰度 F','高光梯度 HG']):
        decor(p)
        for x in z:
            if x['mode']=='none':p.axvline(x['i'],lw=.8,c='#c1b5a5',ls='--')
        for k in ks:
            values=[x[k] for x in z]
            p.plot(xx,values,'o-',lw=1.3,ms=2.8,c=red if k=='RG' else blue)
            for a,t in runs([x['i'] for x in e if x['strict']]):
                p.plot(xx[a-1:t],values[a-1:t],'o-',lw=2.3,c=teal,ms=4.4)
        p.set_ylabel(label,rotation=0,ha='right',va='center',labelpad=16)
        if len(ks)>1:
            p.text(-.11,.12,'R/G',c=red,transform=p.transAxes);p.text(-.068,.12,'B/G',c=blue,transform=p.transAxes)
    ax[-1].set_xlim(.5,74.5);ax[-1].set_xticks([1]+list(range(5,71,5))+[74]);ax[-1].set_xlabel('原始段号')
    save(fig,'timeline')
def closeup():
    fig,axes=plt.subplots(4,2,figsize=(11.8,9.6))
    fig.subplots_adjust(left=.075,right=.968,top=.82,bottom=.075,hspace=.56,wspace=.21)
    title(fig,'同场景短链  /  三组的 R/G 都在上升','每组以自己的首段为零点。色比用绝对差，其余为相对变化。每条线只连接实际相邻段，不跨组拼接。')
    for ax,k,label in zip(axes.flat,['Yall','C','RG','BG','H','F','FC','HG'],
                     ['亮度 Y','对比度 σ','红绿比 R/G','蓝绿比 B/G','高频能量 H','脸部清晰度 F','脸部对比度 FC','脸部高光梯度 HG']):
        decor(ax)
        ax.axhline(0,color=gray,lw=.9)
        ratio=k in ['RG','BG']
        for (a,t),color,m in zip(runs([x['i'] for x in e if x['strict']]),[blue,red,teal],['o','D','s']):
            y=np.array([x[k] for x in z[a-1:t]])
            ax.plot(range(len(y)),y-y[0] if ratio else (y/y[0]-1)*100,c=color,marker=m,label=f'{a}–{t} 段',lw=2,ms=5)
        ax.set_title(label+('  /  Δ' if ratio else '  /  %'),loc='left',fontsize=11)
        ax.set_xticks([0,1,2],['起点','+1 段','+2 段']);ax.set_xlim(-.08,2.08)
    fig.legend(*axes[0,0].get_legend_handles_labels(),loc='upper right',bbox_to_anchor=(.98,.886),ncol=3,frameon=False)
    save(fig,'strict')
def effect():
    fig,axes=plt.subplots(1,3,figsize=(12,6.8),sharey=True)
    fig.subplots_adjust(left=.193,right=.96,top=.73,bottom=.105,wspace=.13)
    fig.text(.04,.95,'同图、同词、同种子  /  单段相对 INT8 dense 的变化',fontsize=16,weight='bold',va='top')
    fig.text(.04,.879,'每行 4 个配对。圆点为 3 步，三角为 4 步，竖杠为中位数。负值代表指标下降。首行只重复基线，显示同配置波动。',fontsize=10.5)
    import csv
    pairs=[r for r in csv.DictReader((out/'pairs.csv').open()) if r['base']=='base']
    cases=['end','dec4','reuse','ref','spark','low','k10','vk10','vstack0']
    labels=['基线复跑','仅 INT4 解码','仅 step reuse','仅 ref-cache','Spark 12288 / 20%','Spark 4096 / 20%','Spark 4096 / 10%','INT4 + 4096 / 10%','最快组合']
    for ax,k,s in zip(axes,['H','F','HG'],['全帧高频能量 H','脸部清晰度 F','脸部高光梯度 HG']):
        ax.axvline(0,c=gray,lw=1.1)
        for j,case in enumerate(cases):
            if j%2==0:ax.axhspan(j-.5,j+.5,color='#f1f5f8',zorder=-2)
            vals=np.array([float(r[k]) for r in pairs if r['case']==case])
            ax.hlines(j,min(vals),max(vals),lw=1.3,color='#9facb9')
            for idx,v in enumerate(vals):
                ax.scatter(v,j+[-.12,.12,-.12,.12][idx],s=30,color=blue if idx<2 else red,marker='o' if idx<2 else '^',zorder=2)
            ax.plot(np.median(vals),j,'|',ms=16,mew=2.5,c=ink)
        ax.set_title(s,fontsize=11,pad=10)
        ax.set_yticks(range(len(labels)),labels)
        ax.set_ylim(len(labels)-.5,-.5);ax.set_xlabel('配对变化 / %');ax.tick_params(pad=6)
    save(fig,'switches')
def history():
    fig,axes=plt.subplots(2,3,figsize=(12,6.6))
    fig.subplots_adjust(left=.075,right=.972,top=.742,bottom=.088,hspace=.49,wspace=.29)
    fig.text(.04,.95,'固定肖像 + 尾帧  /  三条历史链均逐步变亮、R/G 上升',fontsize=16,weight='bold',va='top')
    fig.text(.04,.875,'横轴为各链段号。三次使用同一套台词和种子，奇数段 124 帧，偶数段 226 帧。仅观察方向，勿与竖屏主样本直接比较。',fontsize=10)
    for ax,k,s in zip(axes.flat,['Yall','RG','BG','C','F','HG'],['亮度 Y','红绿比 R/G','蓝绿比 B/G','对比度 σ','脸部清晰度 F','脸部高光梯度 HG']):
        decor(ax)
        for name,col in zip(old,[blue,teal,red]):
            ax.plot(range(1,11),[x[k] for x in load(name)],'o-',ms=4,c=col,label=name)
        ax.set_title(s,fontsize=11,loc='left')
        ax.set_xticks(range(1,11))
    fig.legend(*axes[0,0].get_legend_handles_labels(),loc='upper right',bbox_to_anchor=(.98,.843),ncol=3,frameon=False)
    save(fig,'fixed')
if __name__=='__main__':
    full();closeup();effect();history()
