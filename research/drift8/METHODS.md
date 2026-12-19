# drift8 复核说明

## 来源与隔离

- 只读使用 [drift7 父链](../drift7/lineage.csv) 的 live 行及相应归档。I2 标识 `3fdb708b778702e1600815cc`，位于 `releases/latent-20261214-live/runtime/h3idle/archived-cast`。核对提交回执、请求正文、父摘要、输出尾张量及 drift7 的提交记录。I2 发布片 119 帧，SHA-256 为 `3d622bcb2f6da03442865f1d175d969e09c7d8c10094ff43bbc5a753f3cd07f1`。I2 尾张量摘要为 `30bb473b74c2c9ed06ef0fd751efe7cd572b92bf1582b6c4b126a9a2ce19d11d`。目录名沿用部署端，判定使用提交正文及摘要。
- 主链提示与 I2 和每个线上续段按 UTF-8 逐字比较，正文摘要 `348521b8fbb450da6e4295f1bd02adcfac5b73b36972e16b0cd96380ff7e83da`。见 [主链首段 API](jobs/same1.api.json)、[引用首段 API](jobs/ref1.api.json)、[直连首段 API](jobs/direct1.api.json)。全部使用高对比、硬阴影、固定景别提示，没有沿用 drift4 当时的柔光正文。
- 使用 [drift4 的 V1 复刻说明](../drift4/workflow.md)和作者节点快照 `4142527`。本次从 `fix2 / fix3` API 图生成实验图，复制作者、KJNodes 及已修复权重键前缀的 Turbo 加载器到本实验私有目录。节点图和回执按段保存在 [jobs](jobs/)。[run.py](run.py) 只对 8766 读健康状态，任务仅发给 127.0.0.1 的 18798 端口。私有输入、输出、临时目录及内存库，退出关闭自建进程。线上服务和实验共享一张 4090，非独占测速。
- [settings.csv](settings.csv) 每行对应一次提交，记载源文件、父摘要、权重、种子、实际切点和帧数。线上权重名按 drift7 的[同版重放参数](../drift7/lab.json)标注，采样器取实际逐段请求。Sato 的 `seconds` 是提交到取回成功回执的墙钟时间，包含模型换入、采样、AV 解码和累计保存。每次提交后额外让出 5 秒，不计入该列。详见 [render.log](render.log)、[direct.log](direct.log)、[comfy.log](comfy.log) 和 [verified.csv](verified.csv)。

## 工作流与分叉

| 项目 | live | same / direct / ref |
|---|---|---|
| 历史图像 | 同一 I2 的最后 7 个时间位置 | same 和 ref 先从 I2 发布片末 22 帧经 VAE 编码。direct 首段从同一 I2 尾张量读入 |
| 续段 | 7 个 latent 时间位置作 canvas 前缀，跳过子段前 22 帧 | Native Guide 从第 0 帧引导，强度 1，22 帧，保留秒数和过渡均为 0。第 2 段起各读上一段保存的 37 个视频时间位置中的末 7 个，连同音频上下文 |
| 尺寸与段长 | 320×512、24 fps，141 发 119 | 320×512、24 fps，5 秒参数落到 124 帧，按实际切点计算净增 |
| 模型 | FL2VA，线上重放采用 INT4 文本权重 | FL2VA INT8 ConvRot 接 ref2va 插槽，Qwen3VL 32B NVFP4 AWQ，视频 VAE INT8，音频 VAE FP32，KJ Sage |
| LoRA 与采样 | FL2V Turbo v1.0 权重 1，4 步 euler_ancestral，CFG 1，seed 43 | Ref2V Turbo 4step v0.1 权重 0.75，simple 调度，7 步 res_multistep，denoise 1，seed 43。关闭提示优化，未另加 shift |
| 音频 | none | generated。切片器仅接图像，首段无真实音频输入。打分和对比视频均不使用音频 |

