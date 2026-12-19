# 36 段配对实验记录

[返回报告](README.md) · [首帧](input.png) · [完整提示、首帧和条件哈希](../prefixstream-20261217/inputs.json) · [首轮安装、构建与短片](../prefixstream-20261217/method.md)

## 环境和回退

2026-12-17，Windows / RTX 4090。长链复用隔离环境 `C:\H3lab048`，没有新装依赖、升级 ComfyUI 或启动服务。仅通过无代理健康 GET 访问 8870。线上二进制、配置、LoRA、state 和 0.35 均未改动。

| 组件 | 校验过的 commit | 用法 |
|---|---|---|
| PrefixStream v2.1.0，MIT | [a14a063589a0fe906be7bd9d8720f9d4c485fe74](https://github.com/knoic/ComfyUI-MiniMaxH3-PrefixStream/tree/a14a063589a0fe906be7bd9d8720f9d4c485fe74) | 前轮浅克隆到隔离 ComfyUI 的 custom_nodes。本次直接调用 Applier、Clip Bin、Lineage 和 Context 节点 |
| ComfyUI 0.48.2 | [d17e3b67206f516a278a7b4b22bd312cdb0ec2ca](https://github.com/Comfy-Org/ComfyUI/tree/d17e3b67206f516a278a7b4b22bd312cdb0ec2ca) | 隔离 Python，torch 2.9.1+cu130、safetensors 0.7.0、Pillow 12.1.1，前轮离线安装检查均已满足 |
| Tela v0.5.19 | [1210246cb48f50a7d24c2b3cb9001fd1392fdbe8](https://github.com/sfumato-ai/tela/tree/1210246cb48f50a7d24c2b3cb9001fd1392fdbe8) | 隔离源码构建的 `prefix1217\build\prefixvae.dll`，经[接口](../prefixstream-20261217/bridge.cpp)直接读取原生 INT4 / INT8 RGB24 |

**回退方法**　确认实验退出后，将 `C:\H3lab048\ComfyUI\custom_nodes\ComfyUI-MiniMaxH3-PrefixStream` 移至该 ComfyUI 目录外留档，下次启动隔离环境即可生效。无需降级依赖或操作 8870。原始 RGB、浮点音频、权重缓存、独立源码和 DLL 都在 `C:\H3lab048\prefix1217`，与前轮共用。仅清理本轮时可归档其中的 chain36、chain39、chain107 及相应日志。保留 book.cond、前轮工作目录和本报告数据以便复核。

[guard.py](guard.py) 启动每个计算作业前执行 `curl.exe --noproxy '*' --max-time 4 -fsS http://127.0.0.1:8870/api/health`，再用禁代理 GET 复核。active_sessions 非零或健康异常时拒绝启动。GPU 作业起始整卡占用超过 4,600 MiB 时也拒绝启动。运行中专用线程每次请求返回约 100 ms 后再查，超时 3.7 s、非零、失败或超过 4.6 s 无更新即终止 Windows Job 内整个实验进程树。退出后不自动重启失败作业。主进程工作集硬上限 12,600 MiB，进程树 RSS 超过 14,500 MiB 退出。每个 *.gpu.csv 记录整卡显存、作业 RSS、峰值工作集及最近成功健康时间戳。[汇总](resources.csv) 中 checks 按不同时间戳计数，排除启动时刻。限制和记录针对实验驻留内存，不代表整机其他程序或虚拟提交量。

## 输入、分组与切点

[准备脚本](prepare.py) 对照条件、首帧和前轮落盘文件 SHA-256。主测和 39 帧链分别沿用五段实验的 talk、long 顺序接到第 36 段，每个新增段使用紧邻前段的完整音视频 latent。22 和 39 帧长窗口共用第 1 段。39 帧链第 2–36 段另采。107 帧窗口的前五段从第 1 段独立采样。只在各自链内推断解码效果，跨链同时改变了采样轨迹。

| 目录 | 总帧 / 秒，24 fps | 首段 + 后续 35 段 | 视频位置 / 音频 tick | 记录与冻结输入 |
|---|---|---|---|---|
| chain36 | 4289 / 178.708 | 124 + 35 × (141 − 22) | 1262 / 7137 | [前五段](chain36-base.json) · [后续](chain36.jsonl) · [拼接](chain36-chain.json) · [NPZ](chain36/latent/manifest.json) |
| chain39 | 4289 / 178.708 | 124 + 35 × (158 − 39) | 1262 / 7137 | [前五段](chain39-base.json) · [后续](chain39.jsonl) · [拼接](chain39-chain.json) · 工作目录内的 36 个 .pt |
| chain107（预备） | 目标 3082 / 128.417 | 107 + 35 × (107 − 22) | 预计 907 / 5113 | [前五段](chain107-base.json) |

[采样](worker.py) 读取相同虚构成年主持人首帧与缓存文本条件，反复说“今天，我们一起去公园走走，看看春天的风景。”固定机位，384×640，每段 seed 44。ComfyUI H3 INT8 convrot DiT，Turbo 4-step LoRA 强度 1，Euler / simple，CFG 1，shift 6 / 3，dense。只读共享模型。前缀 Native Masked AV，22 帧对应 7 个视频位置和 37 个音频 tick，39 帧对应 12 个视频位置和 65 tick，feather 为 0。未开额外频谱、白点锚定、特征保护、Deep Sink、接缝光影倾斜、Color Match 或 H3 Soft。线上 W4A4 / Spark 和后处理的实际效果不在此实验范围。

[解码脚本](decode.py) 使用同一条链落盘的完整 AV 张量。写入 Clip Bin 后按父链读回并逐元素核对。每路后缀为视频精度，音频固定使用 ComfyUI H3 FP32 音频 VAE 和 32 kHz 双声道。

- **A 独立**　每段连前缀整个窗口解码，随后裁去重复视频帧和对应时长的音频。
- **B 整链**　实际调用 Clip Bin Lineage Decode，去掉重复 latent，视频单次送入 VAE，检查调用次数和输入长度。底层仍分块。BigVGAN 每次取核心 256 tick、左右各 32 tick Halo，在整条音频上归一化。
- **C Context**　调用 Context AV VAE Decode，前置完整上一段，裁出当前新段，核对送入 VAE 的长度。已发出的上段尾帧不再改写。
- **D 延迟尾帧**　22 帧前缀用上段原始末 7 个位置覆盖本段重算的前缀。第一段暂留最后 5 帧，下一段从本地帧 17 开始输出，以帧 17–21 替换暂留尾帧。依次重复，最终段全部发完。音频沿用 A。D 与 B 直接比较整片原始 RGB SHA-256。详情见[前轮前缀消融](../prefixstream-20261217/README.md)。

## 数据口径

1. [逐帧、逐段评分](analyze.py) 以全片零基帧 s 表示新段第 1 帧。接缝属于后一段，共 35 个。raw_mae 为 s−1 和 s 之间 RGB24 全像素逐通道绝对差均值，量程 0–255。local_ratio 除以邻近 22 个帧差的均值，取 [s−16,s−6] 和 [s+1,s+11]。peak5 为 [s−5,s+5] 内最大相邻帧差。人物实际运动也会贡献帧差。色彩按每帧全画面通道均值，Y = 0.299R + 0.587G + 0.114B，RB = R−B 为冷暖代理量，wb 为 (Δ(R−G), Δ(B−G)) 的二范数。未换算开尔文。channel255 和 channel0 是任意通道到达上下限的像素百分比。
2. 每路按原切点重编码，libx264 单线程 veryfast、CRF 27、480k maxrate / bufsize、Main、GOP 24、YUV420p，评分片位于各目录 scored/组名/01.mp4 至 36.mp4。H.264 MAE、身份、E100 直接调用 [metrics.py](../perf-20261216/metrics.py) 的 score。逐段从第 0 帧起每隔 8 帧采样，YuNet 0.65 取最大脸且宽度至少 30 px，SFace INT8 对齐归一化，每路首段均值向量归一化作参考，每段报告余弦中位数。首段有自参照效应，未检出不补零。E100 是灰度 Sobel 梯度幅值大于 100 的像素百分比，脸部另将检测框缩放到 128×128。raw_e100 与 head5 用原始帧计算，后者只看段首 5 帧。噪点、过锐或高反差都会使 E100 变大。
3. 音频用编码前浮点 PCM。step 取跨切点两侧相邻样本差绝对值的声道最大值。另算其与局部 ±50 ms 一阶差 P99 的比值、±2 ms 内最大一阶差与削顶样本数、左右各 50 ms 全声道 RMS 的 dB 绝对差。join 用各路实际拼接位置，B 为合并后的 latent 边界。video 按 round(s×32000/24)，same_tick 将 A 也改按完整 tick 裁剪。三种口径分别提供，避免将单采样点偏移误读成爆音变化。A 与 C 每段匹配像素时长，最后全片再匹配一次。B 的累计差超过插件自动校正阈值 250 ms，由实验脚本调用插件 fit_audio_length，仅在末尾淡出 32 个采样点再补零，没有拉伸或重排。
4. [汇总](aggregate.py) 使用等段或等接缝权重。[分期](periods.csv) early 为 2–7，middle 为 15–20，late 为 31–36。斜率为第 2–36 段的线性最小二乘拟合，描述方向，不代表各段独立或严格单调。[配对计数](paired.py) 排除无接缝的第一段。[逐调用记录](calls.csv) 以设备同步为界，采样含权重搬运和 latent 保存，按各段原始用时累计。解码单次预热后计时，含节点内读取、拼接、裁剪，不含预建 Clip Bin、写 RGB 和视频压制。总耗时指采样加一路 AV 解码，不含各实验进程启动、文本编码、权重初始化、预热、分析和压制。NVML 约 100 ms 采样的整卡占用含背景负载，可能漏短峰，不能把小幅差值当作精确增量。
5. [观看文件](media.py) 单路 CRF 17，并排 CRF 15，标注片含两条独立 AAC 音轨，每条盲评片随机分配左右顺序并全程固定，静音。原始接缝图按 s−2 至 s+2 排列。静帧图和评分文件独立于观看编码。[验证](verify.py) 全解码媒体、检查帧数和音轨、核对 35 张 PNG 并记录哈希。[一致性检查](check.py) 比较与同精度 A 的 RGB 差值并复核 NPZ 和评分片哈希。

## 复核与重放

从仓库根目录运行。先将本报告脚本、数据与日志复制到新的 docs 同级子目录作为复核副本，避免覆盖报告。在该副本上汇总既有数据无需加载模型。

~~~powershell
$d = 'docs\prefixstream-36-recheck'
$scenes = @('chain36','chain39')
foreach ($s in 'aggregate','paired','check','tables','plot','review') {
    & .venv\Scripts\python.exe -B "$d\$s.py" @scenes
    if ($LASTEXITCODE -ne 0) { throw "$s failed" }
}
~~~

重跑 AV 解码需保留本机隔离目录、前轮 DLL、模型及插件。工作目录里的 segment0.pt 至 segment35.pt 优先，缺失则从相应目录 latent/seg01-12.npz 等快照恢复。各快照按从零开始的 v0、a0 等键保留 float32 数组。为避免改写本次原始 RGB、音频和 Clip Bin，先在隔离目录中另行归档相应链的工作子目录及 bin，并为待重放链建立同名空工作子目录。脚本从已有 NPZ 解码时不用再采样。guard 日志名必须唯一。以下为主链示例，重放前确认 8870 空闲，检查失败的流程立即终止。

~~~powershell
$lab = 'C:\H3lab048'
function Invoke-H3IsolatedReplay {
    & "$lab\python\python.exe" -B "$d\guard.py" @args
    if ($LASTEXITCODE -ne 0) { throw 'Experiment stopped' }
}
Invoke-H3IsolatedReplay replay4 worker decode chain36 4 A B C D
Invoke-H3IsolatedReplay replay8 worker decode chain36 8 A B
Invoke-H3IsolatedReplay rescore analyze chain36 A4 B4 C4 A8 B8
Invoke-H3IsolatedReplay rewatch media chain36 all
Invoke-H3IsolatedReplay reverify verify chain36
~~~

需要重新采样时，先用 prepare.py chain36 chain39 chain107 核验并复用前轮 5 段，再按各链分别执行 `Invoke-H3IsolatedReplay 新日志名 worker sample 链名`。脚本自动续跑到第 36 段，可在链名后加 21 先跑到第 21 段。为保留原计时，独立重放时对照新 jsonl 记录和 *.gpu.csv；aggregate 对同组同段取最后一条，历史日志不会被当成新增重复次数。
