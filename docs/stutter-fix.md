# 连续对话播放修复

## 8870 已上线 20261215-flow9

2026-12-15 03:20 上海时间完成重启。原版本为 idle2。已核实唯一旧占用是已退出的 direct8 自动测试持有的空会话，只有 session 事件，无推理任务。正常挂断该空会话，复核 0 会话、引擎休眠和端口归属后重启。没有向当前镜头发测试对白，也没有清理历史 runtime。原始 [发布补丁](../patches/stutter-flow9.patch) · [12 个文件的哈希](stutter-flow/flow9-files.json) · [8870 请求与自检](stutter-buffer/live9-http.json)。

**[六轮前后对比视频](stutter-flow/text-comparison.mp4)** · [语音修正对比](stutter-flow/voice-comparison.mp4) · [上线后快速复测](stutter-buffer/live9.mp4) · [逐轮时序](stutter-buffer/live9-turns.csv) · [待机逐片](stutter-buffer/live9-idle.csv) · [媒体核验](stutter-buffer/live9-quality.csv) · [浏览器与请求原始记录](stutter-buffer/live9-trace.json)

选择 flow9 的原因是它在有限带宽下保留连续生成的原生帧，不需要重播。文字和语音输入时保留当前待机及同镜头的有效子片，导演与待机并行。只等确有需要的在途片段收尾，富余预取提前让出 GPU。对白发布即生成后继，首段待机使用 90 → 68 帧，后续使用 107 → 85 帧，均扣除 22 帧前缀，不抽掉有效新帧。节奏相对旧版 79 帧会略慢。维持 320×512，待机 16 fps、对白 24 fps，7 位 latent 前缀，原采样步数、模型、量化、编码和精度。预取仍默认开启，待机 seed 随机。保留 300 秒超时、挂断和显存释放。

### 上线后快速验证

8870 首页、app.js 和 player.js 均返回 200，逐字节匹配发布目录，回滚补丁已通过反向校验。为保护线上状态，8870 只负责真实引擎的启动与挂断。将已发布文件复制到独立 18873，按清单核验，Chrome 156 使用 100 ms 延迟、4 Mbps 下行，真实 DeepSeek 与 RTX 4090。首帧取画布首次绘制本轮对白，首声取 Web Audio 超过 RMS 阈值的时间，均从回车计时。界面反馈是导演确认类别后显示的状态。

| 指令 | 界面反馈 | 导演 | 对白渲染 | 首帧 | 首声 | 首待机渲染 | 对白后空档 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 晚上好，你今天过得怎么样？ | 1.602 s | 1.477 s | 3.592 s | 5.695 s | 5.695 s | 3.101 s | 13.1 ms |
| 向我挥一下手，跟我打个招呼。 | 0.433 s | 0.411 s | 4.758 s | 5.629 s | 6.079 s | 3.082 s | 17.4 ms |

[31.55 秒实测](stutter-buffer/live9-summary.json)没有 ≥250 ms 的媒体停滞、尾帧占位、待机重播、解码丢帧或 12 秒提示。两次 204 未打断播放，记录到[一次后台让出](stutter-buffer/live9-waits.csv)，另一次在结束录屏时，响应没有具体原因。首段待机分别提前 1.037、1.936 秒就绪。核对实际播放的 8 个媒体文件，6 个待机 seed 均不同。冷启动 14.984 秒单列，挂断后 2.07 秒引擎释放，03:21:32 会话数 0。state/current.json 和 runtime/engine.json 的 SHA-256 与部署前一致。

### 选型依据

[旧版六轮](stutter-flow/before/turns.csv)和 [flow8 六轮](stutter-flow/round8/turns.csv)采用相同指令、Chrome、4090 和 100 ms / 4 Mbps 限速。flow9 只在 flow8 上放行经过筛选的指令类别事件，并更新缓存版本。实测分开列出。

| 指标 | idle2 | flow8 |
|---|---:|---:|
| 连续停播区间合计 | 39.982 s | 0 s |
| 最大交接 | 9099.3 ms | 30.8 ms |
| 提交到首帧中位 | 6.183 s | 5.391 s |
| 提交到首声中位 | 6.483 s | 5.457 s |
| 导演解析中位 | 1.077 s | 0.456 s |

