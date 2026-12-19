# 二次采样的定义和复现实验

[返回本轮记录](README.md) · [首帧与提示](../prefixstream-20261217/inputs.json) · [主测五段](../prefixstream-20261217/README.md) · [36 段对照](../prefixstream-36-20261217/README.md)

## 查到的社区做法

- [LongTake 的 Refine](https://github.com/mark9009/ComfyUI-H3-LongTake#h3-longtake-refine-second-pass) 在完成的一采片段上做部分去噪，保留原始音频，可锁住已细化的上一段末尾。其常见配置同时提高分辨率，还可加人脸和图片参考。
- [JZL 使用说明](https://github.com/wjluoxiao/ComfyUI-JZL-MiniMax-H3/blob/main/docs/USAGE.md) 将一采和二采的调度或自定义 σ 分开配置。两遍可共用种子，并提供 latent 放大选项。[SequenceForge 的自定义 σ](https://github.com/bingling360/ComfyUI-minimaxH3-SequenceForge#26-custom-sigmas-distilled-loras) 也区分完整一采与从较低噪声开始的细化。
- [T8 双采接缝记录](https://github.com/T8mars/comfyui-minimax-h3-audio-T8/blob/main/docs/DUAL_MODEL_SEAM_FIX_20260913.md) 还涉及用已接受的尾部指导后续窗口。双采流程的前缀来源本身可能影响切点。[PrefixStream](https://github.com/knoic/ComfyUI-MiniMaxH3-PrefixStream) 提供接续与解码节点。本次未找到能核实的 lanxi 专用参数。

本实验选**原尺寸、完成一采后、视频 latent 全段低噪细化**，保留已细化前段的上下文。这样可复用同一批原始 latent，避免将像素数增加、外部人脸参考或放大器带来的变化归给多采一次。二采 σ 是本次选取的试验值。上述项目中带放大、融合参考图、分拆单条 schedule 或将细化结果反馈给下一次一采的变体，不在本次结论范围。

## 控制变量

虚构成年主持人、镜头固定、相同中文台词，每段 seed 44。首段 124 帧，续段 141 帧含 22 帧前缀，5 段净 600 帧 / 25 秒。36 段净 4,289 帧 / 178.708 秒。384×640、24 fps。第一段沿用相同 I2V 条件，续段由原生 Applier 处理，无额外人物锚点、Color Match、H3 Soft、频谱或特征保护。

| 组别 | 采样与解码 | 可以检验什么 |
|---|---|---|
| A | 一采，含前缀独立 INT4 解码并裁剪 | 基准 |
| B | 同一采，去重后 Lineage 连续视频解码与 Halo 音频解码 | B−A 为解码贡献 |
| E | 二采，独立 INT4 解码，音频同 A | E−A 为二采贡献 |
| E+D | 同一二采，按 D 缓存上段最后 5 帧，使用下一窗口本地帧 17–21 替换，音频同 A | 实时缓冲的附加贡献 |
| E+B | 同一二采，Lineage 解码，音频同 B | E+B 与 B 比较可控制连续解码 |

**一采**　读取前轮已完成的 AV 文件，逐个核验 SHA-256。ComfyUI 0.48.2 的 H3 INT8 convrot DiT 加 Turbo 4-step LoRA 强度 1，Euler / simple 4 步，CFG 1，视频与音频 shift 6 / 3，视频前缀 7 个位置，音频 37 个 tick。保持同一条一采链，避免二采结果改变后续一采内容。

**二采**　复用同一模型、权重、条件、shift 和种子 44。以一采的干净输出为输入，使用 ComfyUI sample_custom 的 Euler 两步，视频 σ 为 **0.35 → 0.175 → 0**，直接给定，不再重复 shift。第 1 段整个视频 latent 参与二采。后续每段把已细化上段的尾部 7 个位置作为硬遮罩前缀，只重采余下全部 35 个视频位置。检查每个前缀误差和未锁定区改变量。音频分支全遮罩，复原原始音频 latent 并逐样本检查 A/E 与 B/E+B 的 PCM 一致性。没有重采声音，不能用于判断音频二采。E 不只改接缝，E+D 的额外 5 帧是发布策略，未增加去噪步数。

## 评估

- 复用[上次口径](../prefixstream-36-20261217/method.md)。原始 RGB 相邻切点 MAE、相对邻近运动之比、±5 帧峰值、亮度与白平衡跳变、原图头 5 帧 E100、分段 H.264 后整段 E100。E100 是 Sobel 幅度大于 100 的像素百分比，高反差或噪点也会升高。逐段按 veryfast、CRF 27、480k 限码、GOP 24、单线程重新压制。
- [metrics.py](../perf-20261216/metrics.py) 取每 8 帧的最大脸，报告每段相对本路首段的 SFace 余弦中位数 cos。另算所有组相对 A 首段的 cosA，防止二采连参考脸一起改变。未检出不补零。
- 动作采用原始 RGB 头肩区 x=32–351、y=64–415，灰度缩至 80×88，间隔 3 帧采集 Farnebäck 光流并平均到 8×8 网格，折回原像素。flow 是每 3 帧平均位移，slow_frac 是平均位移小于 0.5 px 的采样对比例。motion_match_A 比较同段与 A 的时空光流向量余弦，repeat_prev 从第 3 段起比较与上一段同相位动作的余弦。另列全图 MAE < 1 和完全相同的段内相邻帧对数。重复台词和种子可能让不同段动作天然相似。光流会受纹理影响，需结合画面、帧差和动作方向判断。
- 32 kHz 双声道浮点 PCM，瞬时差取较大声道，左右各 50 ms 算 RMS 阶差，另报 ±2 ms 最大一阶差、削顶与当地 P99 比。join 为各自接点，same_tick 为统一 tick，video 为画面时钟。盲评片不含音轨。标注片提供 A/E/E+D 和 B/E+B 两轨。
- timing 按有效采样、附加二采、一路预热后 AV 解码计时，包含采样时权重搬移和 latent 写盘，不含进程启动、文本编码、VAE 预热、压片或评分。基准来自上轮实测，5 段 A/B 解码为三次中位数，其他为单次。二采独立进程需要再次搬模型，适用于本次离线流程。NVML 约每 100 ms 记录整卡显存，包含其他占用并可能漏掉短峰值。主机内存限制针对实验作业驻留内存。
- 先看 5 段。若二采有可见变化、身份或细节指标发生变化，同时没有大范围停帧，再扩展到 36 段检验累积效应。若处理导致明显崩坏、停帧或持续没有空闲 GPU，则保留已完成数据。

## 隔离、脚本与回退

[环境版本与构建](../prefixstream-20261217/method.md)沿用 PrefixStream v2.1.0 `a14a063589a0fe906be7bd9d8720f9d4c485fe74`、ComfyUI 0.48.2 `d17e3b67206f516a278a7b4b22bd312cdb0ec2ca`、独立编译 Tela 0.5.19 `1210246cb48f50a7d24c2b3cb9001fd1392fdbe8`。不安装插件或其他依赖。只读第一遍文件与共享模型。仅健康 GET 访问 8870，不更改线上配置、LoRA、state、Tela 或 0.35。

[守护程序](guard.py) 启动前 curl.exe --noproxy '*' 检查 active_sessions，再用禁代理 GET 复核。监测线程在上次请求返回约 100 ms 后再查，非零、失败或超过 4.6 秒无成功响应立即终止 Windows Job。工作集硬上限 12,600 MiB，进程树 RSS 超过 14,500 MiB 退出。每段落盘，可从已验证的断点继续。

[二采](worker.py) · [解码](decode.py) · [输入映射](layout.py) · [评分](analyze.py) · [媒体](media.py) · [核验](verify.py) · [统计](aggregate.py) · [曲线](plot.py)

回退只需确认隔离作业退出，归档本轮 docs 目录、`C:\H3lab048\prefix1217` 下的 second5、second36 和对应日志及 Clip Bin 实验项目。前轮输入、构建目录和 book.cond 保留。线上没有需要回退的改动。

## 在同一隔离环境复跑

运行入口为 [run.ps1](run.ps1)。在新报告副本中执行，保留相邻的两个基准目录。原始一采文件按哈希复用，二采会检查已有分段的输入和配置记录并断点续跑。若要重新采样，先将对应工作目录及其 jsonl 整体另行归档。复测会重写本次派生视频和表格。脚本遇到守护退出会停止，不能在活动会话期间运行。

~~~powershell
& .\docs\secondpass-20261217\run.ps1 -Scene second5
# 检视小测后才执行长链
& .\docs\secondpass-20261217\run.ps1 -Scene second36
~~~

首轮实际 σ 由同一模型 shift 和 simple 调度器读出，约 1.000000 → 0.947368 → 0.857143 → 0.666667 → 0。二次采样使用已完成的一采结果再次加噪，和将原来四步分两次执行有区别。

附加工具包括 [NPZ 归档](archive.py)、[离线复核页生成器](review.py)和[页面测试](test_review.py)。对照的原始权重、提示、第一帧及源文件哈希见[前轮记录](../prefixstream-20261217/inputs.json)。ED 是 E+D，EB 是 E+B。逐段动作指标 slow_frac 使用 0–1 比例。periods.csv 的 all 是等段加权均值，接缝字段只在续段存在，later 排除第 1 段，effects.csv 的配对变化仅比较续段。
