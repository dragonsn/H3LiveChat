# 实验方法与复现

[摘要与结果](README.md) · [逐时记录](JOURNAL.md) · [源文件与权重缓存哈希](inputs.json) · [资源](resources.csv)

## 对照范围

- 发布树是 releases/latent-20261214-live，仓库顶层 app 不是同一版本。只从发布树读取代码、引擎参数、二进制和启动记录。没有写发布树、线上配置、会话 state 或权重。实验不用导演网络，不请求 8870 生成，不启动线上引擎。GPU 作业在 127.0.0.1:19877，本地片段保存在 C:/H3lab048/recover1217。
- 基线用 RTX 4090、发布版 Tela 0.5.19 fork、384×640、Euler、CFG 1、shift 6/3、DiT W4A4、text W4A8、VAE enc INT8 / dec INT4、Spark 4096 / 0.20 / 0.20、CUDA Graph auto、Anchor 0.25、encode_cache on、ref_cache off、step_cache off。已保存的 Turbo 四步 LoRA 强度 1，另一项 0，未更动。配置 steps 和 debug.steps 均是 4，debug.spark 的旧值被 resolve_spark 覆盖。4 和 8 步均核对实际 attention_steps。8 步是同一 Turbo 上多走四步，不能等价为普通八步模型。
- 与[旧链](../prefixstream-36-20261217/README.md)共用虚构成年主持人素材、续段提示和固定 seed 44。把 [input.png](../prefixstream-36-20261217/input.png) 作为首段 refs，续段无图。使用复制的 handoff、engine、media、postprocess 模块。逐段生成音频，首段 124 帧，续段 141 帧中冻结前 7 格、22 帧，首 22 帧静音，实际发布 119 帧。全片在 24 fps 下 36 段 4,289 帧、30 段 3,575 帧。每次出片用 color-soft-v2 和 CRF 27、480k、24 fps。独立原片列 raw 表示 Tela 返回的 MP4，仍经过原生视频编码。旧链 old36 才是原始 RGB。
- 同一配对从首次分叉前的真实 sidecar 和发布校色历史开始，后续严格沿新分支反馈。CSV 的 origin 标明复用段，不能把它们当成独立样本。取同一链首段多帧为共同身份参考。主链重复台词是压力测试，容易诱发字幕和动作循环。字幕也可能影响全图测量。8 步和 4 步各用自己的首段，绝对值不宜跨根作强因果解释。
- 每条原生请求由脚本直接提交，使用发布路径的二进制 canvas、父摘要校验、原生采样、独立解码、发布与保存。没有浏览器、导演、调度队列、语音识别或网络播放链。为遵守主机内存限制，将隔离启动参数 ram-budget 从 64gb 降为 10gb，文本权重 mmap、编解码按需加载，只在副本的进程内允许这一个 host_ram_insufficient 驻留原因，其他故障照常中止。发布端内联运行。钟表时间含备料、HTTP、解码、裁剪、后处理、落盘，不含首次起服或评测。监控数值是约 0.1 秒间隔整卡 NVML 和进程树工作集采样，不能当成单算子精确峰值。CPU 评分和压片在独立禁用 CUDA 的进程，不计入引擎树。
- 监控用 Windows Job Object，先检查再启动，curl.exe --noproxy "*" 连续查 active_sessions，非零或异常立即终止整个实验 Job。超时 3.6 秒，独立循环检查 4.15 秒陈旧上限。原生程序单进程工作集硬上限 11,500 MiB，进程树 RSS 超过 13,700 MiB 即停。每次重启前连续 3 次空闲且休眠，再查整卡和端口。健康记录见每作业 .health.csv，显存和工作集见 .gpu.csv。绝对 epoch 为秒。只从已有完整 JSON 的段后继续。

## 指标如何读

每段从第一个新帧起每 8 帧抽样。余弦取中位，普通画面量取均值。各表最后六段是先按段算、再等权平均。只有单条高度自相关的链，不报告把帧当独立样本的显著性。见 [signals.py](signals.py)、[grade.py](grade.py)、[dynamics.py](dynamics.py)。

