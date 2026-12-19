# 2026-12-17 语音输入离线对照

**优先试原音 → Silero → Qwen3-ASR-0.6B，保留 800 ms 起说缓存。** 这是针对含噪、口音英文优先的选择。服务端不默认叠加降噪。若只接受几十毫秒的 CPU 解码，保留 SenseVoice 并试 auto。全程 CPU，未操作 8870。

| 含噪主指标，% ↓ | 仓库配置 | 同一切分改 auto | 0.6B，400 ms | **0.6B，800 ms** | 相对仓库变化，百分点，95% 配对区间 |
|---|---:|---:|---:|---:|---|
| 中文 CER | 7.59 | 7.47 | 7.55 | **6.68** | −0.91 [−2.40, +0.69] |
| 英文 WER | 7.86 | 6.89 | 4.90 | **5.00** | −2.86 [−5.03, −0.92] |
| 口音英文 WER | 18.23 | 18.06 | 14.52 | **13.47** | −4.76 [−7.59, −2.01] |

每行 60 个不同原句，各混入 0、5、10 dB 三档真实背景。相对 auto，推荐组合的三行变化依次为 −0.78、−1.89、−4.59 个百分点。中文区间跨零，证据不足以承诺改善。**400 ms 和 800 ms 指起说时保留的历史音频总量**，两者均用 800 ms 静音收尾。首选 800 ms 是因为少切句首，普通英文的两档差距很小。

**1.7B 在含噪口音英文取得最低点估计，但额外等待未必值得。** 同用原音与 800 ms 缓存，1.7B 比 0.6B 低 0.99 个百分点，配对 95% 区间 [−2.94, +0.90]，仍可能持平。另取同一批 36 条口音英文单测，1.7B 的解码 P50/P95 为 1121/1296 ms，0.6B 为 583/683 ms。

## 按使用场景选

| 场景 | 本次观测 | 建议 |
|---|---|---|
| 中文 | 原音 FireRed + 1.7B，干净 1.73%、含噪 4.00%，为完整集最低 CER。FireRed + Paraformer 含噪 4.50% | 若业务允许显式结束录音，这两组值得试。实时中文优先考虑 Silero 800 ms + Paraformer，含噪 6.02%，英语明显退步，只适合确定为中文的入口 |
| 英文 | 干净原音 Silero 或 FireRed + 1.7B 均为 1.89%。含噪 FireRed 搭两档 Qwen 都为 4.51% | 实时用原音 Silero + 0.6B，含噪 4.90%（400 ms）或 5.00%（800 ms）。1.7B 偶发跨语种输出，见 en22_5 |
| 口音英文 | 干净时原音 FireRed + 1.7B 最低为 8.54%。原音 Silero 400 ms + 1.7B 为 9.06%，0.6B 为 9.41%。含噪时原音 Silero 800 ms + 1.7B 最低为 12.49%，0.6B 为 13.47% | 噪声大时按时延预算选两档 Qwen + Silero 800 ms。TEN + 0.6B 同为 13.47%，但截至片尾未交付按空计时变为 59.93%，0.6B + Silero 800 ms 为 16.09% |
| 含噪混合输入 | 0.6B + Silero 800 ms 在餐厅背景的三项分别为 19.37%、13.65%、24.09%，仓库配置为 23.20%、25.71%、30.03% | 先保留原音，重点复测餐厅人声。每种语料每场景仅 10 句，场景难度还混有句子差异 |

[按场景汇总](scenes.csv) 显示，原音 Silero 的 6 次漏检全部出现在餐厅背景，30 次片尾仍未收尾也有 25 次来自这一场景。若录音没有送达，单换 ASR 无法补救。这是后续最值得用设备实录验证的场景。这里的“最低”按同批完整集、文件结束可强制送出的错误率比较。**不能直接把最低 CER 的 VAD 换到实时入口**。例如 FireRed + 1.7B 含噪中文有一部分到文件末端仍未收尾，若此时按未返回记空，CER 从 4.00% 升到 28.55%。Silero 800 ms + 0.6B 同口径为 14.93%。两种口径都保留在 [metrics.csv](metrics.csv)。

### 实测覆盖

