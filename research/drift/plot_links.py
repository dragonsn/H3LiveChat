"""Plot only numeric evidence. Run after verify_links.py and summarize.py."""
from pathlib import Path
import csv
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.ticker import FormatStrFormatter
import numpy as np

d=Path(__file__).resolve().parent
def load(name):
    with (d/name).open(encoding='utf8') as f: return list(csv.DictReader(f))
strict={int(x['i']) for x in load('edges.csv') if x['strict']=='1'}
data=[x for x in load('verified_links.csv') if x['session']=='4f6711f07cdb' and int(x['i']) in strict]
assert len(data)==5
plt.rcParams.update({'font.family':FontProperties(fname=r'C:\Windows\Fonts\msyh.ttc').get_name(),
                     'font.size':10,'axes.unicode_minus':False,'text.color':'#172f48',
                     'xtick.color':'#334962','ytick.color':'#334962'})
fig,axes=plt.subplots(1,2,figsize=(10.8,4.55))
fig.subplots_adjust(top=.69,left=.085,right=.95,bottom=.16,wspace=.32)
fig.text(.032,.94,'同景接续的五个边界    /    首帧偏暗，末帧仍相对偏红',fontsize=16,weight='bold',va='top')
fig.text(.032,.84,'每条线以输入尾帧为零点。纵轴为原片相对输入的差值，标注为本段编号。三个位置不按时间比例排列。',color='#405568')
for ax,key,title,limits,ticks in zip(axes,['Y','RG'],['亮度变化   ΔY（8 位）','通道比变化   Δ(R/G)'],
                                    [(-2.6,1),(-.001,.025)], [[-2,-1,0,1],[0,.005,.01,.015,.02,.025]]):
    ax.set_title(title,loc='left',pad=11,fontsize=11,weight='bold')
    ax.set_xlim(-.11,2.32)
    ax.set_ylim(*limits)
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0,pad=6)
    ax.set_xticks([0,1,2],['上段末帧','本段首帧','本段末帧'])
    ax.set_yticks(ticks)
    if key=='RG': ax.yaxis.set_major_formatter(FormatStrFormatter('%.3f'))
    ax.grid(axis='y',lw=.65,color='#dce4ea')
    ax.axhline(0,c='#8c9dad',lw=1.1)
    for r,col in zip(data,['#235d97','#5f94ce','#008474','#c03c16','#e18b24']):
        i=int(r['i'])
        y=[0,float(r['cut_'+key]),float(r['total_'+key])]
        ax.plot([0,1,2],y,'o-',color=col,ms=4,lw=1.6)
        shift=({7:-4,8:4} if key=='Y' else {7:4,8:-5}).get(i,0)
        ax.annotate(f'{i:02d}',(2,y[-1]),xytext=(7,shift),textcoords='offset points',color=col,weight='bold',va='center')
fig.savefig(d/'boundary.png',dpi=140)
