"""Compare a common native time range. Never draw a face curve through missing data."""
import csv
from pathlib import Path
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager
import numpy as np

root = Path(__file__).resolve().parent
font_manager.fontManager.addfont('C:/Windows/Fonts/msyh.ttc')
mpl.rcParams.update({'font.family':font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name(),
                     'axes.unicode_minus':False, 'font.size':10, 'text.color':'#14283F',
                     'axes.titlecolor':'#14283F','xtick.color':'#4E667E','ytick.color':'#4E667E'})
names = {'live':('线上','#C55818'), 'ref8':('原 ref','#738297'),
         'lock':('A · 末尾加锁','#007F79'),'lockB':('B · 开头加锁','#7152B0')}
with (root/'timeline.csv').open() as fp:
    data = [r for r in csv.DictReader(fp) if r['view']=='net' and int(r['index'])<1020]
fig = plt.figure(figsize=(12,7.4),dpi=155)
gs = fig.add_gridspec(3,2,height_ratios=[.83,1,1],hspace=.66,wspace=.21,
                      left=.097,right=.935,top=.88,bottom=.112)
fig.text(.04,.953,'同一 I2 续写   /   有效脸与画质变化',size=17,weight='bold')
fig.text(.935,.955,'首次导出新增帧    ·    24 fps    ·    42.5 秒',ha='right',color='#546981')
ax = fig.add_subplot(gs[0,:])
axes = [fig.add_subplot(gs[q//2+1,q%2]) for q in range(4)]
keys = [('eye_x','眼中点横坐标（像素）'),('skinY','皮肤亮度 Y′'),
        ('E100','强边 E100（%）'),('nose_white','鼻梁近白（%）')]
for n,(k,(label,color)) in enumerate(names.items()):
    rows = [r for r in data if r['arm']==k]
    assert len(rows)==1020,k
    mask = np.array([int(a['ok']) for a in rows])
    edges = np.flatnonzero(np.diff(np.r_[0,mask,0])).reshape(-1,2)
    ax.barh(n,42.5,height=.55,color='#ECF0F4')
    for start,end in edges:ax.barh(n,(end-start)/24,left=start/24,height=.55,color=color)
    ax.text(43,n,str(mask.sum()),color=color,va='center',weight='bold')
    ax.text(-.42,n,label,color=color,va='center',ha='right')
    for i,(key,title) in enumerate(keys):
        xs,ys = [],[]
        for j in range(0,len(rows),12):
            vals = [float(f[key]) for f in rows[j:j+12] if f[key]]
            xs.append(j/24+.25)
            ys.append(np.mean(vals) if len(vals)>=6 else np.nan)
        axes[i].plot(xs,ys,lw=1.85,color=color,ls='--' if k=='ref8' else '-',alpha=.94)
        axes[i].set_title(title,loc='left',fontsize=11,pad=8)
ax.set_title('有效脸帧分布',loc='left',fontsize=12)
ax.text(43,-.86,'帧数',size=9,color='#546981')
ax.set_yticks([])
ax.invert_yaxis()
axes[0].axhline(160,color='#8098B0',lw=1,ls=':',zorder=0)
axes[0].set_ylim(min(30,axes[0].get_ylim()[0]),max(190,axes[0].get_ylim()[1]))
for a in [ax]+axes:
    a.set_xlim(0,42.5)
    a.set_xticks([0,8.5,17,25.5,34,42.5])
    a.set_xticklabels(['0','8.5','17','25.5','34','42.5 秒'])
    a.grid(axis='x' if a is ax else 'both',c='#E6EBF0',lw=.75)
    a.set_axisbelow(True)
    a.tick_params(length=0,pad=5,labelsize=9)
    for s in a.spines.values():s.set_visible(False)
fig.text(.04,.023,'色条按帧显示测区完整的时段。曲线取半秒均值，面部有效帧不足一半时断开。强边统计整幅画面，人物出画后仍有读数。',size=9,color='#546981')
fig.savefig(root/'trends.png')
