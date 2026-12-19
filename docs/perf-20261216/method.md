# 数据口径与复现

[总报告](README.md) · [按时间落盘的记录](CHECKPOINTS.md)

## 先看数据层次

| 问题 | 入口 | 口径 |
|---|---|---|
|用户当时等了多久|[live.csv](live.csv) · [live-summary.csv](live-summary.csv) · [tracks.csv](tracks.csv) · [gaps.csv](gaps.csv)|12 月 16 日 resolution 版历史事件与对应段文件，秒。只保留序号、相对间隔、构建及性能字段；没有人脸向量、聊天文本、媒体或访问凭据|
|排队、传输与待机|[native-live.csv](native-live.csv) · [local.csv](local.csv) · [idle.csv](idle.csv) · [storage.csv](storage.csv)|本地 GET 同一批已发布文件，历史手机端时序。时间戳按各自钟做差，跨端没有 NTP 校准。storage 的时间是毫秒|
|现在重新渲染|[measure.jsonl](measure.jsonl) → [segments.csv](segments.csv) → [summary.csv](summary.csv)|单用户，单 GPU。计时为毫秒，duration_s、start/end 为秒。CSV 的 n 是段数，后缀 50/95 为各列样本分位；margin 是成片时长减用时，budget5 是 5000 减用时。cache_hit 是整体状态，不能代替 prompt 分项日志|
|冷进程、显存|[startup.jsonl](startup.jsonl) · [launch.csv](launch.csv) · [示例采样](Confirm-gpu.csv)|各组开一个新进程，每次启动前检查空闲。ready_s 是引擎自报，launcher_s 包括探测。NVML 全板 100 ms 采样，汇总取每段采样峰值再做分位。其他应用、显存池、WDDM 和热状态都影响结果|
|性能剖析|[cpu.csv](cpu.csv) · [cpu.folded](cpu.folded) · [codec.csv](codec.csv) · [web.csv](web.csv) · [web-cpu.csv](web-cpu.csv) · [gpu-events.csv](gpu-events.csv) · [native.csv](native.csv)|CPU 栈、剖析与无探针耗时分开。GPU 启停是同一 stream 上的事件，分层范围可能嵌套。真实浏览器和发布回放不是同一次运行|
|版本与上游|[环境](environment.json) · [Git](git-compare.txt) · [首次查询](heads.json) · [升级实验](upstream.py)|同 GPU 及权重。对比使用无扩展的同一 API 子集，预热第 0 次单独留存|
|链路一致性|[条件](continuity.py) · [Ref2VA](ref2va.py) · [发布后度量](metrics.py) · [颜色](color.py) · [汇总](quality_summary.py)|只用本轮生成的虚构成年主持人素材，主结果按段聚合。相邻段相关，同一场景的不同分支共享根，样本量不能按帧数计算|

## 实验索引

- Confirm 用 euler，Real 用 euler_ancestral，均采用长文本。Euler 是首轮 euler，有部分 CPU 工作重叠。EA 是早期短提示与重复缓存。Tiles 是加分辨率的 Real 类实验。启动参数的 sampler 允许被请求覆写。
- Auto、K10、Reuse、Int4 分别切 graph auto、topk 0.1、step_cache reuse、INT4 解码。Pair4 尽量对齐 Real 的提示与种子，关闭条件缓存。Combo 是 INT4 与 topk 0.1 组合。Saved 组合为 512×640、INT4、请求关 Spark、Graph auto、关 Anchor。不同组会使用新 take 文本，完整解读要看每组原生分项。
- Dense、OnOnly、On4096 共用一个进程和 Dense-gpu.csv。Timed 是重链的计时副本。NS、NS2、CUPTI 不在性能分组。目录原有 [bench.py](bench.py)、[isolated.jsonl](isolated.jsonl) 和 [probe.py](probe.py) 留作先导痕迹，不合入主样本。
- 双精度计时以 Windows perf_counter 为准，跨文件用 epoch 做粗对齐。浏览器事件来自实际使用；隔离测试不包含交互、私有台词、导演等待、网络、用户操作、失败重试和播放。测试顺序固定，无多机复现，p95 为 NumPy 线性插值。两次或四次的 p95 接近最慢点，适合找方向，不作为 SLA。

## 复算与重跑

在仓库根目录，使用项目 Python。只想复核数字和图时无需 GPU。下列命令会从目录内已有数据重建表或 SVG，可在拷贝中执行。

