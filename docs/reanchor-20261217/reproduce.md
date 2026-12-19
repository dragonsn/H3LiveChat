# 隔离复现实验和回退

[主报告](README.md) · [方法](method.md) · [路径与模型](inputs.json) · [逐时记录](JOURNAL.md)

## 现有环境

这是 Windows x64 上的特定 fork 复现包。以仓库为当前目录。只读本机已有授权材料，未打包模型、第三方源码、MSVC 或二进制。用 .venv 下 Python，另用 C:/H3lab048/python/python.exe 的 psutil 和 ctypes 做守护。评分依赖 OpenCV（含 YuNet、SFace、DIS）、NumPy、PyAV、Matplotlib，系统 PATH 需能找到 curl.exe、git、FFmpeg（libx264、libvmaf）、ffprobe。模型和 LoRA 的实际路径见每批启动记录。首图与旧链原始输入在上级目录。

保留 C:/H3lab048/recover1217 实验树。runtime/臂名/序号.json 记录已完成的段，旁边有 .raw.mp4、.mp4、.png 和 .handoff。handoff-cache 中存 .safetensors 与 .soft.npz。通过 JSON 的 parent 递归还原完整链。**已有环境可直接复核，不要再次执行 prepare，也不要覆盖本报告的 CSV。** 从零运行时复制本目录为 docs 下另一目录，改 prepare.py 的 root 为新的空闲实验路径。若命令要跑 GPU，需另有 GPU 时段和空闲许可。

```powershell
$d='docs/reanchor-20261217'  # 全新复现实验时换成副本
$py='.venv/Scripts/python.exe'
$guard='C:/H3lab048/python/python.exe'
$env:PYTHONUTF8='1'
& $py -B "$d/prepare.py"
& $py -B "$d/build.py"
& $py -B "$d/build.py" direct
& $py -B "$d/prototype.py"
```

prepare 要求目录不存在。复制的是发布树的 app、bin、engine.json 和指定 W4A4 缓存。缓存必须与 [inputs.json](inputs.json) 的 SHA-256 匹配。本机复用 %TEMP%/h3-916-1216 的 fork 与 probe 编译中间件、tools/live-7-anchor/build/compile_commands.json 和 MSVC 14.38。先核对未改 probe 的 EXE 和本机发布 EXE 完全同哈希，再核对改动源单元的 SHA。build.py 仅在隔离目录重编并优先链接一个目标文件。没有这些中间件时，在匹配的完整 0.5.19 fork 副本上应用对应 patch 并按原 fork 工具链全量构建，先用 no-op 对齐输出。不能把两个重链版本混用于同一实验。

## GPU 矩阵

只通过 batch.py 串行启动。每行完成、退出码为 0 才执行下一行。作业前缀须唯一。自动续跑只基于完整 JSON，不要变更已存在的同名臂参数。batch → resume → guard → run。触发线上会话或健康异常时立即终止本次 Job，退出后才由外层等待恢复。要阻止续跑和停止本批，在该隔离根放置名为 stop 的文件。切勿手工直启 run.py。命令中的标签可换，分叉起点、随机数、父链、模式才决定计算。新进程时刻和本次在线让出造成的断点无需硬造。

```powershell
& $guard -B "$d/batch.py" base A:4:36:base:A:1 H:8:30:base:H:1
& $guard -B "$d/batch.py" probe matrix
& $guard -B "$d/batch.py" graft R:4:36:auto:A:8 S:8:30:auto:H:6
& $guard -B "$d/batch.py" phase T:4:36:taper:A:8 P:4:36:pulse:A:8 V:4:25:base:V:1:vary:man W:4:25:auto:V:2:vary:man
& $guard -B "$d/batch.py" check B8:4:8:pulse:A:8:direct B14:4:14:pulse:P:14:direct B21:4:21:pulse:P:21:direct B29:4:29:pulse:P:29:direct B35:4:35:pulse:P:35:direct
& $guard -B "$d/batch.py" more U:8:30:pulse:H:6:direct X:4:25:pulse:V:2:vary:man:direct I:4:26:base:A:2:idle:direct J:4:26:pulse:A:2:idle:direct
```