- SenseVoice INT8（zh、auto）、FunASR Paraformer INT8、Qwen3-ASR-0.6B INT8 均跑了三种 VAD × 三种前端 × 720 条语音，另跑 Silero 加长缓存。每个检测器、前端还跑了四档阈值和 60 条背景。起说阈值扫描只算检测，ASR 按主阈值推理，另做关阈值补测。
- Qwen3-ASR-1.7B INT8 跑 Silero、FireRed × 原音、GTCRN，口音英文另测原音 Silero 800 ms 缓存。Whisper large-v3-turbo 用 faster-whisper / CTranslate2 INT8、自动语言、beam 1、温度 0、禁用内置 VAD，只跑原音 Silero，每类按编号个位 0–4 取 30 句，含噪声共 360 条。只与同子集比较。两档 Qwen 用 sherpa-onnx 贪心，Qwen 与 Whisper 均最多新增 80 token。
- 时限内未展开 1.7B 的 TEN、DF3、中文与普通英文长缓存和 Whisper 的其它组合。Whisper 默认路径在本机比实时慢。未测 GPU、热词、按语种动态路由。本文延迟和体积只适用于列出的 CPU 导出版本。

## 三档建议与接入成本

| 目标 | 组合，均用原音 | 独跑解码 P50 / P95，ms | 取舍 |
|---|---|---:|---|
| 最省 | Silero 400 ms + SenseVoice auto | 54 / 65 | 无需增量权重。含噪普通英文相比仓库配置改善约 1 个百分点，口音收益较小 |
| **均衡，优先试** | Silero 800 ms + Qwen 0.6B | 620 / 886 | 英语与口音收益明确。按实测典型收尾时间加解码中位数，约 1.48 秒。若以干净口音英文为主，可保留 400 ms |
| 准确优先 | 干净英文用 Silero 400 ms + Qwen 1.7B，能明确结束的中文用 FireRed + 1.7B | Silero 1052 / 1451<br>FireRed 1180 / 1674 | 中文低成本备选为 FireRed + Paraformer。含噪口音英文若可以接受额外等待，选 1.7B + Silero 800 ms。不要把 FireRed 的离线优势直接当成开麦优势 |

估算的等待不含模型冷启动、排队、网络和对话生成。麦克风处理在 `busy` 期间会丢弃新音频，慢 ASR 还会增加漏掉下一句的风险。原音 Silero 正常收尾中位数加上 SenseVoice auto 解码约 0.91 秒，1.7B 约 1.91 秒。相加仅供容量规划，不能当作端到端分位数。

### CPU 4 线程、单句、热模型

