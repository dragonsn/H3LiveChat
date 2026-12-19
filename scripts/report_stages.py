"""Rebuild stage tables from retained raw measurements (no inferred timings)."""
import json, statistics, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'evidence/stage-profile'
median = statistics.median

def span(trace, name):
    return sum(s['duration_s'] for s in trace['spans'] if s['stage'] == name)

def report(label):
    folder = ROOT / label
    isolated = json.loads((folder / 'isolated.json').read_text('utf-8'))
    requests = json.loads((folder / 'chain.json').read_text('utf-8'))
    segments = [e for r in requests for e in r['events'] if e['event'] == 'segment']
    assert len(segments) == 3 and all(s['attempts'] == 1 for s in segments), 'Report failures/retries explicitly'
    total = median(s['request_latency_s'] for s in segments)
    rows = []
    def row(name, a, b):
        a, b = median(a) if a is not None else None, median(b)
        rows.append(dict(stage=name, isolated_s=a, chain_s=b, delta_s=b-a if a is not None else None, percent=100*b/total))
    def traced(name): return [span(s['profile'], name) for s in segments]
    row('LLM 全回复（含连接/就绪/收尾）', [span(x['trace'], 'llm_total') for x in isolated['llm']], traced('llm_total'))
    row('其中 LLM prompt 组装', [span(x['trace'], 'llm_prompt_assembly') for x in isolated['llm']], traced('llm_prompt_assembly'))
    row('H3 prompt 组装', [x['wall_s'] for x in isolated['prompt']], traced('h3_prompt_assembly'))
    for key, name in [('encode', 'Tela encode'), ('dit', 'Tela DiT（联合音视频）'), ('decode', 'Tela VAE decode（音视频）'), ('io', 'Tela IO/封装')]:
        row(name, [x['job']['tela'][key+'_ms']/1000 for x in isolated['render']], [s['tela'][key+'_ms']/1000 for s in segments])
    row('画面 QC（并行分支）', [x['qc_s'] for x in isolated['qc']], [s['qc_s'] for s in segments])
    row('其中 H.264 解码，只读', [x['timing']['h264_decode_s'] for x in isolated['qc']], [s['quality']['timing']['h264_decode_s'] for s in segments])
    row('ASR + 音频提取（并行分支）', [x['asr_s'] for x in isolated['asr']], [s['asr_s'] for s in segments])
    for key, name in [('ffmpeg_audio_decode_resample_s','其中 ffmpeg 音频提取/重采样'), ('asr_inference_s','其中 ASR 推理')]:
        row(name,[x['timing'][key] for x in isolated['asr']],[s['asr']['timing'][key] for s in segments])
    row('发布复制/落盘',[x['wall_s'] for x in isolated['publish']],traced('publish_copy'))
    row('HTTP/健康检查/排队观测等（Tela 外残差）',
        [x['http_wall_s']-x['job']['tela']['wall_ms']/1000 for x in isolated['render']],
        [span(s['profile'],'tela_http_total')-s['tela']['wall_ms']/1000 for s in segments])
    # Engine wall includes setup/sampling overhead beyond its four published counters.
    def engine_other(t): return (t['wall_ms']-sum(t[k+'_ms'] for k in ['encode','dit','decode','io']))/1000
    row('Tela 内部其它（wall 减四项）',[engine_other(x['job']['tela']) for x in isolated['render']],[engine_other(s['tela']) for s in segments])
    row('应用 GPU 锁等待（隔离测试未走应用锁）',None,traced('app_gpu_queue'))
    row('应用调度/写 JSON/其它未覆盖残差',None,[s['request_latency_s']-sum(span(s['profile'],n) for n in ['llm_total','h3_prompt_assembly','tela_http_total','qc_asr_parallel','publish_copy','app_gpu_queue']) for s in segments])
    queue_iso = [x['queue_observation'] for x in isolated['render']]
    queue_chain = [next(x['queue'] for x in s['profile']['spans'] if x['stage']=='tela_http_total') for s in segments]
    extra = {
        'label':label,'end_to_end_s':[s['request_latency_s'] for s in segments],
        'median_end_to_end_s':total,'max_end_to_end_s':max(s['request_latency_s'] for s in segments),
        'qc_asr_parallel_wall_s':traced('qc_asr_parallel'),
        'queue_isolated_upper_bound_s':[x['upper_bound_s'] for x in queue_iso],
        'queue_chain_upper_bound_s':[x['upper_bound_s'] for x in queue_chain],
        'queue_observed_backlog':any(x['before_jobs_in_progress'] or x['before_jobs_queued'] for x in queue_iso+queue_chain),
        'vram_free_mb':[s['vram_free_mb'] for s in segments],
        'degraded_reason':[s['degraded_reason'] for s in segments],
        'rows':rows,
    }
    text = f'# {label}：每项 3 次中位数\n\n相同台词、seed 43、512×320、124 帧、4 步、audio=generate。子项与并行分支不能加总占比。\n\n'
    text += '|阶段|单独耗时(s)|链路内耗时(s)|差值(s)|占比|\n|---|---:|---:|---:|---:|\n'
    for r in rows:
        isolated_s=f"{r['isolated_s']:.4f}" if r['isolated_s'] is not None else '不适用'
        delta_s=f"{r['delta_s']:+.4f}" if r['delta_s'] is not None else '—'
        text += f"|{r['stage']}|{isolated_s}|{r['chain_s']:.4f}|{delta_s}|{r['percent']:.2f}%|\n"
    text += '\n以下项目不能伪造为独立可加耗时：\n\n'
    text += '- TTS / 输入音频编码 / 应用额外视频转码 / 像素拼接：代码路径不存在，0；native audio 成本在 DiT/decode 内。\n'
    text += '- 音频单独增量只提供 audio=none 对照；不能当成独立音频编码计时。\n'
    text += '- 独立人脸身份模型闸门：当前未实现；QC 是画面变化/静止/接缝指标。\n'
    text += f"- Tela 无可见积压：{not extra['queue_observed_backlog']}。仅有 HTTP 状态观测，排队实际耗时未精确测得；隔离测上界中位数 {median(extra['queue_isolated_upper_bound_s']):.4f}s，链路内 {median(extra['queue_chain_upper_bound_s']):.4f}s，已包含在 HTTP 残差中。\n"
    text += f"- QC∥ASR 链路墙钟中位数 {median(extra['qc_asr_parallel_wall_s']):.4f}s。\n"
    text += f"\n端到端三次：{', '.join(f'{x:.6f}' for x in extra['end_to_end_s'])} 秒；中位数 **{total:.6f} 秒**，最大 **{extra['max_end_to_end_s']:.6f} 秒**。计时到服务端可播放文件就绪，不是浏览器首声。\n"
    (folder/'TABLE.md').write_text(text,encoding='utf-8')
    (folder/'table.json').write_text(json.dumps(extra,ensure_ascii=False,indent=2),encoding='utf-8')
    print(label,total)

if __name__ == '__main__':
    for label in sys.argv[1:]: report(label)