字段顺序为输出臂、步数、末段号、策略、共享来源、首个新段号、可选模式。一个进程组里 direct 选简化版，含 pulse 或 L 实验且未指定 direct 选逐步版，均不存在时选原 EXE。精度和稀疏设置同样属于进程级，勿混批。matrix 展开成 [plan.py](plan.py) 的 31 臂。X/V/W 改成蓝色演播室男主持，第一段无参考图。vary 采用 [十句循环](lines.py)，vary 或 idle 时种子 2173 + 7919 × 段号。I/J 共享 A1，此后改用静默提示、无音频，首续 90→68，再续 107→85，按 16 fps 发布。音频、窗口、文字、种子同时变了，只检验可迁移性。

## 重症、解码精度与采样组件

```powershell
& $guard -B "$d/batch.py" late DA:4:36:pulse:A:25:once:direct DH:8:36:pulse:H:25:once:direct FcutA:4:25:cutref:A:25:direct FcutH:8:25:cutref:H:25:direct FrecoverA:4:36:pulse:A:36:direct FrecoverH:8:30:pulse:H:30:direct
& $guard -B "$d/batch.py" precision Fd8a:4:8:base:A:8:int8 Fd8b:4:17:base:A:17:int8 Fd8c:4:25:base:A:25:int8 Fd8h:8:30:base:H:30:int8
& $guard -B "$d/batch.py" dense D:4:18:base:A:2:dense
& $guard -B "$d/batch.py" noanchor N:4:18:noanchor:A:2
& $guard -B "$d/batch.py" bits Q:4:18:base:A:2:dit8
```

once 只允许第一个新段干预，之后 base。DA 与 DH 共用 A/H 前 24 段。H 仅到 30，DH 继续到 36，超过 30 处不与 H 做同段对照。D、N、Q 均从 A1 的真实首尾开始重复原台词与固定种子，只依次改变 Spark、Anchor、DiT 精度。注意不同预算下权重驻留和算图也会随精度改变。bits 批可能较慢，必须保留工作集与会话守护。

## CPU 复核

从同一仓库根目录执行。仅在有完整对应原片时运行。signals.py 读取上一批实验的两个未压缩 .rgb 和 chain36/latent 下 NPZ，缺少这些文件时可以直接参考 old36.csv。grade.py 读所在批的 .gpu.csv，需要保存该批次的原始文件名。图像评分不要改用并排视频的再压缩帧。

```powershell
$env:CUDA_VISIBLE_DEVICES='-1'
& $py -B "$d/signals.py"
& $py -B "$d/dry.py"
& $py -B "$d/validate_metric.py"
& $py -B "$d/grade.py" A P H U R S T V W X I J DA DH D N Q
& $py -B "$d/grade.py" A/raw R/raw H/raw S/raw
& $py -B "$d/dynamics.py" A P H U R S T V W X I J DA DH D N Q
& $py -B "$d/alarm.py"
& $py -B "$d/forks.py"
& $py -B "$d/precision.py"
& $py -B "$d/equivalence.py" B
& $py -B "$d/codec.py" A:1,8,16,24,31,32,33,34,35,36 P:8,14,21,29,31,32,33,34,35,36 H:1,8,16,25,26,27,28,29,30 U:6,16,25,26,27,28,29,30
& $py -B "$d/band.py" V:1,8,16,24 W:8,16,24 A:1,16,36 P:8,16,36 X:5,9,15,21,24,25
& $py -B "$d/rampcheck.py"
& $py -B "$d/test_patch.py" R S T P U W X J
& $py -B "$d/bench.py"
& $py -B "$d/portrait_check.py" A P H U DA DH I J
& $py -B "$d/report.py" A R T P
& $py -B "$d/report.py" H S U
& $py -B "$d/report.py" V W X
& $py -B "$d/report.py" I J
& $py -B "$d/gallery.py"
& $py -B "$d/film.py" pair H U eight-pulse
& $py -B "$d/film.py" pair A P pulse
& $py -B "$d/film.py" pair V X varied
& $py -B "$d/film.py" pair A R first
& $py -B "$d/film.py" pair A T taper
& $py -B "$d/film.py" pair H S eight
& $py -B "$d/film.py" blind H U eight-blind
& $py -B "$d/film.py" blind A P pulse-blind
& $py -B "$d/film.py" blind H S blind
& $py -B "$d/recovery.py"
& $py -B "$d/bridge.py" T P U X DA DH
& $py -B "$d/cutreel.py" U:6,18,26 P:8,29 X:5,21,25 T:21 DH:25 DA:25 Z:9,17,25
& $py -B "$d/audit.py"
```

