# 原生 GPU 与 Python 剖析

[总报告](README.md) · [CPU 栈](cpu-flame.svg) · [GPU 阶段](gpu-flame.svg) · [实会话时间轴](timeline.svg) · [每个 CUDA 区间](gpu-events.csv) · [逐段 native](native.csv) · [分位数](native-summary.csv)

![GPU 阶段](gpu-flame.svg)

## 计时可信度

线上 EXE 与 tools/live-7-anchor/build/tela.exe 的 SHA-256 均为 `e0f32095b0e6fa32dc57089dfaa2d312ae23688015f80219c5d11b99bb49e0ec`。在独立临时目录复制现有 .lib 和 CLI 对象，使用相同 MSVC 14.38 编译参数，只重编 dit.cpp、codecs.cpp、pipeline.cpp，再链接为计时 EXE，SHA-256 为 `89640ffbd167d6f084af84a0cd2735ab7d301b02a854433bfd8f9a90a741dc1e`。没有改原始源树、安装文件或正在服务的进程。

- [构建脚本](instrument.py) 与 [计时头](events.h) 在原有完整 QKV、attention、out、MLP 范围内用同 stream 的 cudaEventRecord 标记起止。Graph off / qkv_chunk off。视频、音频分别包住解码调用。只在段末统一同步读取。区间包含 kernel、依赖和流上的空洞，不能当成某个 CUDA kernel 的独占时间。CPU 发射、内存带宽和 FP8 利用率没有从此推断。
- 另导出原生已有 prompt、sheet、guide、sound、refiner 和四次 step 计时。每段按 4 步 × 50 块 × 4 范围验证，无缺块。另有条件输入、视频和对白音频；12 段共 9,633 个区间。逐步求和与原生 HTTP dit_ms 差小于 0.002 ms。无声段没有音频区间。样本选 5 个 141→119 正常续段，首段及短段排除。
- 未插桩 Real 的 DiT 3.638 s，插桩 Timed 3.640 s，中位相差约 0.08%；解码约 1.408 s。短测不声称精确测出了探针开销。图用 5 段均值以保持可加性，表用 p50/p95。图中的条件编码按原生主机计时，其他主要区间取 CUDA Event。
- 系统有 Nsight Systems 2024.6.2 与 Compute 2025.1.1，py-spy 不在 PATH。先用系统 Nsight 和仓库已有 CUPTI 12.8 记录器。CUPTI 注册成功，约 3 万条 driver launch 记录，activity 没有有效起止时间。首次复制探针时 Windows 子进程重复复制已载入 DLL，发布首段超时回退，已把复制限制到主进程。CUPTI 轮次全部排除。绝不以启动次数充当时间。分步数据独立来自上述重链版。
- Python 端用标准库 cProfile 及 sys._current_frames 回放真实 release 函数。未附着 8870，画像限于 Web 媒体处理及 QC，未覆盖在线 ASGI 调度、远程 LLM 内部或 FFmpeg 子进程内部。SVG 用 Python 生成，临时目录经代理安装 resvg-py 0.5.0 做渲染检查，没有修改项目依赖。

## 原生时间账本

| 384×640，4 步长续段 | p50 ms | p95 ms |
|---|---:|---:|
|layout 行数，非 ms|10,752|10,753|
|输入与条件范围，含预备和 pack 等|615.48|647.04|
|其中原生 encode_ms|516.56|519.93|
|其中 prompt|503.12|505.97|
|sheet / guide|≈0|≈0|
|refiner，HTTP step_sum 未含|3.14|3.15|
|第 1 步|1096.11|1123.22|
|第 2 步|873.31|892.40|
|第 3 步|801.37|820.33|
|第 4 步|871.32|891.39|
|DiT|3640.34|3726.40|
|视频 VAE|1354.31|1356.08|
|音频 VAE|53.73|53.90|

使用纯 latent 前缀，没有将上一段视频再送 VAE encode。首段图片、跨尺寸 bootstrap、像素方案和加 ref 时此结论不再适用。不要把 0.52 秒条件时间全记到 VAE。相同角色和语义也不会自动命中文本磁盘缓存，见 [codecs.cpp](../../tools/live-7-anchor/native/src/models/h3/codecs.cpp) 的 encode_prompt_cached，key 与文本模型、精度、tokenizer、图像和 clip 等关联。输入区间与其他阶段嵌套。

| DiT 分项 | p50 / p95 ms | 均值份额 |
|---|---:|---:|
|MLP，含门控|1431.5 / 1480.6|39.5%|
|Attention，含 plan、重排与结束处理|1216.9 / 1231.8|33.3%|
|QKV|676.3 / 688.5|18.5%|
|输出投影|289.7 / 298.4|8.0%|
|步内剩余|28.2 / 28.5|约 0.8%|

第 1 步 dense 注意力均值约 493 ms，后三步分别 268 / 196 / 266 ms。QKV + 输出 + MLP 约 2.42 s，说明只优化注意力无法把 6.57 s 拉回 5 s。**灵敏度估算**以其他部分不变为前提，注意力时间降低 20% 省约 244 ms；三类线性计算时间降低 10% 省约 242 ms；视频解码降低 25% 省约 339 ms。不要把硬件吞吐提升百分数直接套到整段上。

## Spark 门槛复现

