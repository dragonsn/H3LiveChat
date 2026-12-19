# H3 发布链路与本机 CPU 对照

**普通对话实际是 100 帧请求、3 步，带动作、相机或场景变更的请求是 124 帧、4 步。** 此版本的成功段没有一条同时满足 100 帧和 4 步。若要测 100 帧、4 步，需单独构造相同的普通对话请求并固定锚点。只调生成宽高也无法验证最终画质，发布和绘制各有固定的 320×512 尺寸。

代码行号均相对 [线上发布目录](../../releases/director-20261213-live/)。本附录使用两类数据，一类是本机线上历史日志，另一类是本次独立执行的 CPU 软件解码微测。没有向运行服务发请求、执行发布目录的代码或创建 GPU 作业。

## 1. 日志来源与计时边界

[pipe_logs.py](pipe_logs.py) 第 14–70、76–144 行只读匹配 `runtime/pipeline_timeline.jsonl` 前 704287 字节、各会话的 `events.jsonl`、逐段 `*.attempt0.h3.request.json` 与 `*.quality.json`。关联键为会话、修订号、序号。导出只保留指标和时间线行号，见 [pipe_segments.csv](pipe_segments.csv)。无原始对话。汇总、样本量、前缀 SHA-256、p90 见 [pipe_summary.json](pipe_summary.json)。分位数按样本中位数和包含端点的线性插值计算。

- 时间为北京时间 2026-12-13 04:53:13 至 06:33:26。3078 条时间线记录中有 119 次 `llm_total`，116 次 `tela_http_total`，对应 116 个已发布段，另有 3 条错误事件。只计算成功段。全部历史跨多次启动，当前组按 `runtime/web-8870.owner.json` 的 `started`（06:02:23.628383）过滤 `llm_total.start`，共 74 段。
- 116 段前后共 232 个健康快照均为 RTX 4090、Tela 0.5.19，`vram_total_mb=24563`，`vram_free_mb=8996`，`aux_tier=host_pinned`，`aux_evictions=heap_parks=spill_bytes=0`，未报告降级。两端快照不能反映段中峰值。`tela.cache_hit=false` 共 116 次。日志没有逐段文本编码调用次数，不能由 `cache_hit` 或整个 `encode_ms` 单独证实文本是否重编码。
- 生成结果全部为 `role=head`、`final_segment=true`、`window_count=1`、`attempts=1`、320×512、`cfg=1`、`sampler=euler_ancestral`、`audio=generate`。各段的台词、动作、参考条件与种子没有配平，不能用两组中位数之差估计单独增减一步的收益。

### 当前启动后的耗时

单位 ms，表内为 p50 / p90。各阶段独立统计，不能把中位数逐项相加。数据键为 `groups.current_3step` 和 `groups.current_4step`。

| 字段或阶段 | 100 帧请求，原生 107，3 步，n=14 | 124 帧，4 步，n=60 |
|---|---:|---:|
| `llm_total` | 2216 / 2610 | 2845 / 3871 |
| H3 拼提示词 `h3_prompt_assembly` | 0.10 / 0.13 | 0.09 / 0.12 |
| 应用锁等待 `app_gpu_queue` | 0.0035 / 0.0043 | 0.0033 / 0.0041 |
| Tela `encode_ms` | 631 / 634 | 582 / 595 |
| Tela `dit_ms` | 1677 / 1681 | 2445 / 2454 |
| Tela `decode_ms` | 1114 / 1119 | 1263 / 1266 |
| Tela `io_ms` | 187 / 196 | 208 / 223 |
| **Tela `wall_ms`** | **3860 / 3880** | **4703 / 4734** |
| H3 `tela_http_total`（含准备、等待与下载） | 3915 / 4151 | 4748 / 4781 |
| 尾帧 `anchor_decode` | 45 / 47 | 48 / 54 |
| 音频检查 `audio_presence_check` | 37 / 46 | 37 / 39 |
| 转码 `publish_transcode` | 99 / 104 | 99 / 108 |
| 音频检查与转码的实测重叠 | 28 / 30 | 28 / 30 |
| HTTP 结束至段就绪 | 157 / 170 | 161 / 173 |
| **单段生成到就绪 `segment.total_s`** | **4082 / 4383** | **4915 / 4974** |
| **服务端请求到就绪 `request_latency_s`** | **6363 / 7159** | **7758 / 8729** |
| 原始片能量起点 `audio_onset_s` | 745 / 1437 | 615 / 1726 |
| 浏览器入队至画布首帧（同页配对） | 1122 / 1208，n=13 | 1178 / 1371，n=58 |

