# 实验记录与复跑

[返回结果](README.md) · [输入与哈希](inputs.json) · [首帧](input.png) · 冻结的五段 AV latent　[主链](talk.npz) / [107 窗口](short.npz) / [39 前缀](long.npz)

## 隔离边界与版本

2026-12-17 北京时间 09:52 开始，60 分钟上限。Windows、RTX 4090、隔离目录 `C:\H3lab048`。只向 8870 发送无代理健康 GET。未调用线上生成、卸载、重启、用户会话或状态接口。未改动线上二进制、配置、LoRA、state 或 0.35。共享模型均只读。无新增服务端口。

| 组件 | 本次使用 |
|---|---|
| [PrefixStream v2.1.0](https://github.com/knoic/ComfyUI-MiniMaxH3-PrefixStream/tree/a14a063589a0fe906be7bd9d8720f9d4c485fe74) | MIT，`a14a063589a0fe906be7bd9d8720f9d4c485fe74`。浅克隆到 `C:\H3lab048\ComfyUI\custom_nodes\ComfyUI-MiniMaxH3-PrefixStream`，直接导入节点 |
| [ComfyUI 0.48.2](https://github.com/Comfy-Org/ComfyUI/tree/d17e3b67206f516a278a7b4b22bd312cdb0ec2ca) | 复用 `d17e3b67206f516a278a7b4b22bd312cdb0ec2ca` 和隔离 Python。运行 `python.exe -m pip install --disable-pip-version-check --no-index -r requirements.txt`，torch 2.9.1+cu130、safetensors 0.7.0、Pillow 12.1.1 全已满足，无升级 |
| [Tela v0.5.19](https://github.com/sfumato-ai/tela/tree/1210246cb48f50a7d24c2b3cb9001fd1392fdbe8) | 实验目录单独浅克隆 `1210246cb48f50a7d24c2b3cb9001fd1392fdbe8`，MSVC 19.44、CUDA 12.8、SM 89。只构建独立解码 DLL 及所需静态库，未加载线上 Tela。接口见 [视频](bridge.cpp)、[音频](audio_bridge.cpp)、[构建](CMakeLists.txt) |
| 安全退出 | [guard.py](guard.py) 启动前 curl.exe --noproxy '*' 读 active_sessions，再用禁代理 GET 复查。非零、失败或整卡占用超过 4600 MiB 不启动。运行中独立线程每次请求返回后隔 100 ms 再查，超时 3.7 s、异常、非零或超过 4.6 s 未更新都终止 Windows Job 进程树。首次预检用 2 s 超时未启动，确认休眠响应约 2.05 s 后调整预检为 4 s。所有实际运行都通过双检 |
| 资源 | [记录](resources.csv) 每约 0.1 s 记录 NVML 整卡占用、进程树 RSS、主进程峰值工作集和最近成功检查时间。最大检查间隔 3.735 s，工作进程设置 12600 MiB 工作集硬上限，树 RSS 超 14500 MiB 退出。最高记录 12607 MiB，模型采样串行。这里的主机内存指实验进程的驻留内存，不含系统其他应用、磁盘映射文件总大小或整机提交量。编译和媒体处理有少量并行，按各作业分别记录 |

**回退**　所有实验进程已退出。只需禁用插件时，确认隔离进程退出，将上述 `ComfyUI-MiniMaxH3-PrefixStream` 文件夹移到 `C:\H3lab048` 下的非节点备份目录，下一次隔离进程启动就不会加载它。无需回退 Python 包。独立的 `C:\H3lab048\prefix1217` 包含源码副本、DLL、日志、Clip Bin、原始 RGB 与中间文件，可整体归档或在确认不再复跑后删除。保留旧实验的 `book.cond`、`A` 和其他目录。无需操作线上服务。

## 如何隔离变量

- 复用 [上轮书架主持人](../cw-20261217/method.md) 的同一 `book.cond`，由首帧和同一句中文台词生成。每次采样都用 44，重复台词属于压力测试。每段载入上一段完整 AV，首帧条件由 Applier 在续段移除。22 帧对应 7 个视频位置、37 个音频 tick，39 帧对应 12 个位置、65 tick。视频 denoise 0，音频 Masked Prefix、feather 0，频谱和特征保护 0，光影倍率 1，Sink 关闭。
- 只读 `D:/AI/models` 下的 `minimax_h3_fl2va_pruned_int8_convrot`、`minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16` 强度 1、`minimax_h3_video_vae_int8_convrot`、`minimax_h3_audio_vae_fp32`。Euler 4 步、CFG 1、simple、shift 6/3、dense。先采样落盘，退出采样进程，再只加载 VAE。相同链内各组从完全相同文件读入，Clip Bin 回读逐元素校验。只变更解码或裁剪。不同链不用于推断纯解码效应。
- [采样](worker.py) 与 [解码](decode.py) 采用真实插件节点。A 对当前完整窗口独立解码，裁掉重复像素和对应时间的音频。B 调用 `MiniMaxClipBinLineageDecodeNode.export_lineage`，去掉重叠，视频单次调用，音频按核心 256 tick 和双侧 32 tick 的 Halo 解码后统一归一化。硬冻结前缀误差低于音频交叉淡化阈值。C 调用 `MiniMaxContextAVVAEDecodeNode.decode_with_context`，检查实际解码长度以排除静默回退。D 只更改 A 的视频前缀和输出范围。后缀 4、8 为原生 INT4、INT8；comfy 使用相同 INT8 权重的 ComfyUI VAE，运行 dtype 为 FP16。
- [Tela 视频块与混合](https://github.com/sfumato-ai/tela/blob/1210246cb48f50a7d24c2b3cb9001fd1392fdbe8/native/src/models/h3/video_vae.cpp#L810) 和 [权重实现](https://github.com/sfumato-ai/tela/blob/1210246cb48f50a7d24c2b3cb9001fd1392fdbe8/native/src/models/h3/kernels/video_vae_patch.cu#L300) 解释末 4 帧差异。[ComfyUI decode_temporal](https://github.com/Comfy-Org/ComfyUI/blob/d17e3b67206f516a278a7b4b22bd312cdb0ec2ca/comfy/ldm/minimax/vae.py#L902) 也按块重叠。ComfyUI 复核 A/B/C 原始帧差 4.035 / 2.538 / 4.034。D 的等价性限于本次相位对齐、相同分辨率和解码实现。
- [精度控制](isolate.py) 每个续段按原前缀、精确前缀、原前缀重复三次独立调用。对新段第 0–16 帧和其余帧分别比较。原输入重复差、相对 A 的复跑差、精确前缀相对 C 的差均为 0。以本地帧 21→22 代替旧段末帧→22 即可单独检验延迟尾帧。D 完整片再与 B 核对 SHA-256。

## 度量与文件

1. [接缝](seams.csv) 以新段首帧 s 为零点，分段为左闭右开。MAE 为相邻 RGB24 逐通道绝对差均值，范围 0–255。邻近基准为帧差序列 [s−16,s−6] 和 [s+1,s+11] 等权平均。ratio 逐接缝相除后再平均。peak_5 是 [s−5,s+5] 最大帧差。亮度为 |Δ(0.299R+0.587G+0.114B)|，rb 为 |Δ(R−B)|，wb 为 (Δ(R−G), Δ(B−G)) 的二范数，使用全帧通道均值，不估算开尔文。E100 为灰度 Sobel 梯度幅值大于 100 的像素百分比，pre5 和 post5 各 5 帧。纹理、噪声和锐化也会改变该值。
2. [逐帧](frames.csv) 的 vs_A 与 vs_B 指同帧、同精度的绝对差。[逐段](parts.csv) 直接调用 [metrics.py](../perf-20261216/metrics.py) 的 score。每段从第 0 帧开始间隔 8 帧，YuNet 0.65 取最大且宽度至少 30 px 的脸，SFace INT8 对齐、归一化，首段向量均值归一化为本路参考。cos 为段内中位，cos10 为 P10。summary 的 later 是后四段中位数的均值。首段包含自参照效应。未检出不补零。
3. 评分文件位于各场景的 `scored/组名/0.mp4` 至 `4.mp4`，RGB 统一按原切点切分，libx264 单线程 veryfast、CRF 27、maxrate 和 bufsize 均 480k、Main、GOP 24、YUV420p。最初多线程的同 RGB 复编码出现微小差异，最终以单线程结果为准。每条 D 与对应 B 的五个评分文件哈希都相同。观看单片为整片 CRF 16，并排为 CRF 13，便于看原图差异。评分文件静音，音频指标使用编码前浮点 PCM。
4. [音频](audio.csv) 在 32 kHz 双通道取最大通道相邻采样绝对差，另报与当地 ±50 ms 一阶差 P99 的比值、±2 ms 最大一阶差、削顶样本数、左右各 50 ms 全通道 RMS 的 dBFS 及绝对差。join 使用实际波形拼接位置，B 为拼接后的 latent 边界。video 按 s×32000/24 四舍五入。same_tick 将 A 也裁到完整 tick，与 B 的边界对齐。每段独立按视频时长补齐或裁掉多余样本，最后整片再次匹配长度。B 的 999 tick 对应 799200 个样本，补到 800000；107 窗口的 742 tick 补到 596000 个样本。末尾补齐由插件做短淡出后填零。[原生音频复核](native_audio.py) 直接解码未做 Comfy 的标准差归一化，因此主要比较同实现内的变化。
5. [计时](timing.csv) 从 [主链](talk.jsonl)、[107](short.jsonl)、[39](long.jsonl) 及 *.gpu.csv 汇总。首段预热后，主链原生解码三轮轮换顺序取各自中位，其余单次。计时含节点内部读取、拼接、裁剪和设备同步，不含预先建立 Clip Bin、输出落盘、H.264 编码。video_s、audio_s 为底层调用时间，未计外层开销。首段采样含权重搬运，39 帧链只计新增四段。NVML 约 100 ms 采样可能漏掉短峰值，Torch 计数不含原生 DLL 分配。监控初始值来自启动前成功校验。

## 复跑

从仓库根目录执行。下列命令适用于本机已准备好的隔离目录。使用新的报告子目录存放复测脚本及 *.npz，避免覆盖报告与日志。保留 `prefix1217/tela019` 和 `build`，将上次实验自己的 talk、short、long 结果目录另行留档后再复跑，可强制从 NPZ 读取。现存 .pt 优先；同一 guard 日志名不会覆盖已有文件。已有环境无需再次安装。初次配置如下。

~~~powershell
$lab = 'C:\H3lab048'
$w = "$lab\prefix1217"
$py = "$lab\python\python.exe"
$plug = "$lab\ComfyUI\custom_nodes\ComfyUI-MiniMaxH3-PrefixStream"
$d = 'docs\prefixstream-20261217'
if (!(Test-Path $w)) { New-Item -ItemType Directory $w }
if (!(Test-Path $plug)) {
    git clone --depth 1 --branch v2.1.0 https://github.com/knoic/ComfyUI-MiniMaxH3-PrefixStream $plug
    & $py -m pip install --no-index -r "$plug\requirements.txt"
}
if (!(Test-Path "$w\tela019")) {
    git clone --depth 1 --branch v0.5.19 https://github.com/sfumato-ai/tela.git "$w\tela019"
}
& "$d\build.cmd"
~~~

在新的复测目录下，将下方 `$d` 设成该目录。保留相同的 docs 子目录层级，复制本目录 *.py、*.npz、input.png、inputs.json 和各场景 key.json（如有）。要重采样才需要 book.cond，可参考 [前轮方法](../cw-20261217/method.md)。所有 GPU 操作都经 guard，任何非零退出立即停止本批次。

~~~powershell
function Invoke-PrefixExperiment {
    & $py -B "$d\guard.py" @args
    if ($LASTEXITCODE -ne 0) { throw "实验停止，检查 $w 日志" }
}
# 可选重采样，在 decode 之前运行。默认直接复用五段数组 v0..v4、a0..a4。
# Invoke-PrefixExperiment gen worker sample talk
# Invoke-PrefixExperiment genshort worker sample short
# New-Item -ItemType Directory "$w\long"
# Copy-Item "$w\talk\segment0.pt" "$w\long\segment0.pt"
# Invoke-PrefixExperiment genlong worker sample long
Invoke-PrefixExperiment comfy worker decode talk comfy A B C
Invoke-PrefixExperiment dec4 worker decode talk 4 A B C D
Invoke-PrefixExperiment dec8 worker decode talk 8 A B C D
Invoke-PrefixExperiment decshort worker decode short 4 A B C D
Invoke-PrefixExperiment declong worker decode long 4 A B C D
Invoke-PrefixExperiment precision worker isolate talk 4 8
Invoke-PrefixExperiment nativepcm native_audio
Invoke-PrefixExperiment encode media talk short long
Invoke-PrefixExperiment metric analyze talk short long
Invoke-PrefixExperiment validate verify
& .venv\Scripts\python.exe -B "$d\timing.py" talk short long
& .venv\Scripts\python.exe -B "$d\audit.py"
& .venv\Scripts\python.exe -B "$d\plot.py"
~~~

[视频与评分编码](media.py) · [指标](analyze.py) · [资源统计](timing.py) · [媒体核验](verify.py) · [一致性核验](audit.py) · [数组归档](archive.py)
