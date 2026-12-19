# H3 长片实验方法与记录

北京时间 2026-12-17 01:48 起，时间盒 60 分钟。实验根目录 `C:/H3lab048`，RTX 4090 24 GiB，Windows WDDM。独立浅克隆 [ComfyUI v0.48.2](https://github.com/Comfy-Org/ComfyUI/tree/d17e3b67206f516a278a7b4b22bd312cdb0ec2ca)，复制 Easy-Install 的 Python 到实验目录后用副本安装该版本 requirements。PyTorch 2.9.1+cu130，comfy-kitchen 0.2.43，comfy-aimdo 0.6.2。无 ComfyUI 服务端口，直接调用官方节点，不加载 custom_nodes。Tela 使用另复制的 release app、bin、角色 JSON 与 engine.json，端口 19876，独立 TELA_CACHE。共享只读模型。仅向 8870 发 GET /api/health，启动前双检 active_sessions，运行时轮询，非零或查询失败终止实验进程树。轮询存在延迟。*.gpu.csv 每约 100 ms 记录 NVML 整卡占用，checked_idle=1 表示采样前收到新的空闲确认，0 表示沿用上一次确认。

## 固定项与差异

- book 是书架前女主持，384×640。wide 是蓝夹克男主持，640×384。两者为本次独立生成的虚构成年角色，取预生成短片尾帧为各自的 input.png。A0.json 记录原始提示和参数，B 读取同一文件和首帧。相同视觉描述和同一句中文台词，A 每段重提同一句，B 一条提示覆盖整片。这是重复内容的压力测试，不能代表四句新对白的口型和声线连续性。相同种子 44，跨引擎噪声序列及分段重置不同。
- 模型 minimax_h3_fl2va_pruned_int8_convrot，LoRA minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16，强度 1，Euler 4 步、CFG 1、shift 6/3。A 使用发布版 handoff、media.render、publish_video 和 postprocess。首段主动设置同图 first_frame 与 refs，后 3 段保留 7 个 latent 位置，141 帧裁 22，Anchor 0.25。124 + 119 × 3 = 481 帧，24 fps。跳过导演、ASR、字幕修补、网络和播放器。Araw 为移除前缀后统一编码的辅助对照，仍经过 Tela 原始有损编码。原始段 A0–A3 分别保留。
- B 用 MiniMaxH3ImageToVideo、MiniMaxH3SigmaShift、Model Sparse Attention（Spark 20%，start 0.2，min_tokens 4096）、MiniMaxH3ContextWindows、common_ksampler simple、音视频 VAE。文件名 B帧数_顺序步数_保留帧数。窗口长 124、重叠 39，金字塔融合。默认 FreeNoise 开启，顺序分支在官方实现中自动跳过它。nofree 为可选的纯联合对照。A 采用 Tela W4A4、Qwen W4A8、解码 INT4，B 用原 INT8 DiT、Qwen3VL NVFP4 AWQ 和 INT8 视频 VAE。两者目标编码 H.264 CRF 27、480k 限码、24 fps。B 无 A 的发布后处理。A/B 是整链路比较，B 内不同参数才直接检验窗口策略。
- [官方 PR](https://github.com/Comfy-Org/ComfyUI/pull/17993) 的示例多为 LCM 6 步，目标是减少构图不一致导致的重叠交叉淡化。这里保留业务的 4 步 Euler。源码 [model_base.py](https://github.com/Comfy-Org/ComfyUI/blob/v0.48.2/comfy/model_base.py) 的 _window_payload 只保留与窗口相交的关键帧，等长参考视频随时间切片。仅输入一张首帧不会每窗重新施加该关键帧。未测试等长参考视频。
- [schedule.csv](schedule.csv) 记录官方静态窗口的逐窗视频和音频区间，右开。294、379、464 分别为 3、4、5 窗，481 末窗回退到帧 357，与上一窗重叠 107 帧。[mask_test.csv](mask_test.csv) 是 CPU 机制验证，调用官方 sample_sequential 和 H3 掩码逻辑，以记录张量的函数替代 DiT。carry 5/22 固定 2/7 个视频位置，音频固定整段重叠。机制验证不计作生成。

## 指标

- [evaluate.py](evaluate.py) 复用 [metrics.py](../perf-20261216/metrics.py) 的 CPU YuNet 和 SFace INT8，每 8 帧一测，选最大人脸。cos 是相对共同 input.png 的中位数，cos10 是第十百分位。root_cos 按原口径相对各片头 124 帧的平均归一化向量，适合看自身漂移。缺脸不填零，单报检出数。rotation_if_missing 是未检出时尝试逆时针旋转后能检脸的角度，不能证明横倒。
- summary.csv 的 head/end 为首尾各 96 帧，diff 为尾减首。parts.csv 按 A 段界对所有版本复算。e100 是灰度 Sobel 幅值大于 100 的像素百分比，sigma 是帧内灰度标准差，均跨采样帧取平均。另报检测框缩放至 128² 后的 face_edges 和 face_sd 中位数，辅助排查自动生成字幕、背景纹理和对比度造成的混淆。
- motion.csv 每帧相对上一帧的 BGR 绝对差均值。boundaries.csv 对 A 报交接单帧，对 B 报整段重叠的均值与峰值，区间不等长。summary.csv 的 peak、p95 和 peak_ratio 是全片最大值、95 分位及峰值/均值。动作幅度也影响这些值，判断鬼影要结合抽帧与视频。
- 计时均为单次观察。A wall_s 累加四次请求、发布和交接，不含启动及公共首帧准备。B wall_s 为采样调用（含实际搬权重）加解码和封装。单独记录模型对象构建 load_s 和可复用的条件编码 B.jsonl。peak_mib 为对应区间整卡最高 MiB，并非模型独占。批量运行先按顺序采样到磁盘，再卸载 DiT，依次解码。不能将整片用时当作直播首帧延时。

## 复跑

从项目根目录用 .venv/Scripts/python.exe -B 执行下列脚本。先按上述方式准备独立目录。为保证条件和记录一致，改参数或重做时使用全新的实验输出目录与缓存。guard.py 的第一个参数是日志名，A 开头走 Tela，其余走 ComfyUI。已存在的视频和暂存 latent 会被复用。

```powershell
$p = ".venv/Scripts/python.exe"
$d = "docs/cw-20261217"
& $p -B "$d/guard.py" A book wide
& $p -B "$d/guard.py" B book_481_0_5 book_481_3_5 book_481_3_22
& $p -B "$d/guard.py" W wide_481_0_5 wide_481_3_5 wide_481_3_22
& $p -B "$d/raw_control.py" book wide
& $p -B "$d/evaluate.py"
& $p -B "$d/strip.py" book wide
& $p -B "$d/compare.py" book
& $p -B "$d/compare.py" wide
```

## 补充实验与诊断

- 02:23 左右 B 第一次启动时遇到 8870 会话恢复，守护进程结束了实验。后续以缓存条件重启。A.gpu.csv、B.gpu.csv、B2.gpu.csv、W.gpu.csv 分别对应基线、让路前的条件编码、竖屏重跑和横屏批次。等待中两次 CPU 小尺寸探路在 GPU 空闲时停止，没有混入评测。pilot.py 只用于当时的临时探路。
- 竖屏 B 在第一步走 dense，后面三步的 Spark 路径比第一步明显耗时。为在时间盒内补齐定时长和横倒试验，横屏 W 批次全部使用 dense，包括两个 124 帧的独立方向探针。所有 dense 样本在同一批次执行。不能跨构图比较 Spark 与 dense 的因果差异。真实运行命令如下，末项按剩余时间安排。
```powershell
& $p -B "$d/guard.py" W wide_464_0_5_dense wide_464_3_5_dense wide_464_3_22_dense terrace-1356_124_0_5_dense_six terrace-1356-wide_124_0_5_dense_six wide_294_3_5_dense wide_379_3_5_dense wide_481_3_5_dense
& $p -B "$d/matched.py"
& $p -B "$d/repeat.py"
& $p -B "$d/audio_stats.py"
```
- matched.csv 对每条片分别按长度截取前缀，只有文件名标示该帧数的 B 才是独立采样。盲评以最短片为准。时长按帧数 / 24，A 分段拼接的 AAC 填充会产生约几十毫秒容器时间差，音频表以 16 kHz 解码为准，200 ms 块低于 −38 dBFS 记为低能量，未测对白准确率。
- repeat.py 用帧 72 到 136 顶端 1/6 的角点作金字塔 Lucas–Kanade 追踪，报告有效匹配的纵向中位位移。纹理变形会影响追踪，不等于精确相机位姿。灰度缩小至 96²，对帧 170 之后计算与此前 85 帧的绝对差均值，并与 75、95 帧作比较。corr 是相邻帧差序列滞后相关。低差异可由重复动作或静止造成，需结合动图判断。
- 世界状态沿用仓库 [材料记录](../world-state/render/materials2-render.json) 第一条提示、种子 1356 和 6 步，分别输 384×640 与 640×384。原样本 Spark 开，复测 dense。124 帧仅覆盖一窗，检验 0.48.2 模型与画布方向，不检验多窗拼接。