`app/server.py:209–236,286–300`、`app/voice.py:61–62` 与 `app/native_worker.py:72–78,105–125,129–152` 界定请求、模型、渲染和发布计时。请求起点在语音转写和设定锚点之后，段起点在 `reserve` 之后。`app/media.py:193–276` 的 `http_wall_s` 从准备请求体之后开始，表内使用外层 `tela_http_total`。`app/profiling.py:7–25`、`app/timeline.py:21–24` 使用主机时间，`tela_job_active` 只是轮询观察区间。

- **参考条件**。3 步组全是尾帧锚。4 步组有参考图 40 段、纯文本 20 段，其 `wall_ms` 中位数分别为 4717、4457，`total_s` 折合 4923、4649 ms。见 `groups.current_reference_4step` 和 `groups.current_text_4step`。对比分辨率时不要混用。全部历史的 3/4 步样本分别为 25/91，`wall_ms` 中位数为 3863/4703，`total_s` 折合 4079/4914 ms。
- **队列异常**。时间线第 1647–1660 行和 [逐段表第 65 行](pipe_segments.csv#L65) 中，应用锁等待仅 0.0033 ms，提交前健康快照为 0 在跑、0 排队，轮询估算排队区间却达 1421–1434 ms。该段 `tela_http_total` 为 5331 ms，`wall_ms` 为 3871 ms，快照 `renders` 增加 2，余下 115 段均增加 1。此前约 2.735 s 有 idle 取消确认。依据 `app/media.py:238–262`，确认不等于 GPU 停算，当前证据不能确定因果。时间线中 186 次 `idle_candidate` 的 `api_window` 均为假，成功段的 `llm_total` 与这些区间实测重叠均为 0。建议在独立环境对照禁用 idle 和取消后立即提交，记录 `queue_observation` 与 `renders`，保留慢样本。
- **发布后诊断**。`app/native_worker.py:28–44,150–153` 把 ASR 和视觉检查放在发布后，`blocking=false`。当前启动后两组 ASR 中位 92/101 ms、视觉检查 69/79 ms，二者重叠中位 69/79 ms。ASR 归一化严格匹配分别为 13/14、46/60，`frame_diff_peak>0.06` 为 1/14、15/60。定义见 `app/native_asr.py:11–12,48–65` 和 `app/native_worker.py:6–18`。动作本身也会提高帧差，这些计数不能替代人工画质评分。

### 为什么这里无法复核实际首声和段间空档

`app/native_asr.py:32–46` 以原片每 10 ms RMS 超过 max(0.008, 峰值×5%) 标记起点。`static/player.js:317–328` 会按原生/发布帧数和 `quiet_lead_s` 进行跳转。浏览器 `first_sound` 另依赖当前片 WebAudio 分析器超过 0.008，见 `static/player.js:426–444` 与 `static/app.js:10–14,34`。全量 telemetry 有 114 条 direct 路径 playing、114 条首帧，0 条 `first_sound`。入队至首帧按同一会话、序号、修订号匹配唯一入队事件与唯一首帧，核对两个时钟差值相差小于 3 ms。首帧不携带修订号，靠序号匹配。终端和网络条件未受控，不能算作本地播放器基准。

每段都有 `final_segment=true`，没有一对同请求的相邻段。以 24 fps 的标称时长作预算，当前 3 步组 3/14 超过 4167 ms，4 步组 3/60 超过 5167 ms。中位余量分别约 84 和 252 ms，尚未扣除前导跳转、浏览器等待与播放切换。这只能描述生成预算，无法反推实际间隙。下一轮用固定的多段输入，在同一个客户端时钟记录提交、音频起止及下一段起音。direct 路径需独立音频回采，不能拿 `playing` 代替首声。

## 2. 上调分辨率要联动的 H3 开关

| 环节 | 当前取值与约束 | 发布目录依据 |
|---|---|---|
| 生成 | `H3_WIDTH=320`、`H3_HEIGHT=512`，用于对话与待机。隔离试验同时固定 `seed`、参考图和原始提示。 | `Start-Web.ps1:16–27`，`app/server.py:29–30`，`app/native_worker.py:90–92`，`app/idle.py:121–125` |
| 步数与帧数 | 无动作、相机、变更时 `H3_HEAD_FRAMES=100`（仅 100 或 124）、`H3_DIALOGUE_STEPS=3`，按镜头判定，亦适用于普通续段。其他镜头沿用 `WINDOW=124`、`steps=4`。待机有尾帧时才使用 `H3_CONTINUATION_STEPS=3` 且音频关闭。 | `app/native_worker.py:78–99`，`app/latent.py:12–20,92–96`，`app/idle.py:109–125` |
| 多窗与重叠 | `H3_WINDOW_MODE` 启动值为 `chain124`，worker 显式传同名常量，每个镜头单独请求。仅当 `len(texts)>1` 才发送 `window_frames=124`、`window_overlap=22`（17.74%，步幅 102）、`window_blend=warmup:2:22`。日志里的默认 overlap 不代表实际启用。 | `app/native_worker.py:22–26,60–61,116`，`app/latent.py:12–14,92–97`，`app/conversation.py:17–22` |
| 文本、采样与模型 | `prompt` 拼入镜头、上下文和逐句台词。每次提交一条完整请求，`sampler=euler_ancestral`、`cfg=1`。该请求不传 LoRA、量化、VAE 精度或文本缓存键。改 `steps` 不会选择另一份 LoRA。文本复用实验需分别固定整条 prompt 和只改台词，核对服务端文本事件。 | `app/latent.py:75–98`，`app/native_worker.py:90–104`，`app/media.py:199–211,230–235` |
| 参考与尾帧 | `portrait_path` 按 320/512 比例裁切并把生成的封面缩成 320×512，已缓存文件名未含尺寸。尾帧若宽高比大于 0.625 就中心裁切并缩回 320×512。448×640、512×640 触发该分支，384×640 不触发。 | `app/latent.py:47–65`，`app/idle.py:34–44`，`app/native_worker.py:121–128,153` |
| 发布 | `H3_PUBLISH_WIDTH=320`、`H3_PUBLISH_HEIGHT=512`、`H3_PUBLISH_CRF=27`、`H3_PUBLISH_MAXRATE=480k`、`H3_PUBLISH_AUDIO_KBPS=48`。启动关闭 `H3_SUBTITLE_REPAIR`。短段因 `target=100` 必走发布转换，`H3_TRANSCODE=0` 不能跳过。107 帧均匀去 7 帧并 `atempo=1.07`。先评估原片，再单独评估同尺寸发布片。 | `Start-Web.ps1:26`，`app/pipeline.py:22–31`，`app/media.py:300–324,349–353` |
| 绘制 | 内部 scene 和 HTML canvas 均固定 320×512，按 cover 居中裁切。隔离验证需同步改两处及锚点几何，用同一构图检查边缘和人脸。 | `static/index.html:3,34`，`static/player.js:3–8,396–400` |
| 并发和线程 | `gpu_lock` 串行渲染。未确认槽上限 2，槽位由播放确认释放。尾帧先执行，再并行音频检查与发布。OpenCV 通用线程设 2，`VideoCapture` 未显式设解码线程，当前转码命令未设 `-threads`。诊断 ASR 的 4 线程独立。 | `app/native_worker.py:52,72–75,106–125`，`app/pipeline.py:5–13,22–35`，`app/server.py:303–307`，`app/media.py:17,349–353`，`app/idle.py:34–36`，`app/native_asr.py:24–26` |

## 3. 本机新增实测，纯 CPU

### 3.1 原片尾帧解码线程

[pipe_tail.py:25–106](pipe_tail.py#L25) 使用本机 OpenCV 5.1.0、FFmpeg 后端、`CAP_PROP_HW_ACCELERATION=NONE`、进程低于正常优先级。每组从当前启动后的 320×512 原片取前 4 条，逐条顺序读到 EOF 核对保存的原始尾帧，再按 `CAP_PROP_POS_FRAMES=count-1` 跳转取帧。每种 `CAP_PROP_N_THREADS` 先预热一次，轮换顺序各测 3 次。全部 72 次解码帧和内存 PNG 回读后的 BGR 像素 SHA-256 与顺序读末帧一致。总耗时含打开、定位、读取、释放、内存编码 PNG，排除验证和磁盘写入。

| 原生帧数 | 每档 n | 1 线程 p50 / p90 ms | 2 线程 p50 / p90 ms | 4 线程 p50 / p90 ms |
|---|---:|---:|---:|---:|
| 107 | 12 | 78.97 / 86.47 | 57.47 / 59.94 | 46.78 / 48.57 |
| 124 | 12 | 88.89 / 107.48 | 67.23 / 73.15 | 52.92 / 60.60 |

见 [逐次数据](pipe_tail.csv) 和 [分项结果](pipe_tail.json)。三档中 4 线程的中位数最低，当前线上实测尾帧阶段中位约 45/48 ms，未证明在生产默认值上有净收益。

### 3.2 将尾帧提取并入发布转码

[pipe_split.py:30–82](pipe_split.py#L30) 选用本机 `releases/mobile-20261213-qa` 的一条 320×512、107 帧 QA 原片，输入 SHA-256 见 [pipe_split.json](pipe_split.json)。对照先用 OpenCV 4 线程取尾，再单独发布。试验组在 FFmpeg 中用 `split=2`，一路按现有 107→100 规则转码，另一路在丢帧和缩放之前以 `select='eq(n,106)'` 取原生尾帧，输出 BGR24 到内存。两路均在内存以 OpenCV 编码 PNG。低优先级、仅 4 个逻辑 CPU、FFmpeg 8.1.2 软件解码 2 线程、libx264 编码 1 线程、滤镜 1 线程。每种预热一次，四轮交替先后顺序。计入 MP4 写盘，未计入锚点落盘、健康检查和 ASR。临时媒体已自动清理。

| CPU 发布路径 | p50 ms | 最小至最大 ms |
|---|---:|---:|
| 先独立取尾，再转码 | 330.69 | 316.02–708.87 |
| 单次解码，同时分流尾帧 | 265.24 | 254.29–597.19 |

[四轮逐次数据](pipe_split.csv) 的串行减分流为 +436.10、+80.90、+61.73、−274.43 ms，配对差中位 +71.32 ms。正式对照的尾帧像素与既有 PNG 一致，两个预热和八个计时 MP4 的文件 SHA-256 也一致。初测编码 2 线程时尾帧一致，整片字节校验曾不一致，原因未定位，因而正式对照固定编码 1 线程。单片、后台优先级、极差较大且有一轮变慢，不能把 71 ms 直接从线上耗时中扣除。

**适合下一轮验证的实现**是把分流置于原生帧率转换、缩放、字幕处理之前，按实测帧数选择最后一帧，保留 `director.commit`、版本检查与失败回退。在 107、124 帧和三档目标宽高中分开验证 SHA-256、裁切几何、音频长度、p50/p90 与最后一帧一致性，另与并行提取尾帧的方案对照。当前 320×512 的分流代码没有覆盖宽画面裁切规则。

## 复核

在项目根目录运行 `.venv\Scripts\python.exe -B research\res-20261213\pipe_logs.py` 可重建历史表。把脚本名换为 `pipe_tail.py` 或 `pipe_split.py` 可在本机空闲时复测纯 CPU 项。均不调用项目服务。时间线前缀校验用于防止日志轮换后混入新样本，微测在检测到时间线增长时提前退出。
