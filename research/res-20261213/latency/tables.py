"""Build the numeric tables from fresh data, with per-run links."""
import summarize as sm
import statistics as st
from pathlib import Path
from collections import defaultdict
D=sm.D
raw=sm.raw();g=defaultdict(list)
for r in raw:g[r['id']].append(r)
quality=sm.load(D/'qa.json')
def fetch(c,n,mode='warm'):
    a=g[f'{c}-{n}']
    return dict(warm=a[1:3],cold=a[:1],repeat=a[3:5],disk=a[5:6])[mode]
def group(cases,n,mode='warm'):return [r for c in cases.split() for r in fetch(c,n,mode)]
def p(rr,k='wall_s'):return st.median(x[k] for x in rr)
def m(rr):return str(round(max(r['peak_dedicated_MiB'] for r in rr)))+'/'+str(max(r['peak_board_MiB'] for r in rr))
def sec(rr):return f'{p(rr):.3f}'
def delta(rr,base):return f'{p(rr)-base:+.3f}'.replace('-0.000','0.000')
def links(rr,short=False):
    a=defaultdict(list)
    for r in rr:a[r['id']].append(str(r['perf_line']))
    return ' '.join(f'[{k} L{"/".join(v)}](latency/{k}/server.log#L{v[0]})' for k,v in a.items())
def evidence(r):
    return f"[{r['id']} L{r['evidence']}](latency/{r['id']}/server.log#L{r['evidence'].split(',')[0]})"
given={3:3.744,4:4.307}
def table(h):
    return ['| '+' | '.join(h.split('/'))+' |','|'+'|'.join(['---']*len(h.split('/')))+'|']
def row(t,*v):t.append('| '+' | '.join(map(str,v))+' |')
def asr(rr):
    a=[quality.get(r['file']+'.mp4',{}).get('exact') for r in rr]
    return '待验' if None in a else (f'识别 {sum(a)}/{len(a)}' if not all(a) else '')
def issue(rr,normal):
    flags=sm.load(D/'screen.json')
    bad=[r for r in rr if flags.get(r['file']+'.mp4',{}).get('max',0)>480]
    return '，'.join(x for x in ['可见字幕 '+'/'.join('WABBBA'[r['trial']] for r in bad) if bad else normal,asr(rr)] if x)
labels={
'base':('对照①，显式默认','眼线清楚，格纹偏软'),
'again':('对照②，重启','姿态有变化'),
'end':('对照③，末轮','看复测图'),
'spark':('Spark on，12288','五官清楚'),
'low':('↳ min-rows 4096','嘴型有变，脸可辨'),
'k10':('↳ 4096，topk 0.1','牙齿细节偏软'),
'k40':('↳ 4096，topk 0.4','看稀疏对照'),
'w0':('↳ 4096，warmup 0','姿态改变'),
'all10':('↳ w0 再改 topk 0.1','看稀疏对照'),
'auto':('CUDA Graph auto','眼线、衣领可辨'),
'graph':('CUDA Graph on','转头幅度有变'),
'reuse':('step-cache reuse','脸型稳定，口型有变'),
'tea':('step-cache tea','见步缓存图'),
'taylor':('step-cache taylor','见步缓存图'),
'ref':('ref-cache on','眼线清楚'),
'uncached':('encode-cache off','衣领仍偏软'),
'bf':('解码 int8:bf16','未见明显增益'),
'fp':('编码 fp16，复用图','与对照相近'),
'nofp':('编码 fp16，缓存关','未见明显增益'),
'rotate':('换图，编码 int8','见换图对照'),
'rotatefp':('换图，编码 fp16','见换图对照'),
'gcheck':('low + Graph on','见组合图'),
'kref':('k10 + ref on','见组合图'),
'stack':('kref + reuse','见组合图'),
'stack0':('stack 改 warmup 0','见组合图'),
'dec4':('补测解码 int4','见补测图')}
notes=sm.load(D/'observations.json') if (D/'observations.json').exists() else {}
def main_table(n,names):
    t=table('配置（继承见正文）/A · B 秒/p50 秒/Δ 秒/编码·DiT·解码 ms/峰值 MiB/抽帧观察/日志')
    for c in names.split():
        rr=fetch(c,n)
        if len(rr)!=2:continue
        tag,note=labels[c]
        if f'{c}-{n}' in notes:note=notes[f'{c}-{n}']
        row(t,tag,' · '.join(f"{r['wall_s']:.3f}" for r in rr),'**'+sec(rr)+'**',delta(rr,given[n]),' · '.join(str(round(p(rr,k+'_ms'))) for k in ['encode','dit','decode']),m(rr),issue(rr,note),links(rr))
    return '\n'.join(t)
def cold_table():
    t=table('步/配置/ready 秒/首段 秒/Δ 首/续段 秒/Δ 续/首段峰值/续段峰值/样片/首段日志')
    for n in (3,4):
        for label,cases in [('keep + preload on','base again'),('park','p1 p2'),('preload off','l1 l2'),('Graph auto','auto auto2'),('Graph on','graph graph2')]:
            cold=group(cases,n,'cold');rr=group(cases,n)
            if len(cold)!=2 or len(rr)!=4:continue
            row(t,n,label,f"{p(cold,'ready_s'):.3f}",sec(cold),delta(cold,p(group('base again',n,'cold'))),sec(rr),delta(rr,p(group('base again',n))),m(cold),m(rr),issue(rr,'未见明显劣化'),links(cold))
    return '\n'.join(t)
def graph_table():
    t=table('步/Graph/首次 DiT ms/续段 DiT ms/首减续 ms/回放次数每段/第二轮续段日志')
    for n in (3,4):
        for label,cases in [('off','base again'),('auto','auto auto2'),('on','graph graph2')]:
            cold=group(cases,n,'cold');rr=group(cases,n)
            if len(cold)!=2 or len(rr)!=4:continue
            x,y=p(cold,'dit_ms'),p(rr,'dit_ms')
            row(t,n,label,f'{x:.1f}',f'{y:.1f}',f'{x-y:+.1f}',', '.join(sorted(set(r['graph'] for r in cold+rr))),links(rr[2:]))
    return '\n'.join(t)
def text_table():
    t=table('步/路径/样本/墙钟 p50 秒/Δ 秒/编码 ms/峰值 MiB/样片/日志')
    for n in [3,4]:
        for label,cases,mode in [('同图换词，prefix hit','base again end','warm'),('原句 B，内存命中','base end','repeat'),('回到 A，磁盘命中','base end','disk'),('换图换词，prefix miss','rotate','warm'),('关缓存，换词','uncached','warm'),('关缓存，重复 B','uncached','repeat')]:
            rr=group(cases,n,mode)
            if not rr:continue
            row(t,n,label,len(rr),sec(rr),delta(rr,given[n]),f"{p(rr,'encode_ms'):.1f}",m(rr),issue(rr,'未见明显劣化'),links(rr))
    return '\n'.join(t)
if __name__=='__main__':
    print(cold_table());print(text_table())