停播按连续异常样本的首尾差统计，单个采样点不会增加合计。分阶段效果、各轮渲染与等待原因见[限速实测](stutter-flow/README.md)。首帧、首声收益包含外部导演的波动。未覆盖真实手机扬声器、移动网络抖动和大规模并发。12 秒后仍允许继续输入，成功后清理过期提示，遇到超长的服务延迟仍可能触发。冷启动仍需要装载模型。

### 线上回滚至 idle2

在仓库根目录执行。首行仅验文件，第二行检查无人使用和进程归属，第三行恢复代码并重启。线上文件若已有新变更应先复核。后文的其他候选在隔离目录测试，不能叠加，也不用于回滚本次发布。

```powershell
.\scripts\deploy_flow1892.ps1 -Rollback -VerifyFiles
.\scripts\deploy_flow1892.ps1 -Rollback -CheckOnly
.\scripts\deploy_flow1892.ps1 -Rollback
```

## 原窗口的独立定位实验

[原窗口并排视频](stutter-buffer/comparison.mp4) · [旧版录屏](stutter-buffer/base6.mp4) · [原窗口改后](stutter-buffer/new6.mp4) · [方法与逐段数据说明](stutter-buffer/README.md)

## 主要发现

在同一台 RTX 4090 和真实 Chrome 上，旧版的 6 次输入全部令媒体时钟停住。81.96 秒内有 37.80 秒停在尾帧或局部形变，最长约 7.8 秒，浏览器报告丢帧为 0。此前仅连续测试待机，没有触发这个问题。

原因在输入处理。每次键入及麦克风电平回调都会暂停当前待机、清空准备好的片段并抢占 GPU。原先只看 waiting 或 fallback_seconds 会漏报。第三轮对白结束时还出现另一类空档，GPU 利用率采样 18% 触发退避，首片渲染在对白发布后 473 ms 才开始，晚于对白结束 226 ms 备好，交接空档 243 ms。

### 18873 隔离实验，保留 107 → 79 的待机窗口

| 同口径测量 | [原版](stutter-buffer/base6-turns.csv) | [等导演后抢占](stutter-buffer/trial-turns.csv) | [提前抢占 motion2](stutter-buffer/new6-turns.csv) |
|---|---:|---:|---:|
| 对话数 | 6 | 6 | 6 |
| 录制长度 | 81.96 s | 88.82 s | 86.11 s |
| 尾帧占位 | 37.80 s | 0 s | 0 s |
| 媒体时钟停滞 ≥250 ms | 6 | 0 | 0 |
| 录屏低变化 ≥250 ms，MAE 阈值 0.002 | 28 | 0 | 0 |
| 无声片重复使用 | 0 s | 2.63 s | 5.73 s |
| 对白发布到首待机开工中位 | 104 ms | 47 ms | 37 ms |
| 对白结束到第一段待机的最大空档 | 242.5 ms | 19.2 ms | 17.4 ms |
| 提交到首帧中位 | 5.40 s | 6.18 s | 4.88 s |
| 提交到首声中位 | 5.57 s | 6.53 s | 4.95 s |
| 提交到首帧平均 / 最慢 | 5.48 / 7.02 s | 6.63 / 9.15 s | 6.18 / 9.32 s |
| 12 秒释放次数 | 0 | 0 | 0 |

[旧版统计](stutter-buffer/base6-summary.json) · [逐片和 seed](stutter-buffer/base6-idle.csv) · [让出原因](stutter-buffer/base6-waits.csv) · [解码核验](stutter-buffer/base6-quality.csv) · [原始时序](stutter-buffer/base6-trace.json)。较严格的 MAE 阈值 0.0004 下两组均无超过 250 ms 的静止区间，轻微形变足以越过阈值，因此优先看独立的媒体时钟和占位计时。

[motion2 统计](stutter-buffer/new6-summary.json) · [逐片和 seed](stutter-buffer/new6-idle.csv) · [让出原因](stutter-buffer/new6-waits.csv) · [解码核验](stutter-buffer/new6-quality.csv) · [原始时序](stutter-buffer/new6-trace.json) · [实验代码](../patches/playback-motion2.patch)。视频从动态待机开始，两边均按原速播放，保留共同的 81.93 秒，第一音轨为右侧。完整录屏含末尾观察期。左侧是同样六句脚本跑出的基线，手机 MOV 单独分析。

