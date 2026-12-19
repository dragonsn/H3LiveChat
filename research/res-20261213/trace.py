"""Static plot of measured WDDM and NVML counters for two matched natural jobs."""
import csv,datetime as dt
from pathlib import Path
base=Path(__file__).resolve().parent
def read(name):
    with (base/name).open() as f:return list(csv.DictReader(f))
g=[r for r in read('passive.csv') if r['render'] in ('707','715')]
assert len(g)==2
board=read('board_active.csv');proc=read('wddm.csv')
ink='#132f40';slate='#476375';aqua='#007c74';orange='#ad4a17';grid='#d3dee4'
data=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1080 476" width="1080" height="476" role="img" aria-label="两段有声作业的整卡和进程显存采样曲线">',
      '<rect width="1080" height="476" fill="#fafcfd"/>','<g font-family="Microsoft YaHei, Noto Sans CJK SC, sans-serif">']
def label(x,y,v,s=16,c=slate,w=400,align='start'):
    data.append(f'<text x="{x}" y="{y}" font-size="{s}" font-weight="{w}" fill="{c}" text-anchor="{align}">{v}</text>')
def line(x,y,x2,y2,c=grid,w=1):
    data.append(f'<path d="M{x} {y}L{x2} {y2}" stroke="{c}" stroke-width="{w}"/>')
label(38,42,'同一参考图模式下的两次显存采样',26,ink,700)
label(38,73,'320 × 512   /   124 帧   /   4 步   /   euler_ancestral   /   dense',16)
line(625,37,654,37,aqua,4);label(665,43,'整卡 NVML · 约 50 ms')
line(625,67,654,67,orange,4);label(665,73,'Tela 进程专用显存 · 约 100 ms')
for k,r in enumerate(g):
    start=dt.datetime.fromisoformat(r['start']).timestamp()
    end=dt.datetime.fromisoformat(r['end']).timestamp()
    x=98+518*k
    label(x,119,f"作业 {r['render']}    ·    {r['start'][11:19]}    ·    Tela {float(r['wall_s']):.3f} s",17,ink,600)
    def yy(value):return 357-((value-11500)/5500)*210
    for v in [12000,13000,14000,15000,16000,17000]:
        y=yy(v);line(x,y,x+420,y);label(x-10,y+5,f'{v:,}',13,slate,400,'end')
    for t in range(6):
        X=x+84*t;line(X,357,X,362);label(X,383,str(t)+' s',13,slate,400,'middle')
    line(x,357,x+420,357)
    for samples,col,scale,color in [(board,'used_MiB',1,aqua),(proc,'dedicated_B',2**20,orange)]:
        series=[(float(p['epoch'])-start,float(p[col])/scale) for p in samples if start<=float(p['epoch'])<=end]
        pts=' '.join(f'{x+t*84:.1f},{yy(v):.1f}' for t,v in series)
        data.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="3.3" stroke-linejoin="round"/>')
        label(x+420,yy(max(v for t,v in series))-9,f'{max(v for t,v in series):,.0f}',14,color,700,'end')
label(38,423,'纵轴为 MiB，横轴从 H3 发起本次 HTTP 调用起算。每条曲线标出其采样最大值。',16,ink)
label(38,451,'两类采样包含不同的系统开销，不能相加。曲线连接相邻读数，无法显示采样间隙内的瞬态。',15)
data.append('</g></svg>')
(base/'trace.svg').write_text('\n'.join(data),encoding='utf8')