1. [Native Guide](../drift4/author/nodes.py#L6155) 把前一段尾部作为一个运动引导放在第 0 帧，模型重画重叠区。切勿把 7 个 latent 时间位置等同于 7 次采样。direct 只为起始视频张量加 batch 维，校验浮点 payload 字节完全一致。线上尾张量没有音频，另配 1 个全零音频时间位置，尺寸按本机 AV 格式 `[1,32,2,1]`。这使直连实验仍含音频条件差异。
2. 每轮将累计片末 8 秒同时送入 seed_video 与 seed_ref_video。[正文绑定](../drift4/author/nodes.py#L4129)只取被引用媒体，已在 [CPU 核验](transfer.log) 中复查，原文绑定 0 个，追加空格和 `<Video 1>` 绑定 1 个。ref 的[视频参考](../drift4/author/nodes.py#L4416)强度 1，保留片头，截到 17k+5 帧。I2 的 119 帧保留前 107 帧，此后取累计片末 192 帧中的前 124 帧。参考末端比最新帧早 68 帧，引导仍紧贴上一段尾部。这些参考帧数由输入长度和节点代码推出。
3. [自动切点](../drift4/author/stitch_continuation.py#L242)在名义 22 帧前后搜 20 帧，使用 8 帧的标准化 48×48 灰度特征匹配。丢弃旧片重叠尾，接上整条续片。mean + contrast 按重叠区前 8 帧各通道均值和标准差，对整段做 `(新像素 − 新均值) × clip(旧标准差 / 新标准差, 0.5, 2) + 旧均值`，最后截断到合法范围。音频重叠选 from source。调色在保存生成 latent 之后，ref 的下一轮画面引用仍会读到调过色的累计片。
4. [overlap.csv](overlap.csv) 的通道增益用导出视频重算，是有编码误差的估计。重叠 MAE 比相同时间的 8 帧，接缝 MAE 比切点相邻 2 帧，均为 8 位三通道绝对差均值。两种 MAE 都受运动影响。`latent_corr` 对照上段末 7 与本段开头 7 个视频时间位置。首次均以 I2 尾作对照。
5. [transfer.py](transfer.py) 在 CPU 对线上真实 141 帧原片调用作者 Stitch，递推使用上一次调色输出的尾段，保存 8 位 BGR 数组，不改变生成输入，不再转码。只比较各自净新增 119 帧，基线是同批未调色原片。见 [切点及作者输出](transfer_cuts.csv)。[rejoin.py](rejoin.py) 固定 ref 实渲原片和切点，分支独立维护上次浮点结果，在内存中按作者公式分别关调色、只调均值、调均值和对比度。它测同一片源的后处理差异，不能代表关闭调色重新生成下一段的结果。

## 指标与时间口径

- [measure.py](measure.py) 直接调用 [drift7 指标](../drift7/score.py)，原尺寸 OpenCV BGR2GRAY，8 位 Y′。σ 是单帧全图像素标准差，E100 是 3×3 Sobel 梯度模长大于 100 的像素百分比。E100norm 先将梯度乘 75/σ。脸框外 E100 即 E_out，以全图面积为分母。`out_rate` 分母仅框外，区域含头发、服饰、背景。框越界时先裁到图像内部。无框时不把全画面记作框外。分母帧数为 box_n，校验 E_in + E_out = E100_when_box。逐项回归见 [agreement.csv](agreement.csv)。
- YuNet 逐帧检测，选最大脸，按两眼配准至 (60,100)、(140,100)。额头、双颊椭圆与沿鼻尖的鼻梁带构成皮肤代理。white240、鼻梁及额头近白是各区 Y′≥240 的百分比。亮差为 `100 × (G0.85(Y′) − G6(Y′)) / (G6(Y′) + 1)` 的区内 P99，G 是配准后高斯模糊，逐帧取分位再求均值。R_B 为皮肤平均 R−B。近白受曝光影响，不能直接测物理油脂或反射率。
- [segments.csv](segments.csv) 原字段按 drift7 的眼距门限统计，faces 为入选帧数。另将全 1 有效图同样配准，皮肤并集、鼻梁带各自至少 99% 位于画内才计入 `ok_*`。更严格的 `center_*` 还要求眼中点横坐标 80–240、眼距 64–106 像素，用于检查构图偏移。几何筛选不能保证每个点都落在皮肤。缺测留空或 NaN，合格帧里的真零才写 0。[逐段.csv](逐段.csv) 中文简表用 ok 口径。亮度低于 160 只作暗脸提示。图和视频每秒合格帧少于半数时隐藏局部值。
- 主表 net 取每次首次保存累计片的净新增尾部，从父片长度到本轮末尾，避免历史片段反复编码。live 为线上实际发布版，step 0 为父段。post 为离线后处理实验。[views.csv](views.csv) 的 raw 对应同一批新增帧的原片，final 取最后一次累计成片上的同一时间区间，edit 在最终成片上按相邻真实切点分段，edit_full 取每次当时拼上的完整 124 帧，后者含未来会被替换的部分。
- [steps.csv](steps.csv) 的 seam 为本段首窗减上段末窗，inside 为本段末窗减本段首窗。分别提供 1 帧与 12 帧，正值表示增加。[split.csv](split.csv) 给出可测次数、正向次数、合计、均值和绝对均值。edit 用成片真实切点，net 用新增时间边界。只有所有窗口齐全时合计才等于首尾净差。[equal.csv](equal.csv) 按共同新增时间截取，[paired.csv](paired.csv) 在同一时间位置逐帧做实验减对照，post 配 live_raw。各自采样不同，时间对齐不保证姿态相同。
- [compare.mp4](compare.mp4) 用各链最终累计片和线上发布版，保留 I2 最后 2 秒时间轴，原速并排。Sato 首个切点比新增时间零点早 22 帧，所以标记会在父段末尾切到 #01。各列头部显示当下来源段，底部用同一秒源帧均值，按 [video_windows.csv](video_windows.csv) 绘制。没有逐列补亮、锐化或变速，视频再次编码，仅供肉眼比较。数值从拼版前的源视频计算。

## 本机复查

在仓库根目录运行。前两条命令组会触发真实渲染或重算后处理，已有成功生成回执会跳过。复算依赖本机已归档的 drift7、模型及环境。

```powershell
$py = '.venv/Scripts/python.exe'
& $py -B -u research/drift8/run.py same ref
& $py -B -u research/drift8/run.py direct
& 'C:/AI/ComfyUI_41/ComfyUI-Easy-Install/python_embeded/python.exe' -B -s research/drift8/transfer.py
& $py -B research/drift8/tables.py transfer scan
& $py -B research/drift8/rejoin.py
& $py -B research/drift8/diagnostics.py
& $py -B research/drift8/publish.py
& $py -B research/drift8/compare.py
& $py -B research/drift8/check.py
```
