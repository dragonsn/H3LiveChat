# CUDA、Tela 与节点更新

[总报告](README.md) · [首查 GitHub](heads.json) · [12:11 复查](heads-final.json) · [最新 Git 差异](git-final.txt) · [Git 图、冲突与提交](git-compare.txt) · [隔离探针](upstream.py) · [计时结果](upgrade-summary.csv)

**北京时间 12:11 二次核对。** sfumato-ai/tela 的最新 release 仍为 [v0.5.22](https://github.com/sfumato-ai/tela/releases/tag/v0.5.22)。10:46 初查的 main 为 26ccc09，复查时已到 [bc60a04](https://github.com/sfumato-ai/tela/commit/bc60a04d2f93edfbf2989fe5175d3806eab4d3e1)。[PR 410](https://github.com/sfumato-ai/tela/pull/410) 修正 install.ps1 与 install.sh 对 NVIDIA 新版 CUDA UMD Version 字样的检测。本机报告就是这个形式，使用安装器时应跟进；对已经编译好的内核没有加速作用。到当前 main 上游多 117 提交，相对 .19 有 663 个文件变更；再次 merge-tree 仍有 7 个冲突文件。节点和自有 fork HEAD 不变。此报告为两次现场查询，没有更改 GitHub 订阅或创建后台任务。

## 版本证据

本机 RTX 4090 是 [Ada SM 8.9](https://developer.nvidia.com/cuda/gpus)，WDDM 610.88，cuDriverGetVersion=13030，即驱动 API 13.3。PATH 中 nvcc 12.8.93。当前 live7-anchor EXE 的 --version 为 sfumato tela 0.5.19 (abi v5)，dumpbin /dependents 列出 cudart64_12.dll 和 cublasLt64_12.dll。同目录 CUDART64_128_90.DLL 文件版本尾号 12080，调用 cudaRuntimeGetVersion 返回 12080。**实际运行时 CUDA 12.8**。驱动显示的 CUDA 上限不能代替用户态库版本。

0.5.22 两个 Windows 官方包已按 [发布页](https://github.com/sfumato-ai/tela/releases/tag/v0.5.22) 的 SHA256SUMS.txt 比对。cu128 压缩包 SHA-256 为 `d1a76a8dd03153e77204ad98838e58db03e4f537abde2073e8d00485f54ab1d5`，cu134 为 `7de7cda1ccf16f6b56bc30c4e139a428a7bb791be1f83a6e863446692374efbc`。cu128 EXE 直接依赖 cudart64_12、cublasLt64_12；cu134 的直接依赖表有 cublasLt64_13，未见 cudart64_13。随包的 CUDART64_134_92.DLL 文件版本尾号 13040，包名、编译器、运行时查询和驱动 API 必须分别记录。目录中既有的 environment.json 是单进程 DLL 探测，不能只凭它给 cu134 EXE 定版本。

每个包另开干净进程执行 doctor --json 和 DLL 查询，[选取的原始字段](versions.jsonl) 同时保留 EXE SHA-256。

| 包 | doctor 版本 / ABI | build.cuda_toolkit | l2_hints | runtime_version / DLL 查询 | driver_version |
|---|---|---|---|---|---|
|live7-anchor|0.5.19 / 5|12.8|false|12080 / 12080|13030|
|官方 cu128|0.5.22 / 5|12.8|false|12080 / 12080|13030|
|官方 cu134|0.5.22 / 5|13.4|true|13030 / 13030|13030|

两个官方包均标明目标架构 86、89、120。**cu134 是 13.4 编译，机器上报告 13.3 运行时。** [NVIDIA CUDA Runtime API 13.4](https://docs.nvidia.com/cuda/cuda-runtime-api/cuda_runtime_api/group__CUDART____VERSION.html) 对 cudaRuntimeGetVersion 的说明明确指出从 13.0 起 Windows 会使用显示驱动所带运行时。单独进程查询也复现了 13030，不能把这个数字解释成拿错了包。[实测加载模块](official-modules.csv) 显示 cu134 的运行进程加载应用目录的 cublasLt64_13.dll 和系统的 nvcudart_hybrid64.dll（尾号 13030）。

[NVIDIA 兼容性表](https://docs.nvidia.com/deploy/cuda-compatibility/latest/minor-version-compatibility.html) 给出 CUDA 13.x 同大版本最低驱动 580；610.88 落在范围内。仍需实际运行本架构机器码，PTX JIT 或要求更新驱动的特性可能失败。现有 12.8 工具链可以用于第一阶段重对齐；编译 13.4 分支要旁装独立 Toolkit 与 matching cuBLAS，重建并检查 sm_89、编译日志和所载模块。仅替换 DLL 无法产生新编译器的设备代码。

## 对 4090 有用的条目

| 项目 | 建议和证据 |
|---|---|
|[L2 cache hints](https://github.com/sfumato-ai/tela/blob/v0.5.22/native/src/kernels/common/l2.cuh#L8-L15)|按 CUDA 编译器 ≥13.4 宏开启；cu128 路径不生成这些 hint。能否降低访存开销要看命中率和实际内核，包间差异不能全部归给它。|
|[PvFp8 调度](https://github.com/sfumato-ai/tela/blob/v0.5.22/native/src/kernels/attn/dense.cu#L793-L800) 与 [PR 316](https://github.com/sfumato-ai/tela/pull/316)|4090 可以走 mma_fp8，dense kernel 按每 SM 可用共享内存选 4 warp×2 stage 等配置。2 CTA 指满足资源条件时每 SM 的驻留，不是承诺 2 倍，也不要求 4090 支持 Blackwell 的 FP4 指令。当前 4 步只第 1 步 dense。该步注意力约 0.49 s，即便耗时降 20%，整段只省约 98 ms。|
|[Graph](https://github.com/sfumato-ai/tela/blob/v0.5.22/native/src/models/h3/dit_graph.cpp#L165-L182) 与 [defer_sync](https://github.com/sfumato-ai/tela/blob/v0.5.22/native/src/models/h3/dit_sampler.cpp#L1221)|0.5.19 已有延后同步路径。新版仍可能因 reblock、复用、动态布局、非全驻留而放弃某步 capture。看实际 replay 次数，按尺寸、音频、模板和 cache 状态分别预热。当前 fork 的 Auto 十次均 OFF(spark_reblock)，不能计入收益。|
|[Spark 新指标](https://github.com/sfumato-ai/tela/pull/257) 与 [重排开关](https://github.com/sfumato-ai/tela/blob/v0.5.22/docs/cli.md#L763)|中心化 query 协方差影响块选择，值得对比发丝、暗部和身份漂移。新版本 reblock-reuse 默认 on。上游明确提示少步原生多窗口可能丢主体，先用 off 做迁移基线。H3 的独立 HTTP canvas 链与原生 --window-frames 不同，不能照搬上游质量或 1% 耗时。|
|[FP16 decoder](https://github.com/sfumato-ai/tela/pull/389) 与 [WDDM 驻留](https://github.com/sfumato-ai/tela/pull/405)|FP16 适合作为同 latent 画质参考。当前引擎校验只接收 int4/int8，需要新选项和权重发现。新版内存保护可能改变 18 GB 下的驻留，须比对 50/50、text eviction、pin、shared GPU memory。FP8 attention 与 FP16 VAE 是不同开关，CLI 未列 FP8 视频 decoder。|
|[NVFP4、校准与分层精度](https://github.com/sfumato-ai/tela/blob/v0.5.22/docs/cli.md#L835-L844)|原生 NVFP4 快路面向 Blackwell SM120/121。4090 保留 W4A4，不能把当前 int4 和 NVFP4 当同一种数据格式，不计新卡跑分。|
|[3D Conv、SelfLift](https://github.com/sfumato-ai/tela/blob/v0.5.22/docs/cli.md#L513-L540) 与 [音频状态修复](https://github.com/sfumato-ai/tela/pull/313)|3+1 可把前 3 步留在低分辨率，最后一步提升空间网格，需验证同一 seed、音频状态、shift、上下文掩码和尾部几何。主链若直接把高分辨率尾传给低分辨率下一段，当前 handoff 会 bootstrap。应试保留低网格父尾、在显示分支做 lift，或显式变换 7 格并验证下一段；DCT、普通 resize 或错位重采样都不能默认保身份。RelayVSR x4 只放在异步高清回放候选。|
|[--extend](https://github.com/sfumato-ai/tela/pull/327)、[--ref](https://github.com/sfumato-ai/tela/pull/273)、[refmods](https://github.com/sfumato-ai/tela/pull/325)、[--dial](https://github.com/sfumato-ai/tela/pull/287)|优先核对 --extend 的 A/V 锚点、5+17k / 39+51k 与 :soft 语义，不能假设会跳过像素 VAE encode 或兼容 h3-tail。:match/:max 可固定参考尺度，refmods 可试缓存稳定角色参考；dial 需要与模型匹配的方向向量，控制表现不保证身份。|
|[main 新增 Spectral Tracing](https://github.com/sfumato-ai/tela/blob/26ccc09aeae3b52ba7fee9e975d3d07d3bfc1922/docs/cli.md#L1088)|0.5.22 后的 main 已有 --spectral，各步调整 latent 尺寸。该提交明确不兼容 canvas、mask、extend、window、latent-upscaler，支持 Euler 但未列 euler_ancestral。仅列为无父首段的后续试验，不能拿来加速当前交接。|

## 分叉代价与迁移顺序

[dragonsn/tela](https://github.com/dragonsn/tela/tree/h3livechat) 远端 h3livechat 指向 0cb92fe，经 ls-remote 与临时副本 HEAD 核对。共同基线 1210246 即 v0.5.19。fork 多两个提交，7eea780 运行补丁和 0cb92fe 文档，合计 13 文件 +132/−3。以 Git 可达提交计，v0.5.20、.21、.22、main 各多 36、95、114、117；[.19 到 .22](https://github.com/sfumato-ai/tela/compare/v0.5.19...v0.5.22) 为 652 个文件 +54,479/−11,588。v0.5.22 的 tag 对象 dd43faf 解引用为 49afb35。main 另有 CI 8762633、Spectral 26ccc09 和安装器修复 bc60a04。

临时副本用 git merge-tree --write-tree --name-only HEAD v0.5.22 及 up/main 模拟，两个目标都报告 **7 个文件冲突**。这只是三方合并预估，逐提交 rebase 仍可能不同。serve 的 render_spec.h、http.cpp、jobs.cpp、routes.cpp，以及 stages.h 要人工迁移，chunked.cu 和 wgemm.cu 两个要复核；旧 kernel diff 一处模板参数、一处缩进，先用新版实现跑编译与回归，避免覆盖新调度。另有自动合并的 internal.h、pack、inpaint、encode 与新增 latent_tail.h 也要处理 [命名空间改名](https://github.com/sfumato-ai/tela/pull/279)。**Git HEAD 没包含线上全部 Anchor**，还需对照 [私有 Tela 补丁 `anchor-native.patch`](../../patches/README.md) 和 tools/live-7-anchor/native。仅迁移 fork 会漏 capture、统计和渐入路径。ComfyUI 插件版本和 Web EXE 两条发布线独立。

| 阶段 | 人工粗估 | 验收 |
|---|---:|---|
|0.5.19 合同冻结|0.5 人日|冻结 hash、serve payload、旧 marker、分辨率变化、取消与重连样例；留存基准二进制作为回退|
|.22 cu128 先对齐|1–2 人日|独立工作树和端口，小补丁分成 API、原生前缀、Anchor 三层；处理命名空间、serve 返回结构及 Windows 编译|
|.22 cu134 与长链|1–2 人日|独立 bin 与库、冷启动和缓存预热；同父 20 段以上、待机切换、音频和曝光复测；再开 graph 和 Spark 变体|
|灰度前|0.5 人日|比较首帧、p95、断流、显存与漂移，保留双版本并验证回退。此轮不灰度|

合计约 3–5 人日，属于正常开发环境下的工程量判断，不是编译实测。固化 `-o latent`、`X-H3-Tail: 7`、`variant=h3-tail`、`X-H3-Anchor: capture`，验证 F32 [24,7,H/16,W/16]、父摘要和元数据，冻结前 7 位逐值不变，音频 quiet 前缀只裁一次。要求 90/107/124/141 → 68/79 或 85/100 或 102/119 的组合、切镜清锚、失败后父链未推进、错误/取消不可发布，以及 Range 与 fMP4 一致。官方二进制即使 ABI v5 一致也不能直接换入。

## ComfyUI-Mie-Tela

[仓库](https://github.com/MieMieeeee/ComfyUI-Mie-Tela) 的 HEAD e305161，pyproject 0.19.3，提交时间 12 月 15 日北京时间 16:37。GitHub releases/latest 在检查时为 404，用提交和仓库版本交叉确认。

- [0.19.3](https://github.com/MieMieeeee/ComfyUI-Mie-Tela/commit/e305161) 与 [0.19.2](https://github.com/MieMieeeee/ComfyUI-Mie-Tela/commit/81b2cc5) 提供本地 runtime 选择、持久化与变更前确认。适合建独立 ComfyUI 对照，不让它自动接管 Web fork。
- [0.19.1](https://github.com/MieMieeeee/ComfyUI-Mie-Tela/commit/e831ffc) 做驻留诊断、回退解释和 replay 参数、LoRA 顺序一致性。建议借用这些诊断字段；[0.19.0](https://github.com/MieMieeeee/ComfyUI-Mie-Tela/commit/a0bd0e4) 多 LoRA 管理可以用于角色与风格解耦实验，先固定 fold 顺序。
- [0.18.2](https://github.com/MieMieeeee/ComfyUI-Mie-Tela/commit/1f3c8d8) 音频 latent 取最近 40 Hz tick、124 帧复用 207 个音频位置，适合检查跨段音画裁剪。已有 Web 只传视频 tail，不能直接省掉每次新对白的音频生成。[0.18.1](https://github.com/MieMieeeee/ComfyUI-Mie-Tela/commit/4fc5a71) 回放关闭 codec preload 值得独立测冷驻留，不改变前台连续生成默认。

[watch.py](watch.py) 从 GitHub 查询 HEAD 与最新发版，比较本次记录并打印 JSON；不写 Git 引用，不改 Watch 设置，不设后台轮询。节点没有独立 release 时查 commits/HEAD。

## 实测边界与工具链收益

[逐条 HTTP](upstream.jsonl) · [分位数](upgrade-summary.csv) · [实际 decoder 与 Graph](up-launch.csv) · [MP4 摘要](up-checks.csv) · [原生输出指标](up-quality-summary.csv)

用原 fork 与两个官方 Windows 包分别启动 19876，同主机、同双 fold LoRA、同 FL2VA、同 W4A4 / W4A8、18 GB 预算，固定 seed 44，6 条有声台词，euler_ancestral 四步、Spark 4096 / 20% / 20%，encode_cache off，每组第一条预热后保留 5 条。**无父段 124 帧 384×640**，没有 h3-tail、Anchor、Web 转码或后处理。HTTP 从提交到完整读取 MP4，约每 40 ms 轮询，验证画幅、124 帧和单音轨。耗时不能直接当成 141→119 的续写延迟。0.5.22 除显式 reuse 组都关闭 spark-reblock-reuse。各版本按顺序运行，系统繁忙程度和散热未受控，毫秒级差异只作描述。

|组别|HTTP p50 / p95 秒|DiT ms|解码 ms|峰值 p95 MiB|观察|
|---|---:|---:|---:|---:|---|
|fork .19 cu128|5.320 / 5.325|3113|1263|16764|公共 API 基线|
|.22 cu128|5.336 / 5.359|3183|1275|16762|同为 Toolkit 12.8|
|.22 cu134|5.352 / 5.604|3169|1272|16850|L2 hints 开，I/O 有 597 ms 离群点|
|cu134 + Graph auto|5.327 / 5.362|3172|1277|16849|6/6 OFF(spark_reblock)|
|cu134 + reblock reuse|5.334 / 6.411|3122|1291|16848|末条 I/O 1.218 秒，系统同时变慢，不能归因给重排|
|cu134 + FP16 VAE|7.400 / 7.561|3215|3269|19160|实际加载 FP16 权重，50/50 驻留|
|cu134 + 原生 3D 3+1|5.123 / 5.155|2523|1275|16762|320×512 起步，最后到 384×640|

两版官方包的 6 对 MP4 字节完全相同。cu134 对 .22 cu128 的 DiT 只少 13 ms（约 0.4%），HTTP 中位反多 16 ms。对当前 fork，cu134 公共请求中位多 32 ms。只因换工具链而承诺的加速应按 **0** 预算。新版 PDL 在 sm<90 显示 OFF，基础组全 50/50 驻留。reblock 开启对 .22 cu134 的 DiT 少约 47 ms，约 1.5%，全程中位只差 18 ms，需先看多段长链质量。


## 引擎升级怎样影响画面

[原生画面抽样](up-quality.csv) · [按输出汇总](up-quality-summary.csv) · [测量代码](up_quality.py)

- 同输入 cu134 和 cu134-auto 也有 6/6 份文件相同。以 cu134 为参考，每 8 帧采样，按各片归一化平均人脸向量比较同一条台词，再取 5 段中位。fork 对 cu134 为 0.869，灰度 MAE 12.30。新旧版本生成轨迹会变，同一种子也不构成旧场景的精确延续。换版本要在镜头边界切换或重新验证父尾。
- 开 reblock-reuse 的 6 份文件全变，5 个正式样本检出 80/80，和关闭时对照余弦 0.920、灰度 MAE 5.76。这不是同一条父链，不能从单段检出率判断长期是否丢主体。0.05 s 量级的收益不足以省掉长链回归。
- FP16 对 INT8 的同输入对照余弦 0.997，灰度 MAE 1.07，E100 为 7.754 / 7.756，σ 为 87.11 / 87.14。两边均 80/80 检出，FP16 约多花 2.05 s 和 2.26 GiB。用它评估暗部和纹理，暂不推荐进入互动主链。
- 3+1 用本机 minimax_h3_latent_upscaler_3d_bf16.safetensors。5 个正式样本的算子计时中位 436.4 ms，DiT 少约 646 ms，整段净省约 230 ms（4.3%）。升格没有免费得到 646 ms。原生输出仍为 124 帧和 1 条音轨，未验证口型。检出从 80/80 降到 32/80，样本 1、3、4 各 0/16。查看各片两秒处，主体躯干仍在，眼鼻等已在上边缘之外。不要按仅有的两条检出记录得出保身份结论。这是上游所称的 SelfLift Split，用 3D 卷积权重和 3+1 步数，不可与 --window-frames > 0 联用。未测独立 refine 或 upscale-only。

### 放大器是否导致裁脸

作了三组补测。保持同样台词、seed、最终画幅、模型与服务参数，分别以 320×512、288×480 直接生成，并对比各自 3+1 的结果。每组 5 个热样本，共 80 个抽样帧。[同起点对照](lift-pairs.csv) · [代码](lift_pairs.py)

|生成路径|HTTP p50 / p95 秒|DiT / 解码 ms|人脸检出|各条检出帧|
|---|---:|---:|---:|---|
|384×640 直接生成|5.352 / 5.604|3169 / 1272|80/80|16、16、16、16、16|
|320×512 直接生成|4.258 / 4.290|2156 / 1273|32/80|0、16、0、0、16|
|320×512 → 384×640|5.123 / 5.155|2523 / 1275|32/80|0、16、0、0、16|
|288×480 直接生成|3.530 / 3.545|1797 / 912|80/80|16、16、16、16、16|
|288×480 → 384×640|4.873 / 5.080|2247 / 1274|80/80|16、16、16、16、16|

**裁脸不能直接归因给放大器。** 同一组台词在 320 起步时即使不放大也出现完全相同的漏检模式。等比例 288×480 的 3+1 比直接生成 384 省约 0.48 s，约 9%。正式样本升格算子中位 435 ms。288×480 的宽高比与目标一致，且解码小图只需 2×2 块。升格后仍需 2×3 块。对照同时改变了初始像素数、噪声网格和画幅，不能据此确定是比例还是随机轨迹起作用。

**人脸可见不代表身份相同。** 288 直出与其同条件 3+1 的脸向量余弦中位只有 0.517，对原生 384 为 0.537。它们是不同扩散路径，没有强制共用起始人物，不能把这些分数当作真人身份恢复率。下一轮在迁移后的 fork 上用同一干净图锁定人物，先试等比例低网格生成、保持低网格尾、显示分支再放大。每段做两次完整生成或发生跨尺寸 bootstrap 都会失去这点速度收益。