~~~powershell
$dir = 'docs/perf-20261216'
$python = '.venv/Scripts/python.exe'
& $python "$dir/summary.py" Confirm Real Tiles
& $python "$dir/quality_summary.py"
& $python "$dir/charts.py"
& $python "$dir/gpu_chart.py"
& $python "$dir/nsight.py"
& $python "$dir/scale.py"
& $python "$dir/pipe_chart.py"
& $python "$dir/budget.py"
& $python "$dir/quality_chart.py"
& $python "$dir/verify.py"
~~~

[history.py](history.py) 的首个参数为本机历史会话目录名，--local 会按原路径 GET 已有媒体；[observed.py](observed.py) 使用同一参数扫描待机与服务日志。两者均依赖本机留存，原始私有日志不进交付目录。[watch.py](watch.py) 用公共 git ls-remote 和 GitHub API 检查当前 HEAD 及最新发版。

重新跑 GPU 必须另建临时 PERF_ROOT，把对应 release 的 app、bin、characters 中的配置与 runtime/engine.json 复制到副本，模型只读沿用 D:/AI/models，保留工作目录在仓库根。计时脚本用自身位置作输出目录，重跑时放在新目录，JSONL 是追加模式。临时目录不应包含在线用户目录。不要并行跑两个 GPU 组。先用 [lab.py](lab.py) 中的 idle_check 确认 8870 无会话、8766 休眠、空闲显存大于 19000 MiB 且 GPU 利用率不超过 10%，再由脚本自行启动 127.0.0.1:19876。监视线程随挂断记录变化、线上活跃或临时目录出现 halt 文件而退出自己的引擎。

- [matrix.py](matrix.py) 参数示例为 Confirm 320x512 384x640 或 Real 384x640 320x512。计时版先执行 [instrument.py](instrument.py)，要求与 release 对应的 MSVC、CUDA、obj、lib 及源码齐备。随后跑 Timed 384x640，再由 [native.py](native.py) 读取临时日志。
- [replay.py](replay.py) 和 [web_replay.py](web_replay.py) 要先有 EA 的合成样本。重做画质分数需要对应临时视频、YuNet 和 SFace INT8 权重。上游需要已验哈希、分别解压到 PERF_ROOT 下 cu128、cu134 的官方 Windows 包。大文件、权重与素材不打包。
- 实验从未给 8870 发送新对话、改变设置或重启。早期组到 Confirm 沿用 Tela 用户缓存目录，可写入合成提示缓存。Tiles 起单独指定临时 TELA_CACHE，并复制已有的约 10 GB W4A4 缓存。上游和 Ref2VA 再分目录。没有清理用户原有缓存或修改状态指针。结束时仅移除本次实验临时目录内 3 个新建 W4A4 缓存文件，合计 30,257,521,608 字节。


### 补充实验

- [silent.py](silent.py) 用不同 seed 测 68 + 6×85 连续待机。[presets.py](presets.py) 接受 Presets 352x544 448x640 或 Budget 352x544。后者 INT4 / 3 步 / topk 0.2。它们读取同一 release 副本，单独写日志。与自定义尺寸的 CPU 波动不能精确配对。
- [overlap.py](overlap.py) 分别传 int8 与 int4，依次对比串行与提前发布候选的节拍，输出中间 hash 为 SHA-256 前 16 个十六进制字符。[compare_pipeline.py](compare_pipeline.py) 另以完整 SHA-256 和解码值交叉核对。[repeat_publish.py](repeat_publish.py) 对两段固定输入做 24 次 CPU 转码复核。
- 上游各组用 upstream.py 加一个 tag。fork、cu128、cu134、cu134-auto、cu134-reblock、cu134-fp16、cu134-lift 为第一组，cu134-low、cu134-aspect、cu134-match 为低网格补测。临时目录内如存在 queue-lift 文件，fp16 结束会自动接 lift。先看控制台与 native 日志确认没有请求失败，再用 up_audit.py、up_quality.py、lift_pairs.py 分析。低网格对照是指定尺寸直出，其余均验证输出为 384×640。
- 先执行 continuity.py 再执行 ref2va.py，随后 metrics.py pairs。extended.py 复用相同父段追加长链，结束执行 metrics.py extended。quality_summary.py 将生成用时与成片度量联结。long-chain 的 20 个段位会包含既有头几段，无需再次累计成渲染样本数。early 试读不进入最终文件。
- Nsight Systems 保存原始报告及 SQLite 到临时目录。nsight.py extract 才会读原始数据库，普通 nsight.py 从已交付的逐内核 CSV 重绘。为保护本机路径与进程信息，未将原始系统级报告放入文档。
