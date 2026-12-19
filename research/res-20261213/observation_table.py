"""Refresh the observation block from the frozen local telemetry. Run after passive.py."""
from pathlib import Path
import csv,json,statistics as st,collections
here=Path(__file__).resolve().parent
def main():
    rows=list(csv.DictReader((here/'passive.csv').open()))
    windows=json.loads((here/'passive.json').read_text())['windows']
    groups=collections.defaultdict(list)
    for r in rows:
        condition='待机无声' if r['kind']=='idle' else '对白尾锚' if r['has_first']=='True' else '导演有图' if int(r['nrefs']) else '导演无图'
        groups[condition,r['size'],r['frames'],r['steps'],r['sampler']].append(r)
    def vals(g,k):return [float(x[k]) for x in g if x[k]!='']
    def seconds(g,k):
        v=vals(g,k)
        return f'{st.median(v):.3f}' if len(v)>1 else '—'
    def peak(g,k):
        v=vals(g,k)
        return f'{st.median(v):.1f} / {max(v):.1f}（{len(v)}）' if len(v)>1 else '—'
    def changes(g):
        return sum(any(int(x[k]) for k in ('aux_delta','text_evictions','heap_parks')) for x in g)
    speech=[r for r in rows if r['kind']=='speech']
    idle=len(rows)-len(speech)
    start=windows[0]['start'][11:19];end=windows[-1]['end'][11:19]
    result=[f"北京时间 {start} 至 {end} 被动观察。成功对齐 **{len(speech)} 条有声和 {idle} 条无声作业**。有声作业的 HTTP 为应用外层计时，段就绪包含取尾与发布。待机只有 host 起止区间，不与有声合并。此处是自然流量，台词、种子与参考条件未配平。独占对照另见第 1 节。",
        '', '时间均为 p50 秒。显存列为段内采样峰值的中位 / 最大，单位 MiB，括号内为覆盖段数。最后一列依次为重编码段数与遇到驱逐或堆停放的段数。',
        '', '| 条件 | 尺寸 / 帧 / 步 | 采样器 / attention | n | Tela wall | HTTP | 段就绪 | 整卡峰值 | 进程专用峰值 | 重编 / 驱逐 |',
        '|---|---|---|---:|---:|---:|---:|---:|---:|---:|']
    for (name,size,f,s,sampler),g in sorted(groups.items(),key=lambda p:(p[0][0]=='待机无声',p[0][2],p[0][0])):
        assert all(r['reencoded'] in ('True','False') for r in g)
        label=size.replace('x','×')
        result.append(f"| {name} | {label} / {f} / {s} | {sampler} / dense | {len(g)} | {seconds(g,'wall_s')} | {seconds(g,'observed_s') if name!='待机无声' else '—'} | {seconds(g,'ready_s')} | {peak(g,'board_max_MiB')} | {peak(g,'dedicated_max_MiB')} | {sum(x['reencoded']=='True' for x in g)} / {changes(g)} |")
    for group in groups.values():
        if len(group)==1:
            r=group[0]
            peak_memory=f"整卡 {r['board_max_MiB']} MiB"
            if r['dedicated_max_MiB']:peak_memory+=f"、进程专用 {float(r['dedicated_max_MiB']):.1f} MiB"
            result.extend(['',f"单次观察 {r['render']}，没有计算中位数。请求 {r['frames']} 帧，原生 {r['native']} 帧，{r['steps']} 步，Tela 作业 {float(r['wall_s']):.3f} s，段就绪 {float(r['ready_s']):.3f} s，采样峰值为{peak_memory}。文本标志为 `{r['text']}`。"])
    matched=sum(r['asr_exact']=='True' for r in speech)
    result.extend(['',f"有声作业合计的 Tela wall / 段就绪 / 请求至就绪 p50 为 **{seconds(speech,'wall_s')} / {seconds(speech,'ready_s')} / {seconds(speech,'request_ready_s')} s**。ASR 严格匹配 {matched}/{len(speech)}。待机区间中位 {seconds([r for r in rows if r['kind']=='idle'],'observed_s')} s。仅做指标采集，未对自然流量作主观打分。明细见 [逐段表](passive.csv)、[统计与排除项](passive.json)、[第一批整卡采样](board.csv)、[第二批整卡采样](board_active.csv) 与 [进程计数器](wddm.csv)。",
    '',"**一条可定位的慢请求。** [时间线第 3132–3142 行](../../releases/director-20261213-live/runtime/pipeline_timeline.jsonl#L3132-L3142) 有连续两次模型调用，8.134 + 9.109 s，模型阶段共 17.244 s。作业 677 的 Tela wall 为 4.457 s，段就绪 4.659 s，请求至就绪 21.905 s。见 [逐次模型耗时](llm_calls.csv)、[逐轮关联](llm_turns.csv)。不可把总等待归到视频渲染。"])
    path=here/'REPORT.md';old=path.read_text(encoding='utf8')
    before='<!-- OBS_BEGIN -->';after='<!-- OBS_END -->'
    assert old.count(before)==old.count(after)==1
    path.write_text(old.split(before)[0]+before+'\n'+'\n'.join(result)+'\n'+after+old.split(after)[1],encoding='utf8')
if __name__=='__main__':main()
