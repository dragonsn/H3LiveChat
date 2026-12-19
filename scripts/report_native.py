"""Regenerate the local handoff report from measured JSON, never estimated timings."""
import json
from pathlib import Path
E=Path(__file__).resolve().parents[1]/'evidence/latent-ab'
def read(name):return json.loads((E/name).read_text(encoding='utf-8'))
fresh=read('api-final-fresh.json')
f=next(e for e in fresh['events'] if e['event']=='segment')
b=read('browser-reply.json');bs=next(e for e in b['session']['events'] if e['event']=='segment')
ab=read('controlled-fixed-camera/ab.json');retry=read('controlled-fixed-camera/retries.json')[0]
old=read('ab-final.json');native=read('native-full-carry.result.json')
tel=f['tela'];engine_other=(tel['wall_ms']-sum(tel[k] for k in ['encode_ms','dit_ms','decode_ms','io_ms']))/1000
gen_retry=ab['latent']['total_s']+retry['result']['http_wall_s']
parts=[]
parts.append(f'''# H3 原生音频与潜空间续写实测（2026-12-12）

## 能不能用

可以文字对话，当前默认 H3 `audio=generate`、潜空间分窗、独立本地 ASR 校验。仍不是稳定的实时交付：有通过样本，也有错字/跳镜导致整条重生成的样本。

```powershell
cd D:\\GITHUB\\H3LiveChat
powershell -NoProfile -File .\\scripts\\start.ps1
```

打开 http://127.0.0.1:8870 。本轮未重启 Tela/文本模型，仅重启本项目网页进程。没有修改源数字人仓库、受保护端口或其它进程，没有 push。

三个关键数字：

- 新台词三个窗口，完整视频生成+QC+ASR **{f['total_s']:.3f} 秒**，平均 **{f['total_s']/3:.3f} 秒/窗口**；成片 {f['duration']:.3f} 秒，**RTF {f['total_s']/f['duration']:.3f}**。这是一次未命中编码缓存、无需重试的实测，不是稳定性保证。
- 最新独立 Chrome 从点击发送到画面开始讲话 **{b['clip_start_latency_s']:.3f} 秒**；该例编码缓存命中、无需重试。音轨能量起点 {bs['audio_onset_s']:.3f} 秒，不能把浏览器静音测试写成物理扬声器首声测量。≤2 秒未达到。
- 每条三个窗口回复 **一次视频 VAE 解码、零次解码画面回送编码**；若重试一次就是两次整条解码，不能仍报一次总成本。

旧链路完整 5.578 秒、差 0.478 秒的记录仍在 `../reply-contract/`。本轮改用原生音频后不能沿用旧数；冷启动、90 秒网页录屏仍未重测。

## 实现与约束

1. `app/server.py` 不导入 speech；`app/speech.py` 默认入口拒绝执行 SAPI，启动脚本强制关闭。历史 SAPI 提示音从 `/api/assets` 排除。每次真实渲染请求/事件均记录 `audio=generate`、`tts_calls=0`，不传 `audio_file` 或音频参考。
2. 台词不可变：回复文本、窗口 `<d>[Chinese] …</d>` 标签逐项断言；最长 100 字、最多三个完整句组。目标每窗口 20–30 字，短回复或尾句可能更短，不补造台词。超过 30 字的单个完整句子不会硬切半句，而是连同后文丢弃并记录 `truncated`。
3. 124 帧窗口、22 帧重叠，1/2/3 个窗口输出 124/226/328 帧，均为 17n+5，最长 13.667 秒。所有窗口完成后统一播放，首段因此要等完整回复；没有宣称这同时满足两秒首声。
4. 使用 Tela 0.5.19 原生**内存 latent 分窗**，没有使用逐段 CLI 落盘 canvas。`warmup:2:22` 在两步预热中传递前窗尾部 7 个 latent 时间片；随后两步联合融合重叠区的去噪结果，再由 `euler_ancestral` 注入新步噪声。不是纯确定性重复续画。参考图作为身份条件，没有首尾像素锚点。
5. `dit_windowed.cpp` 中先 `normalize_windowed_output`，后 `apply_host_step`；后者执行噪声项加法。`pipeline.cpp` 在全部窗口完成后调用一次 codec decode。版本、源码行号、SHA256 见 `latent-source-proof.json`；日志同时记录 `context_window ... windows=3` 和一次 `decode video_vae`。
6. 限制每次续写最多三窗，避免无界潜变量累积；新用户回合重新参考图起步。**跨用户回合的 latent 状态传递尚未实现**。
7. 生产视频只做只读 QC，不做 WB 像素修补、8 帧淡化或 H.264 尾帧再编码回送。页面语音段之间也不做像素淡化。待机素材之间原有过渡仍在，它不算 latent 连续讲话。
8. 新增接缝峰值 MAE≤0.035、全片峰值≤0.06、近静止<2 秒闸门；失败换种子重生成整条回复，最多三次。像素统计只是保守工程检查，不等于身份/口型/无接缝的感知证明。

## 原生音频校验

独立 SenseVoice INT8 CPU 权重、依赖全部在本项目内，SHA256 与版本见 `runtime/asr/source.json`（相对仓库根）。不调用沈明 ASR、不打开输入音频设备，不给 ASR 提供期望台词热词。

`asr-checks.json` 中三个独立 H3 片段均逐字匹配；只忽略标点/空白/大小写，不替换同音字。示例台词：

- 今天阳光很好，我们一起去公园走走，看看花朵。
- 路边的小鸟正在唱歌，微风吹过树叶，让人心情放松。
- 等太阳慢慢落下，我们就一起回家，明天还可以再来。

初版 `warmup:2:5` 在重叠处丢字，完整保留于 `native-window.mp4` / `asr-checks.json`。改为完整 22 帧 carry 后，`native-full-carry.result.json`、最新 `browser-reply.json`、两次新台词 API 结果均有全文匹配样本。`api-native.json` 也保留了三次均不匹配并拦截的失败，不隐去失败率。

## 单条耗时拆分

来源 `api-final-fresh.json`；512×320，三窗、四步、seed 43、所有台词此前未提交，ASR 已在网页启动阶段预热。GPU 开始/结束均空闲 {f['vram_free_mb']} MiB，`degraded_reason` 为空，aux_resident=true。

| 项目 | 秒 | 说明 |
|---|---:|---|
| TTS | 0 | 无调用 |
| 条件编码 | {tel['encode_ms']/1000:.3f} | 文本+参考图合计；未伪拆文本/图片各自时间 |
| 输入音频编码 | 0 | 没有输入音频 |
| DiT | {tel['dit_ms']/1000:.3f} | 三窗合计，最大项 |
| VAE 解码 | {tel['decode_ms']/1000:.3f} | 整条视频与生成音频 |
| 引擎 IO / 编码封装 | {tel['io_ms']/1000:.3f} | Tela 返回值，不能全冒称为纯磁盘写入 |
| 引擎其它 | {engine_other:.3f} | wall 减上述引擎字段 |
| HTTP / 下载 / 落盘等 | {f['render_s']-tel['wall_ms']/1000:.3f} | 外层 wall 与引擎 wall 差值 |
| 画面 QC | {f['qc_s']:.3f} | 与 ASR 并行，不可重复相加 |
| 本地 ASR | {f['asr_s']:.3f} | 与 QC 并行 |
| 额外视频转码 | 0 | 原生成 MP4 直接发布 |
| 完整生成校验 wall | **{f['total_s']:.3f}** | 含文件、闸门、事件处理；输入为固定台词，不含 LLM |

实际 LLM 路径另测 `api-llm.json`：两窗视频准备 9.557 秒，用户提交到服务端片段就绪 14.733 秒，其中包含约 5.176 秒文本生成/调度。这次运行在并行 QC 优化前，不能替代最新完整链路中位数。

## 逐项改动与实际结果

| 改动 | 前 | 后 | 结论 |
|---|---|---|---|
| 5 帧 tail carry →完整 22 帧 overlap carry | 首窗后丢字，ASR 失败 | 有三句全文逐字通过样本 | 修复主要丢字路径；不是所有提示词必过 |
| QC / ASR 串行→并行 | 0.338 秒 | 0.194 秒 | 同一媒体交替三次中位数；`qc-asr-overlap-bench.json` |
| 完整批次就绪后仍等待待机结束→立即播放 | 浏览器 27.248 秒且一次重试 | 最新 12.132 秒、无重试 | 两次重试数不同，不能把总差值都归给播放器 |
| 通用峰值闸门→专门的接缝闸门 | 0.083 跳镜可漏检 | 此样本明确拒绝 | 回归测试通过，失败样本保留 |

## A/B：像素过渡与潜空间续写

同一张旧版参考图、同三句台词、同初始 seed 43、512×320、四步 Euler ancestral、124 帧窗口、22 帧重叠。像素分支使用自身上一段 H.264 解码尾帧并做像素/音频交叉过渡；潜空间分支直接复用 latent。两者成片视频均 328 帧。

固定机位提示词那组的编码初次均未命中缓存，实际编码耗时也记录在 `controlled-fixed-camera/ab.json`。HTTP 不允许 `encode-cache` 覆盖，故没有绕过服务限制；使用共同的新提示词并核对实际缓存结果。

| 指标 | 像素分支 A | 潜空间分支 B 首次 | B 重生成后交付样本 |
|---|---:|---:|---:|
| 接缝 1 峰值 MAE | {ab['pixel']['seams'][0]['peak_mae']:.5f} | {ab['latent']['seams'][0]['peak_mae']:.5f}，拒绝 | {retry['quality']['seams'][0]['peak_mae']:.5f} |
| 接缝 2 峰值 MAE | {ab['pixel']['seams'][1]['peak_mae']:.5f} | {ab['latent']['seams'][1]['peak_mae']:.5f} | {retry['quality']['seams'][1]['peak_mae']:.5f} |
| 视频 VAE 解码次数 | 3 | 1 | 2（包含被拒绝的一次） |
| 解码画面回送编码次数 | 2 | 0 | 0 |
| 生成/合成 wall，不含外部 QC/ASR | {ab['pixel']['total_s']:.3f} 秒 | {ab['latent']['total_s']:.3f} 秒 | **{gen_retry:.3f} 秒累计** |
| 全文 ASR | 拼接后丢字 | 不一致 | 一致 |

B 重试采用 seed {retry['request']['seed']}；重试单独的生成+QC+ASR wall 为 {retry['total_s']:.3f} 秒（含该测试进程 ASR 冷加载）。首次诊断没有单独记录 QC wall，因此两次尝试的完整端到端总耗时**未测**，上表明确只比较生成/合成 wall，不漏算重生成的 GPU 成本。

峰值定义：128×80 图像，RGB/BGR 三通道绝对差均值除以255；每个接缝重叠区前后各扩8帧搜索峰值。所有相邻帧差保留在 JSON。像素淡化即使 MAE 小仍可见双脸，不能拿较小 MAE 证明画质更好。

原始较短提示词还有无需重试的通过对照：`pixel-final-joined.mp4` 对 `native-full-carry.mp4`，接缝峰值分别 0.01573/0.01886 与 0.01194/0.01268；其缓存状态不一致，15.276 秒与11.256秒仅是实测账目，不能据此推导加速比例。以上失败与成功均保留，未只选有利样本。

## 证据索引

- 本轮最新真实浏览器录屏：`browser-native-reply.webm`，三个窗口完整播放；独立 Chrome、回环地址、输入硬件访问被测试脚本拒绝。浏览器输出静音，带原生声音的文件见下项。
- 当前浏览器台词视频：`browser-spoken.mp4`；原始会话和首播时刻在 `browser-reply.json`，截图 `browser-speaking.png`。本段监测最长近静止 {b['state']['maxStatic']:.3f} 秒，不能外推成90秒验收通过。
- 无缓存新台词：`fresh-spoken.mp4` / `api-final-fresh.json`，三句全文 ASR 匹配。
- A/B：`controlled-fixed-camera/pixel.mp4`、`controlled-fixed-camera/latent-retry1.mp4`（通过）、`controlled-fixed-camera/latent.mp4`（拒绝）。
- 接缝图：`controlled-fixed-camera/pixel-seam-1.jpg`、`latent-accepted-seam-1.jpg`；第二处同名后缀2。未通过的接缝原图也保留。
- 逐帧差：`controlled-fixed-camera/*frame-differences.json`；通过重试样本的全部帧差、ASR 和耗时见 `latent-retry1.json`。
- 源码核对：`latent-source-proof.json`、原生 `*.log`；默认关闭 TTS/标签一致性/帧数/接缝回归共7项测试通过。

## 未完成项

1. **稳定实时、两秒首声未达到**：单次新台词可以≤1.0 RTF，但 ASR/QC 重试会明显超时；没有将失败重试摊掉。全部片段的低延迟播放/声画对齐尚未做人工逐字口型验收。
2. **跨用户回合 latent 续接、90 秒连续网页验收未完成**；当前只有单条≤15秒回复内部的潜空间续写。冷启动、90秒边界/空档统计沿用“未重测”，不使用旧录屏充数。
3. **新链路下角色切换、动作、提示词对照、手机 Safari 实机验收未重测**。前端和接口保留，默认麦克风不接入任何设备。无需用户为继续本机开发重新授权；手机实机按此前约定等待人工验证。
''')
(E/'REPORT.md').write_text('\n'.join(parts),encoding='utf-8')

# Copy accepted artifacts without re-encoding, keeping the report self-contained.
import shutil
for d,e,name in [(fresh,f,'fresh-spoken.mp4'),(b['session'],bs,'browser-spoken.mp4')]:
    shutil.copyfile(E.parents[1]/'runtime'/d['id']/Path(e['url']).name,E/name)
print('Wrote',E/'REPORT.md')