保留正在播和已准备好的静音片后，六轮输入均未暂停媒体。原窗口的缓冲仍可能耗尽，motion2 在第 1、4 轮各重新播放了 1.83、3.89 秒本镜头静音画面，视频用“待机复用”标明。动作可能重复。首轮版本等导演返回后再抢占，原生 HTTP 相对引擎自报最多多 1.00 秒，提前抢占并预热后最多多 94 ms。对白渲染中位由原版 4.06 s 到 4.06 s。第二、四轮导演分别耗时 3.57、3.80 秒，拖慢平均值和最慢一轮。逐句扣掉导演解析后首帧中位从 4.33 s 到 4.34 s，不能把首帧中位缩短 0.52 s 全算作本地加速。12 秒超时只在受控慢响应中触发过。

### 原窗口实验的质量与回滚

静音 107 → 79 帧、16 fps，短对白 124 → 100 帧、长对白 141 → 119 帧，24 fps。分辨率 320×512。7 是 latent 续接的前缀位置数，部署原值的短对白采样 3 步，长对白和静音待机 4 步。模型、量化、采样器、发布参数均保持。代码针对 releases/latent-20261214-live，仓库根部旧播放器不在部署路径。

下列回滚只适用于 [motion3 候选补丁](../patches/playback-buffer.patch)，各方案不能叠加。[脚本](../scripts/deploy_playback_buffer.ps1)会核对 9 个文件的 [SHA-256](stutter-buffer/files.json)、会话数、引擎和 Web 进程归属。不删除历史 runtime，不恢复或改写当前镜头。

```powershell
.\scripts\deploy_playback_buffer.ps1 -Rollback -CheckOnly
.\scripts\deploy_playback_buffer.ps1 -Rollback
```

## 18885 独立交叉验证和导演延迟

[连续镜头对比录屏](continuity-4090/compare.mp4) · [逐句、逐片、限速与语音记录](continuity-4090/README.md)。独立测试使用相同的 8766 和独立 selftest 状态，未覆盖当前镜头。原版六轮的输入等待期视频空档合计 33.575 秒，无回放的 continuous6 为 0.089 秒，最大交接 16.8 毫秒，首帧中位 5.697 → 5.463 秒，首声 5.972 → 5.913 秒，导演分类反馈 0.479 秒。[六轮网络事件](continuity-4090/pooled-network.jsonl)共一次 TLS 握手。continuous5 限速连续摆动、挥手和停止四轮最大交接 49.4 毫秒。以上是隔离构建。

独立 HTTP 跟踪发现导演读取到 SSE 的 [DONE] 就跳出时，连接被提前关闭。连续三次均需重新握手。完整读取 HTTP 结束块后，随后三次均复用连接。[连接复用改动](../patches/continuity-reuse-tls.patch)仅涉及 app/conversation.py，限定 DeepSeek 且收尾最多 80 毫秒。[四项回归测试](../scripts/test_continuity_stream.py)覆盖正常复用、收尾超时、断开和其他提供商。与播放器改动独立，部署状态见上文。

## 18892 限速实测与麦克风复测

[隔离实测说明与完整逐轮数据](stutter-flow/README.md) · [旧版录屏](stutter-flow/before/playback.mp4) · [第四轮录屏](stutter-flow/round4/playback.mp4) · [语音问题](stutter-flow/voice3/playback.mp4) · [语音修复](stutter-flow/voice6/playback.mp4)

使用 100 ms、下行 4 Mbps 的 Chrome 和同一张 4090。六次文字输入的停播从 39.982 秒降到没有连续停播样本，最大交接 26.4 ms。首帧中位从 6.183 降到 5.482 秒，首声从 6.483 降到 5.607 秒。三次麦克风输入在 flow3 仍停 12.1 秒。修复语音确认时丢队列后，flow6 最长交接 20.5 ms，首声中位 5.652 秒。以上为独立构建，全部播放新生成片段，未复用旧片。flow8 合入连接复用和分类反馈。各候选补丁有重叠，不能叠加部署。
