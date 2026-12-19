"""Refresh the report's measured section from the final CSV."""
import csv
from pathlib import Path
D=Path(__file__).resolve().parent
def read(file):
    with (D/file).open() as f:return list(csv.DictReader(f))
data={r['tag']:r for r in read('summary.csv')}
estimated={(r['tag'],r['decoder']):r for r in read('scenarios.csv')}
out=[]
def add(text=''):out.append(text)
def section(title,names):
    add('#### '+title)
    add()
    add('| 四段成片 | fps | Spark 行门槛 | 解码 | 循环 | 渲染 | DiT | decode | 暗 / 有效 | 总帧 | E100 % | 近白 % | 鼻差 % | 余弦 |')
    add('|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|')
    for k in names:
        r=data[k]
        fps=round(float(r['fps']),2)
        t=[f'[{k}](video/{k}.mp4)',f'{fps:g}',r['spark'] if r['spark']!='0' else '关',r['decoder']]
        t+=[f'{float(r[x]):.3f}' for x in ('loop','wall','dit','decode')]
        t+=[r['dark']+' / '+r['detected'],r['total']]
        t+=[f'{float(r[x]):.2f}' for x in ('e100','white','nose')]
        t+=[f'{float(r["cos"]):.3f}']
        add('| '+' | '.join(t)+' |')
    add()
keys='q24 q20 q16 q14 s24 s20 s16 s14 a20 a16 a14'.split()
assert len(data)==3*len(keys)
section('18 GB 常驻队列，逐组 4/4 段后端均能赶上各自片长',keys)
add('<details>')
add('<summary>展开 6 GB 相同预算的 22 组实测和视频，包括 24 fps 单开 INT4</summary>')
add()
section('6 GB 隔离服务，同一配置上下两行为 INT8 和 INT4',[p+k for k in keys for p in ('l','i')])
add('</details>')
add()
add('#### INT4 如果改为常驻，预计能否赶上')
add()
add('下表把 6 GB 解码差值加到对应的 18 GB 后端实测均值。最后两列再叠加历史开销。仅用于筛选复测对象。')
add()
add('| 隔离成片 | fps | Spark | 配对节省（秒） | 后端估算（秒） | 中位需求（秒） | 及时供片 |')
add('|---|---:|---:|---:|---:|---:|---:|')
for k in keys:
    r=data['i'+k]
    e=estimated[k,'4']
    add(f"| [i{k}](video/i{k}.mp4) | {float(r['fps']):.4g} | {r['spark'] if r['spark']!='0' else '关'} | {-float(e['decode_delta']):.3f} | {float(e['backend']):.3f} | {float(e['median_demand']):.3f} | {e['demand_below_play']}/12 |")
path=D/'REPORT.md'
old=path.read_text('utf8')
a,b='<!-- matrix -->','<!-- end matrix -->'
head=old.split(a)[0]
tail=old.split(b if b in old else a)[1]
path.write_text(head+a+'\n'+'\n'.join(out)+'\n'+b+tail,'utf8')