[设置](../../tools/live-7-anchor/native/src/plan/plan.h) 的默认 min_rows 是 12,288。[is_dense_step](../../tools/live-7-anchor/native/src/plan/make.cpp) 在总行数低于门槛、warmup 或不满足稀疏布局时选 dense。warmup 为 ceil(steps×0.2)，4 步只第 1 步固定 dense。Web 的 [engine.args](../../releases/latent-20261214-live/app/engine.py) 在启动 spark off 时不传三项稀疏参数。若只在 debug 切 on，便可能遗留默认门槛。

| 同一 dense 启动进程 | n | DiT p50 ms |
|---|---:|---:|
|Dense，关|6|4358|
|OnOnly，只传 on|5|4365|
|On4096，on + 4096 + 0.2 + 0.2|5|3635|

三臂重用文本、相同种子与起始场景，原生条件缓存会在后测命中。只比较 DiT。后两组的参数在 media.render 入参阶段叠加，早先落盘的 request 摘要不能用作实际 wire 证明，见 [matrix.py](matrix.py)。在线 native 历史按打印顺序与 384×640 / 141 帧、Anchor、耗时匹配，慢段集中在 dense 启动区间，最后一个 capture 在 Spark 启动区间，见 [精简日志](native-live.csv)。原生汇总精度有限，无唯一作业 ID 对齐，不能对每条历史作业作绝对断言。

建议在用户主动开 Spark 时，按当前引擎和会话值同时送 min_rows、topk、warmup，保留显式关闭。记录 effective rows、dense/sparse 步数、fallback reason、graph replay 数。不要把所有分辨率统一设成 0；也不要将约 0.73 s 的恢复收益再从已用 4096 的基准扣一次。

## 分辨率台阶

INT8 [VAE 计划](../../tools/live-7-anchor/native/src/models/h3/video_vae.cpp) 普通视频分块用 [256 像素](../../tools/live-7-anchor/native/src/models/h3/video_vae_config.h) 与 32 像素最小重叠。[split_tiles](../../tools/live-7-anchor/native/src/models/common/tile.cpp) 每轴最少块数为 max(1, ceil((L−32)/224))。2 块上限 480，3 块上限 704。320×512、384×640、416×672、448×704 和 480×704 都为 2×3；448×736 为 2×4，512×640 为 3×3。这解释了时间轴长度相同时，降到 320 节省很多 DiT、却几乎不省 VAE。实际仍取决于 tile batch、显存和帧数，应以逐点基准为准。

## Nsight Systems 复核到内核

![真实 CUDA kernel 火焰图](kernel-flame.svg)

[NVTX 范围](nsys-ranges.csv) · [逐内核相对时间](nsys-dit.csv) · [按名称汇总](nsys-kernels.csv) · [解析与绘图](nsight.py)

第二次采集成功。Windows Nsight Systems 2024.6.2 以 profile --trace=cuda,nvtx --sample=none --cpuctxsw=none --delay=14 --wait=all --export=sqlite 启动 lab.py NS2 384x640 的进程树。原版 EXE，四步 Euler，短提示。导出 SQLite 中 26,912 个内核都有正时长和唯一对应的 runtime correlationId，3 组 encode、12 组 dit_step、3 组 vae_decode。只保留相对时间和内核短名等分析字段，原始 nsys-rep 与 SQLite 在临时目录内。探针会给 nvidia-smi、FFmpeg 等子进程启动带来数秒延迟，因此 **NS2 的端到端耗时完全排除**。

去掉第一次无父段。两段续写有 8 个完整 dit_step，每步 50 次 linear→attention→linear→linear。根据 [dit.cpp](../../tools/live-7-anchor/native/src/models/h3/dit.cpp) 的非分块路径对应到 QKV、注意力、输出、MLP。用 runtime 启动的线程、时间和 correlationId 关联 GPU 实际开始/结束，未落入子范围的归 Other。每步单 stream，已检查每步内记录无时间重叠。两段每段 4,597 次，累计每段 3,569.2 ms，约为 NVTX 主机步时 3,591 ms 的 99.4%。第一步 862 次，后三步 1,362 / 1,012 / 1,361 次。最后一个 VAE 范围约 919 ms 没有内核记录，故不将其短记录当成解码提速。VAE 仍取五段 CUDA Event；顶层时间轴和 CPU 火焰图分别使用线上记录和无附加采集器的回放。

**按内核名**，gemm_int4_g256_kernel 1.291 s 和 gemm_swiglu_quant256_r32_kernel 0.913 s 合占 61.8%，同名可能跨多个投影，不要再加一次 MLP 成本。attend_dense 0.445 s，exact_sparse_fp8_kernel 0.317 s。后者仅占 8.9%，不能把降低 topk 当作按比例削减整个注意力。即使该内核耗时减半，上限也只有约 159 ms。两个大 GEMM 耗时若降低 10%，直接收益约 220 ms。**按计算阶段**，MLP 1.426 s、注意力 1.168 s、QKV 0.674 s、输出 0.287 s，其余 0.013 s。和独立计时版的排序一致。

若继续做 kernel 优化，应给 4090 的 G256 和 SwiGLU 各录一组固定行数的 Nsight Compute 计数器，包括 DRAM/L2 读写、Tensor Core 占用、寄存器与驻留；用目标长段的真实 10,752 行回放，再检查折叠 LoRA 后的精度和逐步漂移。本轮没有计数器证据来断言算力或带宽谁饱和。