blind 每次重新随机并同时写新答案。成片用于观看，不能按哈希跨机器比对。jobs.csv 记录每次成功的原始任务、脚本使用的 prompt 编号、输出哈希、耗时，prompts.csv 保存相应原文。sparse 字符串按原生回报的步号排列，1 稀疏、0 非稀疏、? 为该步没有对应 native_block0 记录。尤其在热运行时并非每一步都有该条目，不用记录条数猜采样步数。runs.csv 保存实际二进制、启动命令及原生计数。每次重启的原始 stderr 和 native 日志另在实验根下。结果有小的重新编码浮动。

## 变台词的 8 步补丁试跑、精度长链与频段分解

先按开头说明生成 prototype.py 的 patchcheck 副本。重启一个没有禁用 CUDA 的 PowerShell，沿用同一 d、py、guard 的路径。

```powershell
& $guard -B "$d/batch.py" speech Y:8:30:base:H:2:vary:direct Z:8:30:adapter:H:2:vary:direct
& $guard -B "$d/batch.py" spectrum cross
& $guard -B "$d/batch.py" bitslong Q:4:36:base:A:2:dit8
& $guard -B "$d/batch.py" phaseband cross2
```

Y 和 Z 共享 H1，之后逐段采用相同的变台词与种子。整个进程使用简化版引擎，Y 不注入第二张量。Z 通过 adapter.py 加载已应用补丁的 handoff 与 refresh，按真实生成结果提交每一个后继，运行中不调用实验策略函数。仍然未启用导演、调度器、浏览器或预取并行。Q 的后一次从第 19 段继续，前 18 段有完整记录会自动通过。cross 与 cross2 分批生成 A16 与 H24 的互补历史，各项均保持真尾解码。

```powershell
$env:CUDA_VISIBLE_DEVICES='-1'
& $py -B "$d/crossover.py"
& $py -B "$d/grade.py" Q Y Z
& $py -B "$d/dynamics.py" Q Y Z
& $py -B "$d/ablate.py"
& $py -B "$d/test_patch.py" R S T P U W X J Z
& $py -B "$d/film.py" pair Y Z speech
& $py -B "$d/film.py" snap Y,Z 1,8,9,16,17,24,25,30 speech.png
& $py -B "$d/report.py" Y Z
& $py -B "$d/film.py" joins Z 9,17,25
& $py -B "$d/bridge.py" Z
& $py -B "$d/preview.py"
& $py -B "$d/events.py" A/R A/T A/P H/S H/U V/W V/X I/J A/DA H/DH Y/Z
& $py -B "$d/report.py" A R T P H S U V W X I J DA DH D N Q Y Z
& $py -B "$d/motion_summary.py" A R T P H S U V W X I J DA DH D N Q Y Z
& $py -B "$d/audit.py"
& $py -B "$d/verify.py" media docs
```

[介质清单](media.csv) 包含每个视频的字节数、帧数、时长和 SHA-256。仓库原有 .gitignore 忽略 MP4，视频保留在本机报告目录，在别处仅复制 Git 跟踪文件不会传走这些视频。
