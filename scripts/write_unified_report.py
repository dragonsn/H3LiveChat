"""Build the local report from measured artifacts, including failed criteria."""
import json,statistics
from pathlib import Path
from datetime import datetime,timezone,timedelta
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'evidence/unified-contract'
def read(p):return json.loads(p.read_text('utf-8'))
def clock(t):return datetime.fromtimestamp(t,timezone(timedelta(hours=8))).strftime('%H:%M:%S.%f')[:-3]

def main():
 m=read(BASE/'11-playback-fixed/metrics.json');actions=read(BASE/'09-final-actions/action-evidence.json')
 reviews=read(BASE/'09-final-actions/random-consistency-review.json')['checks'];measure=read(BASE/'09-final-actions/measurements.json')
 lines=['# 验收结果表','',
 '**结论：单次联合调用与 124 帧链式出片已跑通，但整体验收未通过，未重启或替换 8870 后端。**','',
 '| 项目 | 实测 | 判定 |','|---|---|---|',
 '| 正常只调用一次 | 最终三轮各 1 次；同一 StraTa provider 返回 reply/actions/camera | 通过 |',
 '| 1 Mbps 首声 ≤6.0 秒 | '+ ' / '.join(f"{h['first_sound_s']:.3f}s" for h in m['heads']) +' | 未通过 |',
 f"| 段间空档 p50 ≤2 秒 | p50 {m['gap_p50_s']:.3f}s；p95 {m['gap_p95_s']:.3f}s；最大 {m['gap_max_s']:.3f}s | 通过 |",
 f"| 接缝峰值 ≤0.05 | 原始发布文件跨段窗口 {m['seam_peak']:.5f}；浏览器交叉过渡 {m['canvas_boundary_peak']:.5f} | 本次 6 个文件接缝、9 个浏览器切点通过 |",
 '| 至少 8/12 动作出片证明 | 8 条台词与动作明确一致；其余 4 条保留问题记录 | 最低数量通过；不是 12 条全部通过 |',
 '| 随机 5 段台词/动作一致 | 固定随机种子抽样，5/5 画面动作符合台词；ASR 4/5 逐字一致 | 动作一致性通过；音频有 1 条记录差异 |',
 '| 音频与播放 | 9/9 片段 muted=false、currentTime 增长、检测到音频 RMS；录屏含 Opus 音轨 | 通过 |',
 '| 无自动视频重试 | 9 个浏览器片段均 attempt=0；质量与 ASR 只记录 | 通过 |',
 '| 入口文件 | /、/static/app.js、/static/pcm-worklet.js 均 200 | 通过 |',
 '| 字幕烧入 | H3 请求均有 no subtitles / no captions / no burned-in text；逐例抽帧未见新增台词字幕 | 抽帧范围内未见 |',
 '',
 '## 改了什么','',
 '- `app/conversation.py` 是唯一模型请求入口。Schema 同时约束中文台词和英文视觉指令；用 JSON 解析与 jsonschema 校验，没有动作词表或正则语义路由。系统提示只描述契约，没有示例。',
 '- 正常只发一次流式请求。解析失败把原始输出与校验错误回灌，只修复一次；再次失败用中性台词出片并记录 `unified_degraded`。网络错误直接降级，不进行传输重试。保留已存在的会话状态，不在失败时许诺新的动作。',
 '- 使用同一组 `H3_LLM_URL/MODEL/KEY`；旧的独立 director provider 不再调用。支持项目 `.env`、`H3_LLM_KEY_FILE` 与 `H3_LLM_PROXY`；HTTPS 可读取系统代理变量。DeepSeek JSON 模式附带同一 Schema 契约并在本地校验；本轮未实连 DeepSeek。',
 '- 默认选择 `chain124`：每段 124 帧、512×320、4 步、audio=generate，深度 2。API 等待时不启动 GPU 待机预取。',
 '- 修复播放器暗闪：之前 tick 清空画布后立即 advance，交叉淡化抓到了暗底；现在先画完上一段再 advance。测量口径与阈值未改。浏览器峰值 0.13926 → 0.01085。',
 '',
 '## 测试边界与复现','',
 '真实 StraTa + 真实 8766 Tela + 独立 Chromium + 当前播放器。新后端在隔离进程内运行；Playwright 仅访问 127.0.0.1:8870 读取素材/媒体，并在浏览器内提供测试页。消息进入真实后端函数，事件转发给真实播放器。**这不等同于已经部署的新 8870 HTTP/SSE 路径验收。**',
 '',
 'CDP：downloadThroughput=125000、uploadThroughput=62500、latency=120。三轮相同输入、seed=43。首声使用当前视频 WebAudio analyser RMS >0.008 的浏览器时刻；不是服务端出片时间，也不是物理扬声器外录。每段成片 512×320；录屏画布 768×600 含页面底部文字。',
 '',
 '```powershell',
 "$env:H3_BROWSER_LABEL='manual-verification-new-folder'",
 '.venv/Scripts/python.exe -m scripts.accept_unified_browser',
 '.venv/Scripts/python.exe -m scripts.report_unified',
 '```','',
 '以上命令不启动、不重启 8870。现有后端仍是旧进程；静态播放器修复已落盘，会被之后加载页面读取。未停止其他服务，未 push。32 项相关单元测试通过。','',
 '## 浏览器逐轮时间表（北京时间）','',
 '| 轮次 | 发送 | 首段可播 | 首帧上屏 | 首声 | 第三段结束 | 首声延迟 |',
 '|---|---|---|---|---|---|---|']
 for h in m['heads']:
  last=next(x for x in m['segments'] if x['run']==h['run'] and x['sequence']==3)
  lines.append(f"| {h['run']} | {clock(h['sent_epoch'])} | {clock(h['ready_epoch'])} | {clock(h['first_frame_epoch'])} | {clock(h['first_sound_epoch'])} | {clock(last['end_epoch'])} | {h['first_sound_s']:.3f}s |")
 lines += ['', '后续段绝对就绪、首帧、首声、结束时刻见 `11-playback-fixed/metrics.json` 的 `segments`，共 9 行。', '',
 '## 单次模型请求耗时','',
 '| 轮次 | 首个非空 content delta | 请求总耗时 | 输入 tokens | 输出 tokens | 缓存 tokens | 请求次数 |',
 '|---|---:|---:|---:|---:|---:|---:|']
 for c in m['model_calls']:
  u=c['usage'];lines.append(f"| {c['run']} | {c['first_token_s']:.3f}s | {c['total_s']:.3f}s | {u['prompt_tokens']} | {u['completion_tokens']} | {u['prompt_tokens_details'].get('cached_tokens',0)} | {c['model_calls']} |")
 lines += ['', 'StraTa 返回的首个非空 delta 接近完整响应结束；这里是客户端可观测首 token，并非推断出的模型内部 TTFT。原始记录同时保留 first_response_byte_s、engine_timings 与 usage。', '',
 '**最终三轮都命中了 666 个文本缓存 token，仍未达到 6 秒。** 同一最终契约此前的首次未命中样本：模型 2.282 秒、首声 8.233 秒（`10-final-browser` 第 1 轮）。未将冷缓存样本删除或混称为暖启动。', '',
 '## 首段耗时分解','',
 '| 轮次 | 单次 API | Tela HTTP | 其它服务端开销 | 出片到浏览器首声 | 合计 |',
 '|---|---:|---:|---:|---:|---:|']
 for c,h in zip(m['model_calls'],m['heads']):
  ready=h['ready_epoch']-h['sent_epoch'];other=ready-c['total_s']-h['render_s'];play=h['first_sound_s']-ready
  lines.append(f"| {h['run']} | {c['total_s']:.3f}s | {h['render_s']:.3f}s | {other:.3f}s | {play:.3f}s | {h['first_sound_s']:.3f}s |")
 lines += ['', '当前不是两路请求排队：三轮都只有一条 unified_model 时间条。暖缓存下，API 仍约 0.83–1.02 秒，Tela 约 4.52–5.10 秒，发布、限速传输与音频起音还需时间。仅合并调用不能保证 6 秒。', '',
 '同输入的旧双调用浏览器样本（`previous-matched-input.json`）对照：', '',
 '| 版本 | 首段服务端就绪中位数 | 浏览器首声中位数 |', '|---|---:|---:|',
 '| 旧双调用 + 226帧续段 | 8.529s | 9.245s |',
 '| 最终单调用 + 124帧链式 | 6.090s | 6.645s |', '',
 '此为完整版本前后对照，不是纯调度因果实验：窗口、契约和缓存命中情况均有变化，共享GPU负载也未固定。缓存差异已经单列，不把全部改善归因于合并调用。', '',
 '## 窗口对照','',
 '固定文本、seed43、512×320、4步、同一参考图，三档轮换，各 3 次。来源：`../provider-split/02-windows/results.json` 与 source 快照；这是本轮方向变更前已完成的独立窗口实验，未冒充新的联合调用浏览器测试。170 不满足 17n+5，实测使用邻近合法值 175。', '',
 '| 窗口 | 输出帧数 / 片长 | 渲染总耗时中位数 | 文件接缝峰值 | 预计播放空档 | ASR 精确率 |',
 '|---|---|---:|---:|---|---|',
 '| 124 + 226 | 350 / 14.583s | 14.096s | 0.01512 | 4.56–4.59s | 6/6 |',
 '| 124 + 175 | 299 / 12.458s | 13.550s | 0.01587 | 4.03–4.08s | 3/6 |',
 '| 124 + 124 + 124 | 372 / 15.500s | 14.495s | 0.01566 | 0–0.28s | 9/9 |',
 '',
 '选择链式 124 是为了及时交片与完整语音，不是因为总渲染用时最短。表中预计空档是离线就绪时刻模型；实际浏览器空档另见上表。三档总片长不同，不能只按总耗时比较速度。',
 '',
 '**连续性实现边界：** 当前 chain124 跨任务用原始 H3 尾帧作为下一段 first_frame，并保留肖像参考；每段单独解码一次。它不是跨任务 latent 文件传递，也没有声称整条对话只解码一次。三段合计 15.5 秒，尚未同时满足早先整轮 ≤15 秒和三段完整124帧这两个约束。',
 '',
 '## 动作、保持与随机抽查','',
 '[12 条完整 JSON / 实际 H3 prompt / 抽帧 / 带声音视频](09-final-actions/gallery.html)；[逐条结果表](09-final-actions/ACTIONS.md)。没有把台词里答应了当成动作证据。','',
 '最终严格计数 8/12。红衣有真实变化但胸前绿色仍残留（不计完整成功）；拉远的画面完成但台词“我退后”矛盾（不计）；两条跳跃未凭现有抽帧充分证实离地（不计）。', '',
 '| 抽样用例 | 台词中的动作 | 观察 | ASR 逐字一致 |','|---|---|---|---|']
 for c in reviews:lines.append(f"| {c['case']} | {c['speech']} | {c['observation']} | {'是' if c['asr_exact'] else '否：'+c['asr_recognized']} |")
 lines += ['', '随机种子20261212，从12条固定用例无放回抽5条；列表与结果均已落盘。ASR 不一致仅记录，未触发重渲。', '',
 '服装保持的胸前 ROI 红像素比例（HSV，H≤10或≥170，S≥100，V≥60）：初始0%，三次片段中位数为 '+
 ' / '.join(f"{x['red_output_median']*100:.2f}%" for x in measure if x['case'].startswith('01-red'))+'。这证明红色保持，但不掩盖绿色残留。', '',
 '镜头人脸框面积变化：'+ '；'.join(f"{x['case']} {x['face_first_median']*100:.2f}%→{x['face_last_median']*100:.2f}%（{x['face_change']*100:+.1f}%）" for x in measure if x['case'] in ('07-close','08-wide','09-face'))+'。', '',
 '## 失败与降级实测','',
 '- 故障注入：模型 HTTP 连续返回两次非法 JSON，真实应用只修复一次，然后真实 Tela 生成中性台词视频。`06-degrade/result.json`：2 次模型请求、1 次视频渲染、1 个发布片段。该测试的模型 HTTP 是注入响应，不冒充真实云故障。',
 '- 真实 StraTa 样本：`09-final-actions/01-red-hold3` 连续两次单句超过30字，触发同一降级，保留既有红衣状态。15 个动作及保持请求共16次模型调用，其中1次修复后降级。12个核心动作各只调用一次。',
 '- 最终9段浏览器没有质量重试、没有播放错误；Tela 首段 vram_free_mb 均8998，degraded_reason 为空。最终录屏均有非空音频，详见 recording-verification.json。', '',
 '## 证据路径','',
 '- `D:/GITHUB/H3LiveChat/evidence/acceptance/unified-20261212/round-1-with-audio.webm`',
 '- `D:/GITHUB/H3LiveChat/evidence/acceptance/unified-20261212/round-2-with-audio.webm`',
 '- `D:/GITHUB/H3LiveChat/evidence/acceptance/unified-20261212/round-3-with-audio.webm`',
 '- 同目录 `round-{1,2,3}-speaking.png`、`pipeline_timeline.jsonl`、`gantt-run-{1,2,3}.png`、`nvidia-smi-dmon.jsonl`。',
 '- `09-final-actions/` 保存12条原话、JSON、完整H3请求、抽帧与音视频；`11-playback-fixed/` 保存每轮浏览器marks和事件；`final-source/manifest.json` 保存源码哈希。', '',
 '## 未完成项','',
 '1. 首声≤6秒未过；暖缓存最慢6.825秒，先前冷缓存8.233秒。DeepSeek适配已做但未实测，仍缺可用的本机密钥文件配置。',
 '2. 全部动作/台词一致性尚未保证：上述4条未计严格通过，原生音频仍有少量ASR差异；跨任务latent传递和整轮≤15秒也未验收通过。',
 '3. 按红线未重启8870，联合调用后端尚未上线。隔离进程结果不能替代部署后的HTTP/SSE验收；没有将本轮声明为完整交付通过。','']
 (BASE/'REPORT.md').write_text('\n'.join(lines),'utf-8')
 print(BASE/'REPORT.md')

if __name__=='__main__':main()