| 字段 | 定义和局限 |
|---|---|
| cos / faces / sampled | 延续仓库 YuNet 0.65 和 SFace INT8。取最大脸、宽 ≥30。对齐后向量归一，根为首段向量均值再归一。首段有自参照。漏检计数单列。跨画风和跨人物不适合直接打分 |
| warp / warp90 | 以双眼中点、眼线和眼距消平移、旋转和缩放。鼻尖和嘴角三点到首段中位构型的 RMS 距离，单位为眼距百分比，取段内 p50 / p90。说话、转头和检测误差也会影响，不等于纯畸变率 |
| e100 / lum / sigma / warm / clipped | 灰度 Sobel 模长 >100 的面积百分比、灰度均值和标准差、R−B 均值、任一通道达到 255 的百分比。强边增加也可能是描边和噪点 |
| cambi | FFmpeg 自带 libvmaf 的 [Netflix CAMBI](https://github.com/Netflix/vmaf/blob/master/resource/doc/cambi.md)，同片双输入，默认无参考，每 8 帧平均。测平滑区渐变断层。不要将低数值解读为没有色斑或细纹 |
| chroma / stripe / cheek | YCrCb 两色度平面上，σ=1.25 与 5 的高斯差，取二维色度向量 RMS。stripe 先按行、列分别均值后算合成 RMS。cheek 在 SFace 112² 对齐图的两片 16×17 脸颊分别计算再平均。会受光线、表情、衣服和背景细节干扰 |
| ripple / fringe | 原分辨率最大脸框裁到眉上至下颌附近，灰度减 σ=1 平滑，24² Hann 窗步长 12。频率半径 0.25–0.49 周期/像素中最大振幅 a，乘以 a² / (0.01 + 半径 >0.12 的半谱总功率)，取各块 p95。fringe 为分值 >1 的块百分比。对约 2–4 像素周期纹敏感，不给出人眼可见阈值。见[固定图加噪对照](sensitivity.csv) |
| seam / ratio / peak5 / peak1s | 8 位 BGR 全图相邻帧 MAE。切点、切点除以新段内部均值、切点及之后 5 个间隔的最大值、首秒内含切点最大值。首段无切点。未把运动归因于故障。首秒大幅说话动作也可能产生峰值 |
| motion / flow / flow_cos / lag2 | 所有段内相邻帧平均 MAE。头肩区每 3 帧一次 Farnebäck 光流，三倍下采样后恢复像素单位，8×10 向量网格取平均模长及跨段展平余弦。lag2 为隔两段。tail_repeated 是完整尾张量 SHA-256 在同链是否重复。still / freeze 是帧差 <1 的间隔数 |
| audio_db / voice_frac / db_step | 成片音频转单声道 24 kHz。全段 RMS dBFS、20 ms 块功率 >−50 dBFS 的比例、交接两侧各 50 ms 的 RMS 绝对差。静音与换气影响很大，不能代替听测、识别和口型同步测试 |
| z_hp / z_diff / z_hi | 返回的 24×7×40×24 FP32 尾部，中心减上下左右均值的 RMS（边缘环绕）、相对首尾张量的逐元素 RMS、每通道每时间格的正交二维 DCT 功率取平均后，归一化空间频率半径 >0.75 的非 DC 能量份额。z_lo 则 <0.25。触发只用前两项 |
| *_ms / gpu_mib | total_ms 为直接串行耗时，dit_ms、encode_ms、decode_ms 为 Tela 计时，prepare_ms 含数据校验与 Python 干预，publish_ms 含尾图/编码/保存。gpu_mib 含桌面和系统已有进程。不能用跨次总耗时的小差推断新增成本为负 |

## 实现线索

[Self Forcing](https://arxiv.org/abs/2506.08009) 讨论模型训练期间与实际递归时所见历史不同。[FreqForcing](https://arxiv.org/abs/2607.27110) 在另一个模型从低频锚注意力修正漂移。此处直接量测 H3 的输出尾张量，不假设低频结论跨模型成立。仓库已有 [Anchor](../anchor-toggle.md)、[每段附图与周期附图](../perf-20261216/quality.md)、[连续 VAE](../prefixstream-36-20261217/README.md) 和[部分重采](../secondpass-20261217/README.md)。本次做的是对每个去噪步实际读到的条件做替换实验，并在同一个固定 7 格预算里分配干净历史与近期运动。没有改模型、训练校正器或给后处理加锐化。这里的原创是针对该 fork 的设计和验证，不作首创优先权声明。
