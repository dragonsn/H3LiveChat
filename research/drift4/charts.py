"""Plot measured numbers only. Use ffmpeg for literal frame samples."""
from bench import *
import csv,subprocess
import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt,font_manager as fm
from scipy.ndimage import median_filter
font='C:/Windows/Fonts/msyh.ttc'
fm.fontManager.addfont(font)
plt.rcParams.update({'font.family':fm.FontProperties(fname=font).get_name(),'font.size':11,'axes.unicode_minus':False,
    'axes.spines.top':False,'axes.spines.right':False,'axes.spines.left':False,'axes.spines.bottom':False,
    'text.color':'#17334c','xtick.color':'#4a6075','ytick.color':'#4a6075','axes.labelcolor':'#17334c'})
def rows(p):return list(csv.DictReader((HERE/p).open()))
def line(r,key):return np.array([float(x[key]) if x[key] else np.nan for x in r])
def main():
    fig,axes=plt.subplots(3,1,figsize=(11,6.9),sharex=True)
    fig.subplots_adjust(left=.10,top=.835,right=.97,hspace=.18,bottom=.10)
    for i,(key,title,ylim) in enumerate([('skin_y','皮肤亮度 Y',(118,250)),('white','近白面积 %',(-2,63)),('nose_p99','鼻部亮差 %',(6,52))]):
        ax=axes[i]
        ax.grid(axis='y',color='#e2e8ef',lw=.8)
        for n in [124,248,372]:ax.axvline(n,color='#92a4b7',linestyle='--',lw=1)
        for k,col in [(17,'#8b73b7'),(12,'#eba337'),(4,'#5995c5'),(7,'#008877'),(2,'#ca443b')]:
            r=rows('p'+str(k)+'/frames.csv')
            ax.plot((line(r,'n')-7)*124+line(r,'f'),median_filter(line(r,key),5),label=str(k)+' 步',color=col,lw=1.8 if k in (2,7) else 1.15)
        ax.set_ylabel(title)
        ax.set(ylim=ylim,xlim=(0,495))
        ax.tick_params(length=0,pad=7)
        if not i:ax.axhline(160,color='#ca443b',lw=.9,alpha=.7,ls=':')
    axes[-1].set_xticks([62,186,310,434],['I7','I8','I9','I10'])
    fig.text(.04,.934,'同一 I6 末尾分叉后，只有 2 步链进入持续暗脸',fontsize=17,weight='bold')
    fig.text(.04,.877,'固定 seed 43，每段 124 帧，保留重叠区。曲线用 5 帧中值平滑，统计取原值。',fontsize=10)
    handles,labels=axes[0].get_legend_handles_labels()
    fig.legend(handles[::-1],labels[::-1],loc='upper right',bbox_to_anchor=(.985,.978),frameon=False,ncol=5,columnspacing=1.3,handlelength=1.4)
    fig.savefig(HERE/'length.png',dpi=150)
def strip(inputs,indices,name,scale=160):
    args=['ffmpeg','-v','error','-y']
    for f in inputs:args+=['-i',str(f)]
    rule='+'.join('eq(n,'+str(k)+')' for k in indices)
    vf=';'.join(f"[{i}:v]select='{rule}',scale={scale}:-2:flags=lanczos,tile={len(indices)}x1:padding=2:color=white[x{i}]" for i in range(len(inputs)))
    vf+=';'+''.join(f'[x{i}]' for i in range(len(inputs)))+'vstack='+str(len(inputs))
    subprocess.run(args+['-filter_complex',vf,'-frames:v','1','-q:v','2',str(HERE/name)],check=True)
if __name__=='__main__':
    main()
    strip([HERE/f'p{k}/7.raw.mp4' for k in (2,4,7,12,17)],[0,13,22,60,92,123],'length.jpg',148)
    strip([HERE/f'{g}/7.raw.mp4' for g in ('p2','nobloom','light','neutral')],[0,32,64,96,123],'prompt.jpg',156)

