# 显存、驻留与文本复用

本节将本机文件头、历史运行日志、这次的整卡采样和源码推导分开。上游链接固定在 [Tela v0.5.19](https://github.com/sfumato-ai/tela/tree/v0.5.19)，行号按原始文件从 1 起算。研究脚本只解析本地文件，未启动推理或访问本地服务。

## 1. 同卡能否再开一份

**无法保证不影响线上。** [整卡采样](board.csv) 第 2–1001 行共 1000 点，约 200 秒，RTX 4090 总量 24564 MiB，已用 16398–16487 MiB，空闲 8076–8165 MiB，GPU 利用率 0–1%。这是设备级数据，包含桌面与其他应用。这批低负载样本不能给出任何一档的单段峰值。

- 同机 [Tela 启动日志](../../runtime/tela.stderr.log) 第 15–26 行记录 W4A4 缓存命中，50/50 块、11.9 GB 权重、启动时 arena 为 0。按十进制约 11349 MiB，仅同等全驻留权重已超过上述最大空闲量。启动信息取堆已用与映射字节，见 [pipeline.cpp 740–747](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/pipeline.cpp#L740-L747) 和 [banner.cpp 59–81](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/engine/banner.cpp#L59-L81)。
- 项目 [启动脚本 44–51](../../scripts/start.ps1#L44-L51) 调用 [启动保护 1–3](../../scripts/vram-guard.ps1#L1-L3)，阈值 10240 MiB。这是本项目的保护规则。Tela 有低预算流式模式，但另起进程会共享计算、传输和显存，且会改变驻留策略，无法代表原配置。即使单独给 6 GiB 预算，若恰用满，8165 − 6144 只剩 2021 MiB。
- 线上 [gpu_guard.py 7–12、62–83](../../releases/director-20261213-live/app/gpu_guard.py#L62-L83) 默认压力阈值 2048 MiB，只有本地 GPU LLM 模式才会退让，任一可用值低于 1024 MiB 或发生降级都可能暂停提交。[media.py 216–230](../../releases/director-20261213-live/app/media.py#L216-L230) 还检查队列和 `degraded_reason`。单个 serve 内部串行执行，见 [CLI 682](https://github.com/sfumato-ai/tela/blob/v0.5.19/docs/cli.md#L682)。本轮既未往线上插单，也未另开实例。
- 另约独占维护时段，保持一份同配置引擎、并发 1，先分别测整卡用量、空闲底值、编码/DiT/解码与前后状态。四档是否能装下需逐档验证。低预算、改量化、减少窗口或换 LoRA 各自另组，避免混入主表。

## 2. 实际模型与量化

[启动参数 1、7–8、51](../../scripts/start.ps1#L1-L51) 与 [运行日志 2–24](../../runtime/tela.stderr.log#L2-L24) 对照。[mem_summary.json](mem_summary.json) 的 `weight_files` 来自 safetensors 头，核对每个张量偏移与总长度，含路径、字节数、类型分布及头部 SHA-256。GiB 按 2³⁰ 字节换算。下面是**磁盘大小**，不可相加当显存。

|角色|本机文件或缓存键（省略 .safetensors）|GiB|使用方式|
|---|---|---:|---|
|DiT 源| `minimax_h3_fl2va_pruned_int8_convrot` |19.5302|主体 I8，运行时 `--quant dit=w4a4`|
|DiT 量化缓存| `1ea0734ea6604af6` |9.3932|日志第 15 行，命中读取 4.31 s，启动耗时单列|
|文本| `qwen32-int4` |13.7138| `--quant text=w4a8`，日志第 17 行为 host pinned，13.95 GB，槽位 243.3 MB|
|视频编码| `minimax_h3_video_vae_fp16` |4.8501|文件 F16，`--quant vae-video-enc=int8`|
|视频解码| `minimax_h3_video_vae_int8_convrot` |2.9538| `--quant vae-video-dec=int8`，第 18 行确认|
|音频| `minimax_h3_audio_vae_fp32` |0.5637|文件 F32|
|在线 LoRA| `minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16` |1.8218| `--lora …:1:fold`，624 个张量|
|8 步候选| `minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16` |1.8218|本机文件名无 `768p`，只核实存在及文件头，未加载|

[CLI 880](https://github.com/sfumato-ai/tela/blob/v0.5.19/docs/cli.md#L880) 列出默认与架构限制。INT8 源默认 DiT 为 INT8，当前显式 W4A4。视频编解码默认 INT8，文本默认 auto。4090 为 sm_89，可列入测试的包括 `dit=w4a4|w4a8|int8`、`vae-video-enc=int8|fp16`、`vae-video-dec=int8|int8:bf16|int4`，排除 Blackwell 专属 NVFP4/FP4。编码器 INT8 路径有 FP16 例外，见 [video_vae_encode.cpp 294–298](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/video_vae_encode.cpp#L294-L298)。`text=int4` 与 `text=w4a8` 选择不同枚举和默认权重，见 [options.cpp 80–95](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/options.cpp#L80-L95)。

4 步转 8 步须将 LoRA 作为实验变量，不能只改步数。折叠发生在权重量化前，[dit_weights.cpp 75–110](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/dit_weights.cpp#L75-L110)。缓存键包含折叠 LoRA、强度、文件信息与基座，[dit_quantize.cpp 397–402](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/dit_quantize.cpp#L397-L402) 及 [quantize.cpp 223–235](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/common/quantize.cpp#L223-L235)。应分别预热并记录命中。换独立预量化 INT4 检查点时 `:fold` 会被拒绝，可另测 `:branch`，见 [dit_weights.cpp 533–549](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/dit_weights.cpp#L533-L549)。不要把此改动解释为仅改激活位宽。

## 3. 预算、卸载和预取

|参数及默认|实际机制和验证方法|
|---|---|
|`--vram-budget auto`，当前 `18gb`|[parse.h 200–225](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/core/parse.h#L200-L225) 将 gb 解析为 GiB。[vram.h 12–31](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/common/vram.h#L12-L31) 和 [vram.cpp 97–101](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/common/vram.cpp#L97-L101) 取 CUDA 与可用 NVML 空闲值的较小者，加本进程可复用映射量，再受预算减 450 MiB 限制。另扣原值 1/16，范围 128–512 MiB 和阶段固定量。18 GiB 在硬件余量充分、阶段固定量为零时给规划器最多 18432 − 450 − 512 = 17470 MiB。不能把它当成独占预留。|
|`--ram-budget auto`，当前 `64gb`|[engine.cpp 120–131](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/engine/engine.cpp#L120-L131)、[mem.cpp 617–625](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/core/os/mem.cpp#L617-L625) 以预算减进程私有驻留量限制主机可用量。[os.h 152–163](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/core/os.h#L152-L163) 在 64 GiB 档保留 4 GiB，按额外需求和可锁页量选择锁页、普通内存或磁盘。Windows 默认锁页上界在此档为 32 GiB，[mem.cpp 820–830](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/core/os/mem.cpp#L820-L830)。|
|`--preload-codecs`，serve 缺省 on|通用环境默认 off，[CLI 924](https://github.com/sfumato-ai/tela/blob/v0.5.19/docs/cli.md#L924)。serve 无显式参数时注入 on，[render_spec.cpp 902](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/apps/tela/render_spec.cpp#L902)。实际能否保留由 [codecs.cpp 298–330](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/codecs.cpp#L298-L330) 动态判断。查看 `preload_requested`、`aux_resident`、`aux_tier`、`degraded_reason` 及 `aux_evictions` 增量。|
|`--residency keep`，另有 `park`|[profile.cpp 103](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/gpu/profile.cpp#L103)、[pipeline.cpp 541–542](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/pipeline.cpp#L541-L542) 说明常驻服务可在段后停放堆。即使 keep，[ensure_vram 926–959](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/pipeline.cpp#L926-L959) 仍可能让分支或部分主堆回主机。[dit_sampler.cpp 845–886](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/dit_sampler.cpp#L845-L886) 按工作区和环形缓冲等选择流式块数。看 `heap_parks`、`streamed_blocks`、`ring` 与 `resident`。|
|编解码预取，内部调度|[pipeline.cpp 526–539](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/pipeline.cpp#L526-L539) 在 DiT 前发起异步预取，DiT 未全驻留用 2 线程，否则 4 线程，DiT 后再执行解码。[codecs.cpp 1066–1106](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/codecs.cpp#L1066-L1106) 跳过已加载阶段、视频 INT4 解码器及主机预算不足的预取。2/4 是加载线程数，不能当成并行解码任务数。|
|编码重叠，内部调度|[cache.cpp 284–294](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/cache.cpp#L284-L294) 要求 prompt 和至少一项媒体条件同时缺失。[codecs.cpp 496–508](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/codecs.cpp#L496-L508)、[1055–1057](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/codecs.cpp#L1055-L1057) 还要求文本驻留、未启用 GPU 节流、可用显存足以容纳两者加 512 MiB。看 `overlap_encode`。|
|`--cuda-graph`|本机下述 668 条均为 `OFF(disabled)`。自动模式阈值 16384 总行，[graph.h 20](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/common/graph.h#L20)。节流、流式块、动态布局、部分复用路径和非 dense 步都可能挡住捕获，[dit_graph.cpp 178–211](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/dit_graph.cpp#L178-L211)。应按日志区分捕获、回放和禁用原因。|

上述预算、量化、LoRA、编码缓存、预加载、驻留和图开关不能经普通 HTTP 请求改写，见 [engine/options.cpp 260–289](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/engine/options.cpp#L260-L289)。测试需在隔离服务启动时指定。

**峰值陷阱**　`[tela:perf] vram_plan.peak_mib` 将保留的主堆、分支堆、arena 容量、附加空间和 450 MiB 上下文估值相加后截断，[dit_sampler.cpp 999–1004](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/dit_sampler.cpp#L999-L1004)。另一个 `out.peak_bytes` 取两个阶段的堆映射与 arena 容量之和的最大值，[pipeline.cpp 541](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/pipeline.cpp#L541)、[798](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/pipeline.cpp#L798)。这些均不能代替板卡采样。历史健康快照前后值也不能还原中间峰值。

健康记录中的 `vram_free_mb` 和 `vram_total_mb` 由 [http.cpp 64–70](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/apps/tela/serve/http.cpp#L64-L70) 调用 CUDA 即时查询并右移 20 位，再由 [routes.cpp 337–347](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/apps/tela/serve/routes.cpp#L337-L347) 输出，单位实际为 MiB。可与 [history.csv](history.csv) 的 `before_free`、`after_free` 交叉核对，不能把前后差为零当作段内新增占用为零。板卡采样用 NVML，两个接口的绝对值不要求相等。

## 4. 四档的工作量变化

[几何推导表](mem_geometry.csv) 只计算单窗**目标视频部分**，不是推理跑分。显式 `frames=100` 对齐到 107 帧，latent 时间长度 32。124 帧对应 37。四档宽高都是 32 的正倍数，见 [geometry.cpp 79–91](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/geometry.cpp#L79-L91)、[219–226](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/geometry.cpp#L219-L226)、[258–282](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/geometry.cpp#L258-L282)。

|宽×高|面积倍数|目标视频 token，100 请求 / 124 请求|每个关键帧另加|空间编码 / 解码块数|100 请求下单个 FP32 视频 latent，MiB|
|---|---:|---:|---:|---:|---:|
|320×512|1.00|5120 / 5920|160|6 / 6|1.875|
|384×640|1.50|7680 / 8880|240|6 / 6|2.8125|
|448×640|1.75|8960 / 10360|280|6 / 6|3.28125|
|512×640|2.00|10240 / 11840|320|9 / 9|3.75|

- 目标 token 数等于时间长度 × 宽/32 × 高/32。每个 latent 位置 24 通道，空间降采样 16，patch 为 2。[config.h 14–15](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/config.h#L14-L15)、[pack.cpp 28](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/pack.cpp#L28)、[552–553](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/pack.cpp#L552-L553)、[911–955](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/pack.cpp#L911-L955)。还需另计文本、音频、参考图/视频、关键帧、工作区等。单个 latent 的大小不代表激活总量。
- 空间 tile 尺寸上限 256，编码/解码最小重叠 64/32 像素。[video_vae_config.h 15–18](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/video_vae_config.h#L15-L18)、[编码 34、102–103](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/video_vae_encode.cpp#L102-L103)、[解码 43、215–225](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/video_vae.cpp#L215-L225)、[tile.cpp 17–38](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/common/tile.cpp#L17-L38)。按输出画布计算，实际参考图编码用自身拟合尺寸。448→512 宽时，两块最多覆盖 448/480 像素，故每轴块数从 2×3 变为 3×3。解码器还可按预算调批量、切片和权重驻留，见 [video_vae.cpp 615–650](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/video_vae.cpp#L615-L650)。此处仅指出应单独复核 512 档的 decode_ms 与显存，不能据块数推算时间。
- 窗口参数与输出帧数分开。多窗以 [pack.cpp 757–783](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/pack.cpp#L757-L783) 和 [809–816](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/pack.cpp#L809-L816) 对齐，单窗能装下且未强制分窗时不发生跨窗融合，[958–990](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/pack.cpp#L958-L990)。线上 [latent.py 12–20、92–96](../../releases/director-20261213-live/app/latent.py#L92-L96) 另有整段 124 帧、22 帧重叠与 `warmup:2:22` 设置，不能把多窗参数套给单段首窗。

## 5. 日志中的文本重算和驱逐

[Tela 运行日志](../../runtime/tela.stderr.log#L1-L26) 固定到第 13234 行，原始字节前缀 SHA-256 在 [统计文件](mem_summary.json)。[逐条索引](mem_runtime.csv) 保留完成的 668 条 `[tela:perf]`，不包括仅有编码或调度记录的片段。16 条前面未见独立 schedule 行，以 `steps=0` 记作未知。跨多个客户端和设置，仅按日志字段统计，不按客户端、采样器或精确宽高归因。

|文本路径|日志组合|仍运行文本编码|条数|整个 enc 阶段中位，s|
|---|---|---|---:|---:|
|full| `cache prompt=miss` + `text_encoder prefix=miss` |是|584|0.63|
|KV| `cache prompt=miss` + `text_encoder prefix=hit` |是，仅复用前缀|43|0.54|
|L2| `cache prompt=miss` + `text_encoder prompt_cache=hit` |否，从磁盘取 prompt|31|0.07|
|L1| `cache prompt=hit` |否，命中进程缓存|10|0.00|

`--encode-cache` 通用默认开启，见 [engine/options.h 50](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/engine/options.h#L50) 及 [解析 181](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/engine/options.cpp#L181)。L1 的 prompt 键对当前非 remake 路径包含文字、画布、帧数、参考及关键帧摘要。更换首帧或台词就可能使其失效。L2 单独按模型、精度、图像和文本等生成键，命中时直接返回，前缀命中则仍调用编码器。见 [cache.cpp 113–146](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/cache.cpp#L113-L146)、[272–333](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/cache.cpp#L272-L333)、[codecs.cpp 442–466](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/codecs.cpp#L442-L466) 及 [775–793](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/codecs.cpp#L775-L793)。整体 `cache_hit` 汇总多项条件，单看 false 会漏掉 L2 命中。切勿以重复同一台词命中 L2 的数字预测新台词。

- 627/668 仍做文本推理，561/668 出现 `overlap_encode=ON`。668 条均为 `text_evictions=0`、`heap_parks=0`、`streamed_blocks=0/50`。这只说明对应计数器没有记录事件。文本模型驱逐与文本重算是两件事，计数点见 [codecs.cpp 602–616](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/codecs.cpp#L602-L616)。
- 作为完整性校验，明确 4 步、0.16 MP、输出 4.5 s 的 30 条记录中，25 次 full、4 次 KV、1 次 L2。enc/dit/vae/total 的各自中位为 0.63/2.24/1.12/4.17 s，全部 `peak_mib=14474` **规划值**。0.16 MP、4.5 s 均为舍入字段，未据此认定尺寸或 sampler。
- [pipeline.cpp 396–411](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/pipeline.cpp#L396-L411)、[492–553](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/models/h3/pipeline.cpp#L492-L553) 和 [perf.cpp 85–104](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/src/core/perf.cpp#L85-L104) 说明 total 为引擎内计时，enc 包含其他条件编码，精度 0.01 s。0.00 s 表示打印舍入。样本输入和重叠状态不同，各组差值不能直接作为优化收益。

## 6. 本机历史量化对照

[旧探针 13–24](../../scripts/optimize_probe.py#L13-L24) 每组含 8 种输入，512×320 横屏、124 帧、4 步、CFG 1，覆盖单/双锚、外部音频或无外部音频、台词变化和缓存命中。[逐条表](mem_archive.csv) 核过各组 `health-before.json`、`results.json` 与独立日志，均为本机 RTX 4090、Tela 0.5.19。下表是每组 8 种输入的中位数，**不计入本轮要求的各档同配置重复**。

|历史目录|文本文件|需文本推理|驱逐 / 停放次数¹|流式块/50|DiT 中位 s|job.tela.wall_ms 中位，折合 s|
|---|---|---:|---:|---:|---:|---:|
|[int8](../../evidence/optimization/int8/tela-full.log#L15-L23)|旧 INT8|4|4 / 7|14|3.270|10.626|
|[resident-int8](../../evidence/optimization/resident-int8/tela-full.log#L15-L23)|旧 INT8|0|0 / 7|14–15|3.275|6.361|
|[w4a4](../../evidence/optimization/w4a4/tela-full.log#L15-L23)|旧 INT8|0|1 / 0|0|2.600|4.787|
|[text-w4a8](../../evidence/optimization/text-w4a8/first-cold.log#L1-L20)|qwen32-int4|4|0 / 0|0|2.600|4.896|
|[final](../../evidence/optimization/final/first-cold.log#L1-L20)|qwen32-int4|0|0 / 0|0|2.600|4.381|

¹ 分别为发生过 `text_evictions` 和 `heap_parks` 的段数。旧 INT8 两组启动时都只驻留 38/50，实际 perf 又有变化。即使目录名带 resident，[历史健康记录](../../evidence/optimization/resident-int8/health-before.json#L7-L20) 仍为 `host_ram_insufficient`，8 条文本均已命中 L1/L2。[w4a4 组启动后第 40 行](../../evidence/optimization/w4a4/tela-full.log#L40) 也曾因可用主机 RAM 3.48 GiB 降级。最后两组仅按归档目录和已核验文本文件标识，不从目录名反推其他未留档启动参数。各组缓存、预算与输入条件存在差异，不给出量化的独立提速比例。下一轮先保留本机 50/50 驻留配置，分辨率逐档跑完后再单变量测 W4A8、VAE INT4 或图捕获。

## 复核

在仓库根执行 `& .\.venv\Scripts\python.exe -B .\research\res-20261213\mem_audit.py`，只需 Python 标准库。会重建本目录的三个 `mem_*.csv` 与 `mem_summary.json`，依赖原日志前缀、上述权重头与历史归档。如服务日志已轮换，请先核对 SHA-256。该脚本不导出提示词，不加载模型张量，不运行任何服务。