| 引擎 | 独跑 P50 / P95，ms | 独跑 RTF | 矩阵 P50 / P95，ms | 峰值 MiB | 权重 MiB |
|---|---:|---:|---:|---:|---:|
| SenseVoice zh | 59 / 140 | 0.014 | 66 / 96 | 454 | 228 |
| SenseVoice auto | 54 / 65 | 0.011 | 70 / 100 | 454 | 228 |
| [Paraformer 2023-09-14](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-paraformer-zh-2023-09-14.tar.bz2) | 52 / 71 | 0.011 | 73 / 108 | 428 | 232 |
| [Qwen 0.6B](https://huggingface.co/csukuangfj2/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25) | 563 / 763 | 0.118 | 778 / 1305 | 1917 | 941 |
| [Qwen 1.7B](https://huggingface.co/ilmina/qwen3-asr-1.7b-sherpa-onnx) | 1052 / 1451 | 0.219 | 2073 / 3272 | 3227 | 2293 |
| [Whisper turbo](https://huggingface.co/mobiuslabsgmbh/faster-whisper-large-v3-turbo) | 7188 / 8025 | 1.526 | 12334 / 13410 | 1938 | 1547 |

[独跑数据](isolated.csv) 取三组各 12 条、四档各 9 条，统一使用原音和默认 Silero，另对推荐切分单独计时。逐模型启动，预热两句，串行运行。带 _l2 后缀的是另外 36 条口音英文配对计时，未计入上表。矩阵列来自 [全程数据](resources.csv) 的同一前端，Whisper 实解码 359 条，其他各 714 条。峰值取两种测法中较高的进程工作集。权重按实际本地文件估计，不含运行库，压缩下载量可能略低。**全为 CPU，新增专用显存 0，GPU 未跑**。

Silero、TEN 和 FireRed 在原音上每条检测 P50 分别约 29、47、434 ms。FireRed 是逐帧 Python/ORT 实现，未评估融合或 C++ 实现。Silero 已有，FireRed 约 2.2 MiB，TEN 的 x64 DLL 约 0.49 MiB。四线程是 ASR 限额，前端单独统计。

### 最小接入范围，仅建议

1. 在 [voice.py](../../app/voice.py) 的 `transcribe` 处为麦克风注入可选 CPU 识别器，沿用现有重采样和锁。低成本试验先让麦克风用 auto。保留 [native_asr.py](../../app/native_asr.py) 的台词校验路径和默认中文设置，避免共享单例顺带改变校验。Qwen 在接收音频之前加载并预热，剥离返回的语言头。
2. 将 [audio_input.py](../../app/audio_input.py) 的 `MeetingVAD.feed` 起说前缓存上限由固定 4 块变成可配置的 4 或 8，起说 0.60、关阈值 0.35、连续 8 块才结束保持不变。保留原始音频送 ASR。先不调整浏览器的回声消除、降噪和自动增益。
3. 用同一批真实设备录音对比仓库配置、auto、0.6B 三组，优先覆盖餐厅多人说话、连续两句和播放回声。分别记首字丢失、误打断、未收尾、语音结束至文字可见的 P95。若切换效果不稳，可单独回退缓存或识别器。

这些是后续改动建议，本轮未修改上述文件。

## 语言和噪声分档

每格按 **干净 / 10 / 5 / 0 dB** 顺序，单位 %。以下均不加服务端降噪。S4、S8 分别为 Silero 含触发块共 400、800 ms 缓存，F 为 FireRed。空率按评分规整后文本为空统计，含未触发。

| ASR 与切分 | 中文 CER | 英文 WER | 口音英文 WER | 空率 |
|---|---|---|---|---:|
| 仓库 SenseVoice zh · S4 | 3.47 / 3.22 / 7.43 / 12.13 | 4.22 / 3.93 / 7.28 / 12.37 | 13.59 / 14.81 / 17.42 / 22.47 | 0.83% |
| SenseVoice auto · S4 | 3.34 / 3.09 / 7.43 / 11.88 | 3.93 / 3.78 / 5.82 / 11.06 | 12.72 / 14.63 / 16.90 / 22.65 | 0.83% |
| Paraformer · S8 | 3.84 / 2.85 / 4.83 / 10.40 | 14.26 / 16.01 / 19.51 / 27.07 | 24.74 / 25.44 / 29.27 / 37.11 | 0.83% |
| Qwen 0.6B · S4 | 3.71 / 4.08 / 6.31 / 12.25 | 2.91 / 2.77 / 3.78 / 8.15 | 9.41 / 11.32 / 13.07 / 19.16 | 0.97% |
| **Qwen 0.6B · S8** | 3.84 / 3.22 / 4.58 / 12.25 | 2.62 / 2.47 / 3.06 / 9.46 | 10.45 / 10.10 / 13.76 / 16.55 | 0.83% |
| Qwen 1.7B · S4 | 3.22 / 4.08 / 5.07 / 10.27 | 1.89 / 3.35 / 9.46 / 9.17 | 9.06 / 12.72 / 14.11 / 21.43 | 1.11% |
| Qwen 1.7B · F | 1.73 / 2.10 / 2.23 / 7.67 | 1.89 / 5.68 / 2.77 / 5.09 | 8.54 / 11.85 / 12.72 / 17.42 | 0.83% |

仅对口音英文补测的 1.7B · S8 分别为 **11.32 / 9.58 / 11.32 / 16.55**，空率 1.25%。对比 0.6B · S8，两者 0 dB 相同，主要差距在 5 dB。

分数偶有反转。例如 1.7B · S4 的英文 5 dB 比 0 dB 略差。en10_5 只返回一个标记，en22_5 把英语转成了无关中文。仅这两句就贡献了含噪英文 151 个编辑错误中的 35 个。未排除这类结果。干净和 10 dB 之间的小差异也可能受起止点变化影响。

**Whisper 配对子集**，每语种 30 句，表内为干净 / 含噪合并，不能直接和上表全量排序。

| 原音 · S4 | 中文 CER | 英文 WER | 口音英文 WER |
|---|---:|---:|---:|
| SenseVoice zh | 4.83 / 9.82 | 3.56 / 6.13 | 14.72 / 19.40 |
| Qwen 0.6B | 5.80 / 9.98 | 3.56 / 5.14 | 10.70 / 15.72 |
| Whisper turbo | 9.90 / 17.55 | 2.37 / 4.45 | 12.37 / 18.39 |

### 口音细分

按说话者第一语言分组，列为干净 / 含噪合并 WER，%。每行只有 10 个独立句子，具体到每档 SNR 的区间见 [accents.csv](accents.csv)。例如越南语母语者这一组，0.6B · S4 的含噪结果反而差于基线，不适合声称所有口音都得到同等提升。

| 母语（人数） | 仓库 S4 | 0.6B · S4 | 0.6B · S8 | 1.7B · S4 | 1.7B · S8 |
|---|---:|---:|---:|---:| ---: |
| 阿拉伯语（1） | 11.01 / 15.60 | 8.26 / 14.98 | 11.01 / 12.54 | 8.26 / 12.84 | 16.51 / 10.70 |
| 印地语（3） | 8.86 / 19.41 | 6.33 / 14.35 | 5.06 / 13.08 | 7.59 / 17.72 | 6.33 / 12.24 |
| 韩语（2） | 10.53 / 16.37 | 4.39 / 6.73 | 5.26 / 5.85 | 3.51 / 12.57 | 3.51 / 6.73 |
| 普通话（3） | 19.51 / 22.76 | 12.20 / 19.51 | 12.20 / 19.92 | 8.54 / 19.92 | 12.20 / 17.48 |
| 西班牙语（4） | 9.20 / 18.77 | 8.05 / 13.03 | 10.34 / 14.18 | 10.34 / 15.33 | 10.34 / 10.73 |
| 越南语（2） | 22.33 / 18.12 | 17.48 / 20.06 | 18.45 / 17.48 | 16.50 / 19.74 | 18.45 / 18.45 |

## 先分清两种“现状”

| 口径 | 实际传给模型的音频 | 0 dB 中文 CER / 英文 WER / 口音英文 WER |
|---|---|---|
| 仓库麦克风，svzh | [voice.py](../../app/voice.py) 的 100 ms 分块和 [MeetingVAD](../../app/audio_input.py)，[native_asr.py](../../app/native_asr.py) 写明 zh | 12.13 / 12.37 / 22.47 |
| 同样切分，svauto | 只将语言设为 auto | 11.88 / 11.06 / 22.65 |
| 整文件，svauto | 调用 InputProcessor.prepare，整条归一化，p ≥ 0.5 至少 3 帧，输入 ≥ −72 dBFS | 10.52 / 8.44 / 22.47 |

这个区别影响结论。文件入口已知整句范围，不用决定何时收尾。它在 720 条正例中全部放行，60 条纯背景放行 1 条。麦克风口径按仓库源文件回放，未核验运行中进程的版本或设置。两种 SenseVoice 都用同一份本地 INT8 权重、关闭 ITN、4 线程。

### 端点是独立的瓶颈

采用 16 kHz PCM16 上行分支，每 100 ms 先上采样到 48 kHz。每块下采样到 16 kHz 做检测，调用仓库 normalize，目标 −23 dBFS、增益上限 40 dB，低于 −72 dBFS 置零。ASR 用切出的原始 48 kHz 波形整体降到 16 kHz，不复用逐块增益。将全部 780 条原音逐条送入仓库 MeetingVAD 复核，返回状态一致，正常返回时送往 ASR 的 PCM 逐样点相同。

三个检测器共用最大帧概率、连续两块起说、连续八块低于关阈值收尾，默认缓存含触发块共四块。Silero 为 512 样本加 64 上下文。FireRedVAD 用 [sherpa 权重](https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/fire_red_vad.onnx) 和 [上游特征处理](https://github.com/k2-fsa/sherpa-onnx/blob/master/sherpa-onnx/csrc/fire-red-vad-model.cc)，当前 Python 轮子未暴露该配置，改用 ONNX Runtime 单线程、80 维 Kaldi fbank、25/10 ms、模型 CMVN 和 8 层缓存逐帧推理。[TEN-VAD](https://github.com/TEN-framework/ten-vad) 用原生 DLL，步长 256。主比较固定外层判定逻辑，未单独优化各模型的平滑和迟滞。

| 前端与 VAD | 起说阈值 | 漏检 /720 | 误触发 /60 | 文件结束仍未收尾 /720 | 起 / 止 MAE，ms | 切掉 >200 ms 句首 / 句尾 |
|---|---:|---:|---:|---:|---:|---:|
| 原音 Silero | 0.60 | 6 | 0 | 30 | 152 / 323 | 85 / 6 |
| 原音 Silero，800 ms 缓存 | 0.60 | 6 | 0 | 30 | 152 / 323 | 10 / 6 |
| 原音 FireRed | 0.50 | 6 | 18 | 101 | 242 / 538 | 38 / 0 |
| 原音 TEN | 0.50 | 0 | 25 | 300 | 281 / 1073 | 26 / 6 |
| GTCRN → Silero | 0.60 | 1 | 23 | 70 | 205 / 411 | 47 / 8 |
| DF3 → Silero | 0.60 | 0 | 11 | 43 | 114 / 316 | 60 / 11 |

漏检指第一段未与参考语音相交，包括提前误切。误触发指背景片段出现一次起说，不要求已结束。MAE 在命中样本中计算，起点取连续两块中的第一块开头，终点扣除 800 ms 静音，强制送出取文件末端。晚切、早停按实际保留片段的起止计算。缓存扩到 800 ms 只改变送往 ASR 的起点。原音 Silero 正常收尾的中位等待约 860 ms，**不会因增加前置缓存再等 400 ms**。

阈值扫描取 0.30、0.50、0.60、0.80，关阈值取 min(0.35, 0.8 × 起说阈值)。原音 Silero 对应漏检 6、6、6、9 条，误触发 2、1、0、0 条。FireRed 提至 0.80 后漏检 0、误触发 8 条，仍有 102 条无法自然收尾。TEN 提至 0.80 后误触发降至 3 条，同时漏 11 条，仍有 300 条未收尾。建议保留现有起说阈值。

**关阈值补测**。在原音 Silero 800 ms 缓存、起说 0.60 不变时，将关阈值从 0.35 提到 0.55，两套 ASR 分别复跑 265 条有切分变化的语音，其他沿用相同片段的结果。到片尾仍未收尾从 30/720 降到 11/720，但比参考尾点早截超过 200 ms 的片段从 6 条增至 18 条。0.6B 的含噪中文 CER 从 6.68% 升到 7.80%，口音英文 WER 从 13.47% 到 13.53%。若严格要求片尾前返回，口音英文 WER 则从 16.09% 降到 13.53%。这两种代价需要用真实对话的等待时限权衡，暂保留 0.35。详见 [release.csv](release.csv)。

### 降噪收益是否来自切分

固定裁音为参考起点前 200 ms 到终点后 800 ms，绕开 VAD，用 SenseVoice auto 复测。各格按中文 / 英文 / 口音英文列出百分比，越低越好。

| 前端 | clean | 10 dB | 5 dB | 0 dB |
|---|---|---|---|---|
| 原音 | 2.72 / 2.91 / 12.89 | 2.85 / 3.49 / 14.29 | 3.96 / 4.37 / 16.55 | 12.87 / 8.01 / 22.13 |
| [GTCRN](https://github.com/k2-fsa/sherpa-onnx/releases/download/speech-enhancement-models/gtcrn_simple.onnx) | 2.48 / 3.06 / 12.89 | 2.85 / 4.51 / 16.90 | 6.19 / 6.55 / 20.21 | 14.11 / 13.83 / 31.36 |
| [DeepFilterNet3](https://github.com/Rikorose/DeepFilterNet/releases/tag/v0.5.6) | 3.09 / 3.64 / 12.54 | 4.70 / 5.24 / 17.07 | 12.00 / 7.42 / 21.78 | 24.26 / 15.14 / 31.36 |

0 dB 时即使完全排除切分差异，两种增强也都使三组错误率上升。增强器可能同时改变发音线索，本实验没测听感。GTCRN 权重约 0.51 MiB，处理 P50 为 302 ms。DF3 的 Windows 程序含模型约 25.7 MiB，P50 为 389 ms。对本批语音，暂不建议在浏览器处理后强制再做一次服务端增强。

## 抽听失败案例

以下为输入原音，均可点击。按 SNR 每档 2–3 条，选取漏检、截断、近音词和跨语种错误，不用于估计发生率。[samples.csv](samples.csv) 列出各档算力方案逐字结果，包括长缓存、FireRed 以及 Whisper 子集。

| 片段 | 真值 | 仓库 zh · S4 | 0.6B · S8 | 1.7B · S4 |
|---|---|---|---|---|
| [zh00_clean](samples/zh00_clean.flac) | 一百米塞文基尼菲尔斯 | 一百米赛文 | 100米赛文。 | 一百米赛文。 |
| [l203_clean](samples/l203_clean.flac) | Philip bent lower and stared into the face of the dead man | fe pinlower and stir into the face of the dead man | Philip pin flower and stirred into the face of the dead man. | Philipinfluwer entered into the face of the dead man. |
| [l233_clean](samples/l233_clean.flac) | About him everywhere were the evidences of luxury and of age | about him everywhere were the evidence of luxury and of age | About him, everywhere were the evidences of luxury and of age. | About him, everywhere were the evidences of luxury and of age. |
| [zh41_0](samples/zh41_0.flac) | 我希望能通过这次田径世锦赛 | [VAD 未触发] | [VAD 未触发] | [VAD 未触发] |
| [zh31_0](samples/zh31_0.flac) | 今年国有土地使用权出让收入四千亿元 | 今年国有币使用年出让收入四千元 | 今年，我有能力使用年出纳收入四千元。 | 今年，国语版《地》使用及初版收入四千美元。 |
| [en33_0](samples/en33_0.flac) | AND WHAT WAS THE SUBJECT OF THE POEM SAID THE PERSON WHO MADE THE REMARK | what was the subject of lower said the person lady replied | What was the subject? "Boat," said the merchant. "Made." | What was the subject of the court? Said the person who made the inquiry. |
| [en22_5](samples/en22_5.flac) | SHE INTRODUCED ME TO ALL HER GUESTS AND GAVE ME SOME PARTICULARS RESPECTING EVERY ONE OF THEM | she introduced me to all her guests and gave me some particulars respecting every one of them | She introduced me to all her guests and gave me some particulars respecting every one of them. | 一方面，它在某些方面是不完整的。 |
| [zh59_5](samples/zh59_5.flac) | 图为时上集镇派出所 | 执证做出 | 上集镇派出所。 | 民政派出所。 |
| [en25_10](samples/en25_10.flac) | SEE THAT YOUR LIVES BE IN NOTHING WORSE THAN A BOY'S CLIMBING FOR HIS ENTANGLED KITE | see that your lies being nothing worse than a boy's climbing for his entangled kite | See that your lies be in nothing worse than a boy's climbing for his entangled kite. | See that your lives be in nothing worse than a boy's climbing for his entangled kite. |
| [zh13_10](samples/zh13_10.flac) | 一二线城市用地紧张 | 一二线城市 | 一二线城市。 | 一二线城市。 |

## 数据和复现

评测在 Windows、Ryzen 9 9950X 上做。只读仓库文件，在独立 Python 3.11 环境（sherpa-onnx 2.0.4、ONNX Runtime 1.32.0、ten-vad 1.0.6.10、faster-whisper 1.2.1、CTranslate2 4.9.3）使用 CPU，未请求、部署或重启 8870。没有实测浏览器的 AEC、NS、AGC，也没有模拟扬声器回声、双讲、网络和客户端丢包。以下结果只覆盖服务端离线回放。

| 语料 | 抽样 | 计分单位 | 说话人 |
|---|---|---:|---:|
| [AISHELL-1](https://www.openslr.org/33/) 中文，[测试集首个分片](https://huggingface.co/datasets/carlot/AIShell/tree/692ef58020d79b21f54eb25b15a4813d4f9650d7/data) | 60 句 | 808 字符 | 7 |
| [LibriSpeech](https://openslr.org/12/) 英文，[test.clean](https://huggingface.co/datasets/openslr/librispeech_asr/tree/71cacbfb7e2354c4226d01e70d77d5fca3d04ba1/all/test.clean) | 60 句 | 687 词 | 40 |
| [L2-ARCTIC](https://psi.engr.tamu.edu/l2-arctic-corpus/) 非母语英语，[带母语标签的子集](https://huggingface.co/datasets/NathanRoll/l2-arctic-dataset/tree/2f175a5ac924ae5d544da94cc0ade4a5263ae2e4) | 6 种母语各 10 句 | 574 词 | 15 |

- 用源转录作真值，保留朗读偏差。各组取原长 2–6 秒的不同句子，按说话人轮转。种子依次为 20261217、20261218、20261219。三组语料的文本难度不同，不能用组间差值直接估计口音的因果影响。每种口音只有 1–4 人。
- [manifest.csv](manifest.csv) 给出源 ID、说话人、参考文本、16 kHz 采样点位置和四份 PCM WAV 的 SHA-256。[hashes.csv](hashes.csv) 记录输入、权重与仓库基准文件指纹。先取单声道，按需用 SciPy resample_poly 转到 16 kHz，去均值。10 ms 帧 RMS 超过峰值的 3% 和第 10 百分位的 2.5 倍，取首末达标帧并向外各留 20 ms。这是能量边界代理，可能含原声噪声或吞掉弱音，**没有逐字人工对齐**。
- 语音段 RMS 设为 0.05，前置 1 秒、后置至少 2 秒，向上补足 100 ms。使用 [DEMAND](https://zenodo.org/records/1227121) 的 16 kHz ch08，覆盖洗衣机、车内、街道交通、车站、餐厅、公园，每组每场景 10 句。噪声去直流后贯穿整条，按语音区间 RMS 比例混入，同一原句共用同一段噪声，峰值超过 0.94 时等比缩小。保存 16 位 PCM 后反算 SNR，最大偏差 <0.003 dB。clean 表示无额外混音。
- 每个场景前 270 秒按 9 秒划窗给语音，末 30 秒切成十段不重叠的 3 秒负例，RMS 同样调到 0.05 并限峰。共 720 条正例、60 条背景负例。公共场所有旁人声音，误触发衡量无目标讲话时的启动风险。每类场景只有一条环境录音，不能外推到所有设备和场景。
- 场景与原文固定配对。相同 ASR、前端、录音、切分起止的结果只推理一次并复用。识别耗时不含模型加载、文件读取和网络。矩阵阶段不同 ASR 在不同逻辑核组并行，各自限 4 线程，存在内存带宽竞争。模型进程峰值工作集包含运行库。GTCRN 用单线程 sherpa，DeepFilterNet3 用 Windows CLI 每句独立启动，含读写和启动成本、开启延迟补偿，末端补零至等长。独立 VAD 计时含块归一化、推理和概率聚合，不含模拟客户端上采样。
- 中文做 NFKC、繁转简、cn2an 数字规整并保留字母数字，按字符计。英文用 whisper-normalizer 统一拼写、缩写、数字和标点，按空格分词。去模型控制标记，Qwen 若返回语言头则取 `<asr_text>` 后正文。以总编辑距离除以总参考长度，空结果计整句删除。95% 区间用 2,000 次原句 bootstrap，种子 20261217。跨 SNR 配对时把同一句三个版本放在一起重抽。区间未按说话人聚类，也未校正多重比较，小差距按探索结果阅读。
- 负例仅统计 VAD，不算入 CER/WER。每条正例只取首次交给 ASR 的片段，保留提前误切。若片尾仍在录音，离线强制送出并单列比例。另算截至文件结束仍未送出就记空的敏感性结果，实际麦克风可能更晚才返回。

### 复跑入口

仓库外的 `C:\H3lab_asr` 保留下载分片、六路噪声、模型、依赖锁定清单、脚本和逐句 JSONL。原始混音在 `raw`，处理后在 `gt`、`df`，逐句结果在 `details.csv`。下列命令在该目录 PowerShell 执行。若只复核报告，运行 tables.py、compare.py 和 extra.py 即可。推理脚本按键续跑，重测应复制到独立目录并从空结果文件开始，避免沿用缓存。

```powershell
$env:PATH = "$PWD\.venv\Scripts;" + $env:PATH
$env:CUDA_VISIBLE_DEVICES = '-1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '4'
$env:PYTHONUTF8 = '1'
python make.py zh en l2
python manifest.py
python hashes.py
foreach ($d in 'gt','df') { python denoise.py $d zh en neg l2 }
foreach ($d in 'raw','gt','df') { python vad.py $d sil,fire,ten zh en neg l2 }
python long.py
python validate.py
foreach ($m in 'svzh','svauto','para','q06') {
  python asr.py $m zh,en,l2 raw,gt,df sil,fire,ten
  python asr.py $m zh,en,l2 raw sil8
}
python asr.py q17 zh,en,l2 raw,gt sil,fire
python asr.py q17 l2 raw sil8
python asr.py turbo zh,en,l2 raw sil
python release.py
python fixed.py svauto
python filecheck.py
foreach ($m in 'svzh','svauto','para','q06','q17','turbo') { python calibrate.py $m }
foreach ($m in 'svauto','para','q06') { python calvariant.py $m sil8 }
python calvariant.py q17 fire
python call2.py q06 sil8
python call2.py q17 sil8
python tables.py
python compare.py
python scenes.py
python extra.py
python examples.py
python assemble.py
python audit.py
```

### 结果索引和授权

总计 32,280 条主矩阵结果（包括没有触发的正例），对应 544 行分档指标。另有文件入口、固定裁音、关阈值、独立计时等补测。表中 `raw / gt / df` 为原音、GTCRN、DeepFilterNet3，`sil / sil8 / fire / ten` 为默认 Silero、长缓存 Silero、FireRed、TEN。引擎 `svzh / svauto / para / q06 / q17 / turbo` 对应两种 SenseVoice 设置、Paraformer、两种 Qwen、Whisper。语料 `zh / en / l2` 依次为中文、英文和口音英文。

- [metrics.csv](metrics.csv) 按 ASR、前端、VAD、语种、SNR 列出主结果、95% 区间、空率、漏检、强制送出率和资源指标。`error_pct` 包含离线强制送出，`by_eof_error_pct` 按时未送出记空。`p50_ms/p95_ms` 仅统计实际解码，RTF 为解码总秒数除以送入 ASR 的音频总秒数。`additive_*` 是逐句相加的串行计算时间，不含等待。在线前端可边录边算。
- [accents.csv](accents.csv) 给出六种母语分档。[paired.csv](paired.csv) 的基准列 svzh、svauto 使用原音和默认 Silero，q06_sil8 表示原音和 800 ms 缓存，差值为候选减基准，负值代表改善。noise 等权合并 0/5/10 dB 的同批句子。Whisper 的基准也只取配对子集。
- [vad.csv](vad.csv) 列全阈值及边界误差。每一行的背景误触发分母都来自同一组 60 条负例，请勿累加。[fixed.csv](fixed.csv) 是固定切分实验，[filecheck.csv](filecheck.csv) 是文件入口。[resources.csv](resources.csv) 汇总资源，ASR 选原音与默认 Silero，峰值取该引擎矩阵进程最大值。
- 原始素材归属见数据集链接。中文语料由北京希尔贝壳提供，Apache 2.0。LibriSpeech 由 V. Panayotov 等整理，[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。L2-ARCTIC 来自 G. Zhao 等的非母语英语语料，[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/)，仅随附未叠加噪声的研究抽听片段。DEMAND 作者为 J. Thiemann、N. Ito、E. Vincent，按作者说明，包含其噪声的混音片段以 [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/) 提供。抽听音频经过裁剪、响度调整和 FLAC 封装。
