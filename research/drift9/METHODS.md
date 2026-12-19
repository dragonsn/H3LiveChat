# drift9 实验与复核

## 实验设计

两次都从 [drift8 的 I2](../drift8/lab/input/I2.mp4) 末尾重新开始。文件为 320×512、24 fps、119 帧，SHA-256 为 `3d622bcb2f6da03442865f1d175d969e09c7d8c10094ff43bbc5a753f3cd07f1`。线上 I2–I11 与原 ref 取自 drift8 对应的真实归档。线上用来回答同一时刻的观感差异，检验加词效果则与原 ref 比。两条实验保留原高对比、硬阴影、表情和动作正文，正文 SHA-256 为 `348521b8fbb450da6e4295f1bd02adcfac5b73b36972e16b0cd96380ff7e83da`。

**A（lock）** 在原文与末尾的 `<Video 1>` 之间插入以下文字。[提交图](jobs/ref1.api.json)

> The camera is locked on her face for the entire shot. Her head stays perfectly still, her face centered and fully visible from forehead to chin in every frame. Her eyes stay at the same position and the same distance apart on screen. Keep the exact same framing and camera distance throughout. No head turn, no leaning, no camera movement, no zoom, no pan, no tilt, no cuts.

**B（lockB）** 在原 ref 全文之前加以下文字，保留结尾的 `<Video 1>`。[提交图](B/jobs/ref1.api.json)

> Static locked-off tripod shot. Her entire face stays exactly in the center of the frame. She holds her head motionless facing the camera. Her nose stays on the vertical centerline. Fixed camera, identical framing and face size from start to finish.

两个版本分别检验整段约束的效果。A 和 B 的位置、长度、说法一起变了，不能单独归因于哪个词或位置。未改参考强度、引导、曝光、调色、种子或采样器。

## 渲染与时间

[replay.py](replay.py) 调用 [drift8 渲染器](../drift8/run.py) 和 drift4 的 fix2、fix3 图。生成前逐段与 drift8 ref 相应 API 作字典全等比较，随后仅修改节点 328 的 prompt。两条链各有自己的临时目录、输入、输出和回执。按顺序在本机 127.0.0.1 的 18798 端口运行，每次提交前只读 8766 健康状态并等空闲。结束只关闭本次启动的私有实例。

* SatoDive 为 Ref2V Turbo 0.75、simple、7 次 res_multistep、seed 43、生成音频，提示优化关闭。滚动引用累计片末 8 秒，第一段从 I2 发布片起步，此后使用本支上一个 AV latent 的末 7 个视频时间位置。沿用 22 帧 Native Guide、自动对齐、8 帧匹配窗、mean + contrast。参考裁切、节点版本和加载器沿用 [drift8 方法](../drift8/METHODS.md)。
* 线上发布片采用 7 个 latent 时间位置的前缀、4 次 euler_ancestral、seed 43。每段 141 帧跳过 22 帧，I3–I11 共 1,071 帧。统一时间窗按续写帧号对齐。I2 本身不计入续写帧数。两边同一时刻可能处于不同姿态。
* `net` 是 drift8 主表口径，每段取该次导出超出父片长度的新帧，避免将十次编码后的画面当成首轮输出。`raw` 取生成原片中对应的尾部。`final` 取第 10 段累计成片的同一批时间窗。自动拼接会重画前一段的末尾，累计成片也会多次转码。对比视频用 final 和线上发布片，从 I2 之后的第 0 帧开始，片头不插父段或标题卡。视频段号按实际拼接切点切换，因此可能比净增段号提前。
* CSV 以 0 为首帧，start 含、stop 不含，单位为帧。paired 表的 first、last 均为实际入选帧，包含两端。段序号从 1 开始，线上 step 1 对应 I3。settings 的 cut 是含父段时间轴上的切点。seconds 为提交至收到回执的墙钟时间，含采样、解码和累计保存，不含段间 5 秒暂停。机器共享一张 4090，时间差不宜归因于文本长度。

## 判读规则

[metrics.py](metrics.py) 重新解码原尺寸视频，复用 [drift8 的测量](../drift8/measure.py)和 [drift7 的配准与亮差](../drift7/score.py)。[check.py](check.py) 重新比对线上和原 ref 逐段指标，记录 [误差](agreement.csv)。所有局部数值只对合格帧求均值，空项表示无样本。按全帧均值汇总，未做逐段等权。报告中的 0.00% 有时是四舍五入，精确值见 CSV。

* **有效脸 ok**。YuNet 置信度门槛 0.65，选最大脸，水平眼距在 44–132 像素之间，按双眼配准。额头、双颊和鼻梁组成的测区以及鼻梁带本身，分别至少 99% 在画内。该规则仍可能允许发际、下颌或部分脸缘被裁。首次失效时间指这个门槛首次未通过的时刻，不能当作人物完全消失的时间。
* **构图**。center 沿用 drift8，额外要求眼中点横坐标在 80–240、眼距在 64–106 像素之间。另设较严的 stable 诊断，眼中点相对 I2 最后 12 帧均值的欧氏位移不超过 16 像素，眼距变化不超过 10%，同时要求 ok。镜头或人物运动都可能改变这两项。background 表取每个净增段末帧，灰度高斯模糊 σ=5 后前 28 行平均最亮列，仅用于辅助定位肉眼可确认的灯斑。灯斑被裁或变暗时最亮列可能落在头发上。
* **画面**。Y 为 8 位 BGR2GRAY 全图平均亮度，sigma 为单帧全图亮度标准差。E100 是 3×3 Sobel 梯度模大于 100 的像素百分比。E100norm 在阈值判断前乘以 75/σ。E_out 是脸框外强边占全图的百分比。
* **面部**。skinY 为皮肤亮度，R_B 为皮肤红通道减蓝通道，skinS 是 HSV 饱和度。white240、nose_white 分别是皮肤和鼻梁 Y′≥240 的像素百分比。nose_p99 是鼻部局部亮差百分数，先在每帧取 `100 × (G0.85(Y′) − G6(Y′)) / (G6(Y′) + 1)` 的第 99 百分位，再跨帧平均，G 为高斯模糊。近白受曝光影响，局部亮差也受姿态与纹理影响，两者都不直接测反射率。
* **拼版**。画面保持源尺寸，无裁脸、增亮、锐化或变速，静音。每秒指标来自拼版前的源片，有效帧少于该秒一半时隐藏面部值。[视频脚本](movie.py) 对成片逐帧回读，分别校验列位置、尺寸、帧数、帧率和各列对源帧的平均绝对像素误差。

## 本机复算

从仓库根目录运行。前两条渲染命令会跳过已有成功回执，复算只需后面的命令。保留 drift4、drift7、drift8 目录和原始发布片。movie.py 参数指定主对比右列，另输出四列全对照。

```powershell
$py = '.venv/Scripts/python.exe'
& $py -B -u research/drift9/replay.py
& $py -B -u research/drift9/replay.py B
& $py -B research/drift9/metrics.py
& $py -B research/drift9/check.py
& $py -B research/drift9/chart.py
& $py -B research/drift9/movie.py lockB
```
