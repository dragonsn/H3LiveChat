# 8870 长对白第二段卡停排查

## 2026-12-15 手机录屏复盘，录制时为 net2

**11:46:47 已将 8870 更新到 `20261215-net3`。** 见下方[修复与实测](#net3-修复与证据)、[切换记录](stutter-second-segment/net3-deploy.txt)、[服务校验](stutter-second-segment/net3-served.json)及[回滚脚本](../scripts/deploy_net3.ps1)。录制设备尚未在新版本上回测。本文分隔线之后保留前次 net1 → net2 的历史结果和旧版回滚说明。

**录屏 17.91–53.22 秒是跨两轮的安静期。** 其中约 25.72 秒在新提问之前，提交后等首声约 9.59 秒。录屏中上一轮是相对论，已说完第 9/9 段。随后屏幕显示“对方正在听”，键盘打开，用户修改问题并发送。下一次出声是量子力学回答第 1/9 段。真正的第二段卡停发生在录屏开始前，同次通话已有一次自动回退，详见下文。

复盘对象为 `doc_c7207d838d78_373895745.mov` 与 `releases/latent-20261214-live/runtime/408c6339a1bf/events.jsonl`、同一 runtime 下的 `pipeline_timeline.jsonl`。手机走公网，两个问题均为一次规划九段。以下将现场证据、原因推断和隔离复测分开。

[脱敏实测 JSON](stutter-second-segment/phone-gap.json) · [对齐脚本](../scripts/analyze_net2_phone.py)。MOV 为 83.900 秒、540×1168、30 fps。用 FFmpeg 解码 16 kHz 单声道，每 10 ms 计算一次 RMS。以 0.008 为阈值，连续低音量 35.31 秒。阈值换为 0.001 时为 35.27 秒，并非逐样本数字零。每段取起声后 150 ms 处起的两秒音频做互相关，在同会话 18 个片段中，只有序号 7–14 整段匹配，相关系数 0.936–0.993。原录屏、用户原片和对白没有拷进交付目录。

| 录屏时间 | 证据 | 含义 |
|---|---|---|
| 13.76–17.91 s | 序号 9，相关系数 0.992，原片末声在 4.450 s，final_segment 为真 | 上一轮末声，仍有约半秒片尾 |
| 18.8–43.6 s | 画面进入听取状态，24.5 s 已见键盘，30.8–43.3 s 文本在变化。手机第 77042 ms 播完第 9 段，随后连续多段 idle | 这部分包括片尾、待机和输入，期间没有待播的下一句 |
| 43.633 / 43.800 s | 零基第 1309 帧新问题进入对话区，第 1314 帧输入框清空。前端 showTurn 紧接发送之前执行，表单在 submit 返回后清空 | 用画面变化估算提交点，精度受 30 fps、界面绘制及触控时差限制 |
| 53.22–57.59 s | 序号 10，相关系数 0.936，原音轨首声 220 ms | 第二轮首句，距界面提交约 9.59 秒 |
| 59.50 s | 序号 11，相关系数 0.985，原片起声 140 ms | 第二轮第二段，前一处低音量间隔约 1.91 秒 |

### 提交后的时间花在哪

服务器为上海时间，手机为页面 performance.now 毫秒。以同一个 revision 和 sequence 对齐，未直接相减两台设备的绝对时间。18 个 segment 的手机接收时刻与服务端发布时间之差中位约 2.85 秒，含钟差和下行延迟，不能当作 RTT。browser 事件在服务器按批保存，取 items 内的客户端时刻。

| 环节 | 日志区间 | 耗时 |
|---|---|---:|
| 服务端收到第 2 轮到第 10 段发布 | 11:04:54.916–11:05:00.868 | 5.952 s |
| 其中导演 unified_model，仅一次决定 9 段 | 11:04:54.916–11:04:56.101 | 1.185 s |
| 其中 tela_http_total，内含任务执行约 4.485 s | 11:04:56.131–11:05:00.711 | 4.580 s |
| 其中 publish_transcode 和音频检查 | 11:05:00.712–00.847、00.847–00.857 | 0.135 + 0.010 s |
| 手机收到 settings 到 preparing 10 | 102364–108322 ms | 5.958 s，与服务端大部分重合 |
| 收完首片 325648 字节 | 108322–110606 ms | 约 2.28 s。speech_download.body_ms 为 2282，约 1.14 Mbps 有效吞吐 |
| 收完到 playing，再到首帧 | 110606–111039–111066 ms | 433 + 27 ms |
| 第 11 段提前收完、前段结束、再开播 | 115310–116584–117547 ms | 早到 1.274 s，仍用 963 ms 切换 |

首片请求在 generating 时已发，headers_ms 的 4760 ms 包含等出片，不能与生成耗时重复累加。没有实测逐包 RTT。iPhone 直出声路径未装 Web Audio 探针，playing 不能视作首声。

进一步对齐用每段原生播放中 0.3–4.4 秒的 timeupdate，取客户端事件时刻减媒体时间的中位数，推算该段媒体零点。再减去互相关得到的录屏内零点。8 段给出的页面时钟相对录屏偏移为 58605.8–58612.8 ms，极差 7 ms。用中位数约 58608 ms 把第 1309 帧映射至手机时钟 102241 ms。偏移的一致性不等于触控定位精度。

**从提交画面到首声的手机端分解**约为 123 ms 至 settings、5958 ms 至 preparing、2284 ms 至整片接收完成、433 ms 至 playing、571 ms 至推算的媒体零点、220 ms 原片静音头，共 9589 ms。与直接测得的 9587 ms 差 2 ms。第一项含交互和往返开销。中间的 5958 ms 对应服务器生成发布链，不能再叠加 5952 ms。

**真正第 10 → 11 段的空档**约 1914 ms，分为原片尾 378 ms、两个媒体时钟间隙 1396 ms、下段静音头 140 ms。整轮 8 次衔接的文件均已提前 1274–9531 ms 收完，但媒体时钟间仍有 673–1396 ms。后四次在录屏结束之后，根据手机遥测和原片推算。详见 JSON 的 mobile_clock、estimated_submit_split_ms 和 native_handoffs_ms。

### net2 在同次会话的表现

页面 app_build 为 20261215-net2。第一轮第 2 段 11:03:41.419 已发布。浏览器第 30574 ms 切入，30889 ms 触发 waiting，31937 ms 全部追加，33453 ms 明确上报 stream_fallback，原因 playback stalled after append。保护在追加完成后 **1516 ms** 触发。ManagedMediaSource 时钟停在 5.208333 s，缓冲区为 [0, 5.208333]、[5.958333, 9.916667]，中间有 750 ms 空洞。未跳过这段原始视频。原生 MP4 在 37984 ms 从段内 0.250 s 恢复，距回退触发又过了 4.531 秒。首次等待到恢复共 7.095 秒。录屏中的新提问已经在同一页的回退模式，net2 不再对该轮使用流式时钟保护，且手机首片也必须等整份 Blob。

这里的 7.095 秒仅到 playing。第 38011 ms 首帧仍为段内 250 ms，第 40238 ms 才观测到 385 ms，之后时间稳定前进。根据原片第 410 ms 起声和媒体零点 39853 ms，推算第 40263 ms 左右才会出声，距 waiting 约 9.37 秒。此段不在录屏内，实际扬声器输出无法回听确认。

另有一处独立缺陷。第 3、4 段已分别于 33684、37970 ms 入队，第 41789 ms 却在第 2 段只播到 1.935 s 时发出 speech_end，紧接着视频暂停，未见正常 ended。随后直接从第 5 段继续。同轮无取消、无换轮，录屏顶部出现“会话已恢复”。net2 断线会停止当前播放器、清空队列，同时 SSE 游标已越过 3、4。重连不会补发这两段。旧遥测没有具体掉线通道，无法区分 HTTP、事件流或系统离线信号，也无法单靠历史日志断定底层 WebKit 为何丢弃部分缓冲。

## net3 修复与证据

**先尽量维持同一个播放器，失败时从断点继续。** [六个文件的补丁](../patches/stutter-net3.patch)和[前后哈希](stutter-second-segment/net3-files.json)基于 8870 的 net2。这轮保留一次导演规划整轮的做法，未改生成参数、分辨率、帧率、码率或编码器。

1. 手机 ManagedMediaSource 请求分片时用 `keyframes=1`。旧第 2 段第一块到 0.25 s，随后三块从非关键帧开始，下个关键帧在 1.00 s。手机缺口恰好从 0.25 到 1.00 s。新封装只在关键帧切分，常规 MediaSource 仍可使用原接口。[包级检查](stutter-second-segment/packet-check.json)覆盖 18 段、2108 视频帧、4872 个 H.264/AAC 包。总分片 354 → 90，非关键帧开头 264 → 0，包内容 SHA-256 和 PTS/DTS 逐一相等。这里只能证明消除了这种切分条件，无法反推 WebKit 内部的唯一触发原因。
2. 每条流保留当前和邻近片段的完整字节，最多 4 个，每个至多 1 MiB。前台、无跳转、片段已追加完成、有明确的内部缺口且时钟停滞约 150 ms 时，若缺口在最后追加的一段，允许一次用原字节补片，最多再等 350 ms。后片若已进入追加队列，直接走缓存续播，避免覆盖后片。Blob 无法解码时仍能走原生 MP4。无明确缺口沿用 net2 的 1.5 秒保护，正常的片尾等待不抢跑。包括在前段最后 100 ms 停住、后段已收全又有缺口的情况。
3. 事件连接断开时暂停并保存段内位置和未播放队列。重连先核对服务端会话和轮次，再续播。显式停止、挂断、新输入、换角色、换轮和会话替换均废弃相应旧快照。停止即时在本地生效。首次 ManagedMediaSource 缺口回退后，允许下一轮再试一次流式播放，再次失败保守回到原生模式。新遥测包含提交时刻、路由、缺口和补片、断线通道、恢复点和队列长度，不增加对白内容。
4. 持续低速时先为临近片段保留带宽，额外预留上限由 12 s 调到 20 s，长等待显示弱网提示。首片收完再次估速，纠正最初 12% 数据恰遇抖动造成的误判。只要最后一段已全部就绪即可提前放行。完整预取后再切原生播放器的兼容路径保留。曾试过在原生路径提前用 Range 启首片，首声约 6.6 s，但下一段多等 1.56–1.91 s，未采用。见[原生基线](stutter-second-segment/gap-net2.json)和[弃用实验](stutter-second-segment/gap-net3.json)。

### 复现第二段卡停和跳段

[完整页面测试](../scripts/test_phone_gap.py)在隔离端口运行真实 Chrome 156、真实 EventSource 和 video。用已关闭的同一通话前 4 或 5 段原片加速发布，故障测试与下面的原时间线测试分开。用 Chrome MediaSource 走 ManagedMediaSource 的代码路径，不能等同 iPhone WebKit。真实调用 SourceBuffer.remove 移除第 2 段约 0.25–1 s，Chrome 的音视频边界落在 5.208332–5.982333 s，**实测缺口 774 ms**，手机为 750 ms。删除仅在测试页的播放缓冲中进行。首批片段追加后才配置 180 ms、1.2 Mbps，单独比较恢复开销。下表毫秒数以 waiting 为起点，至原时钟再次前进或备用播放器开播。注入测试不含现场先等 1048 ms 才完成追加的阶段。

| 实验 | net2 | net3 |
|---|---|---|
| 只有前两段已追加，第三段还未到 | [2182 ms](stutter-second-segment/refill-net2.json)，重新请求 MP4 | [169 ms](stutter-second-segment/edge-net3.json)，原时钟恢复，不重下。强制补片失败也在 220 ms 转缓存 |
| 缺口位于交界前，直接音频时钟停在第 1 段 4.91 s 左右 | [观察 2.5 秒仍卡住](stutter-second-segment/edge-net2.json)，后 3 段都在队列 | [181 ms](stutter-second-segment/edge-net3.json)，播完 4 段 |
| 前四段已追加，第 2 段有缺口，恢复后段内 1.93 s 切断 SSE，重连送第 5 段 | [2189 ms](stutter-second-segment/series-net2.json)，第 2 段 1.927 s 提前结束，接第 5 段 | [192 ms](stutter-second-segment/series-net3.json)，再断线后 723 ms 从 1.925 s 续播。1–5 顺序结束，2–4 未重下 |
| 同一页连续三轮，流式时才注入缺口 | [第 2、3 轮均走原生](stutter-second-segment/turns-net2.json) | [第 2 轮再试流式，第 3 轮走原生](stutter-second-segment/turns-net3.json)，6 段都结束 |

**补测真实解码音频。** 为直出声的 video 加 Web Audio 旁路，仅在内存中取单声道 16 kHz PCM。每段取原片 0.55 和 2.55 s 起的 850 ms 两个片段互相关。五段组合故障的 [net2 输出](stutter-second-segment/pcm-net2.json)缺第 2 段后半句和第 3、4 段，五个缺失点的得分 0.128–0.185。[net3 输出](stutter-second-segment/pcm-net3.json)十处顺序都正确，最低 0.9996。该次缺口恢复 2186 → 190 ms，随后重连到续播 709 ms。两边的 SSE 游标都是 0 → 8，未重发已领取的片段。多次 clip_start 是同一段按进度续播。旁路会改变音频时钟，直出声的结果单列在上表。另测[原地补片和失败回退](stutter-second-segment/pcm-repair.json)，并发测试有一处交界抽样仅 0.662，[单独复测](stutter-second-segment/pcm-edge-single.json)最低 0.9996。以上是抽样，不能证明每一个样本或真机扬声器的表现。

### 网络对首声和九段连续性的影响

**分开测延迟和带宽。** 上线后再读取正式代码，在独立端口做[八组对照](stutter-second-segment/net3-matrix.json)。同一批九段、同一发布时间，只有 CDP 网络设置和播放路径不同。表内为提交到首声的秒数。

| 路径 | 不加限制 | 只加 180 ms 延迟 | 只限 1.2 Mbps | 两种同时加 |
|---|---:|---:|---:|---:|
| 保持同一时钟的流式播放 | 7.348 | 7.265 | 7.301 | 7.269 |
| 手机回退后的整片预取 | 6.135 | 6.144 | 8.350 | 8.320 |

只加延迟时，两条路径都未出现可分辨的秒级额外等待。只限带宽使整片预取多等 2.215 s，和手机实际接收 2.282 s 接近。两项同时加时，流式在 7.044 s 开播，8.108 s 才收完整片。八组均无播放中 waiting、掉帧或回退。流式会先预留约 1.1 s，因此在本机不限速时反而较慢。回放时事件连接已建立，媒体请求在生成阶段提前开始。CDP 延迟设置不能模拟隧道每一跳的时延、重传或断线，也不能由这张表推断真实 RTT 为零。

[回放程序](../scripts/replay_stutter_network.py)按第二轮真实生成和发布时间在本机隔离重放 10–18，CDP 模拟指定延迟和吞吐，首声用 Web Audio 检测。延迟是测试配置，不是这台手机的实测 RTT。下列均为单轮观测。见 [net2](stutter-second-segment/nine-weak-baseline.json)、[net3](stutter-second-segment/nine-weak.json)、[net2 抖动](stutter-second-segment/burst-net2-initial.json)、[调整估速前的实验](stutter-second-segment/burst-net3-initial.json)。

| 链路与条件 | net2 首声 | net3 首声 | 观测 |
|---|---:|---:|---|
| 180 ms / 1.2 Mbps，流式 | 7.361 s | 7.354 s | 两版播放中 waiting 均为 0。net3 八次切段额外耗时均 0 ms，声音间隔 16–716 ms |
| 300 ms / 1 Mbps，流式 | 7.293 s | 7.289 s | 两版播放中 waiting 均为 0。两组正常链路数毫秒之差没有显著意义 |
| 180 ms / 1.2 Mbps，首片 8 KiB 后人为停 1.25 s | 19.729 s | 9.604 s | 只放宽上限时曾达 27.764 s。复核全片速率后取消多余储备，未出现播放中等待 |
| 180 ms / 400 kbps，持续低于片源码率 | 19.020 s | 25.400 s | 以首声多等 6.38 s 换取播放中 waiting 4 → 0，最大低音量间隔 4.133 → 0.716 s，整轮结束 69.536 → 69.116 s |

手机本次使用整片预取。相同 180 ms / 1.2 Mbps 条件下，[net2 整片预取](stutter-second-segment/nine-net2.json)首声 8.343 s，[net3 整片预取](stutter-second-segment/nine-net3.json)8.334 s，同版走流式约 7.35 s。维持流式可省约 1 秒。Chrome 没有自然重现手机的时钟缺口，不能把这 1 秒或故障注入的改善直接套到真机。原片自身有句间呼吸停顿，切段开销 0 ms 不代表波形没有间隙。

### 回归、部署与回滚

上海时间 11:46:32 和 11:46:38 两次核验活动会话 0、Tela 休眠、端口归属正确，只重启 Web。11:46:47 通过启动检查，11:47:13 再核对六个磁盘文件及 HTTP 返回的首页、三个 JS，全部匹配。状态文件 SHA-256 与任务开始时相同，未清理历史 runtime。未强制刷新旧页面，下一次加载页面使用 net3。随后直接读取正式目录代码，在隔离端口[复测五段组合故障](stutter-second-segment/served-series.json)，缺口恢复 164 ms，重连到续播 717 ms，十个音频点按序匹配，最低 0.975。

[停止、挂断、换轮和加载期断线](stutter-second-segment/controls-net3.json) · [无缺口保护](stutter-second-segment/net3-guard.txt) · [十项播放控制](stutter-second-segment/net3-controls.txt) · [规划和发布](stutter-second-segment/net3-api.txt) · [生命周期和待机](stutter-second-segment/net3-flow.txt) · [HTTP 415、Blob 损坏及 Web Audio](stutter-second-segment/net3-error.json)。拒绝分片时能走原生播完，但可能产生 1.68–1.81 s 切换成本。

最终版[整页控制复测](stutter-second-segment/net3-final-controls.json)覆盖已经回到原生模式的手机分支和桌面 Web Audio。断线到恢复分别为 516 ms、521 ms，换轮没有继续旧内容。正常播放四段都只启动了一次。后端早期媒体测试 1 项、规划与封装 13 项、生命周期等 29 项均通过。早期试验的 JSON 保留在同目录，以上表格按所链接的具体文件区分测试版本。

部署使用[带空闲检查的脚本](../scripts/deploy_net3.ps1)。[独立目录实际往返](stutter-second-segment/net3-roundtrip.json)正向、反向六个 SHA-256 全部通过。正式目录在 Git 忽略范围内，分发时应保留补丁原始换行。以下在仓库根目录 PowerShell 执行。回退目标为 net2，仅处理该清单内的 app 和 static。前两条只检查，第三条才执行回滚。重新部署去掉 `-Rollback`。检测到会话、模型未休眠、端口归属不符或文件漂移时停止。

```powershell
./scripts/deploy_net3.ps1 -Rollback -VerifyFiles
./scripts/deploy_net3.ps1 -Rollback -CheckOnly
./scripts/deploy_net3.ps1 -Rollback
```

复测使用独立代码副本和已结束会话目录，输出目录自行指定，分析脚本分别见[录屏对齐](../scripts/analyze_net2_phone.py)、[封装检查](../scripts/check_phone_fragments.py)。下例变量 `$mov` 指向用户提供的 83.9 秒 MOV，`$src` 指向待测版本的独立副本，`$closed` 指向已关闭的 408c6339a1bf 目录。测 net2 的故障用例加 `--baseline`，去掉只在 net3 有的 repair_fail。

```powershell
$py = '.venv/Scripts/python.exe'
& $py scripts/analyze_net2_phone.py $mov $closed phone-gap.json
& $py scripts/check_phone_fragments.py $src $closed packets.json
& $py scripts/test_phone_gap.py $src series.json --archive $closed --modes series --throttle --pcm
& $py scripts/test_phone_gap.py $src repair.json --archive $closed --modes repair repair_fail boundary --throttle
& $py scripts/test_phone_gap.py $src turns.json --archive $closed --modes turns
& $py scripts/replay_stutter_network.py $src nine.json --archive $closed --first 10 --last 18 --profiles managed-180-1200 managed-300-1000 managed-180-400 burst-180-1200
& $py scripts/replay_stutter_network.py $src matrix.json --archive $closed --first 10 --last 18 --profiles managed-0-0 managed-180-0 managed-0-1200 managed-180-1200 blob-0-0 blob-180-0 blob-0-1200 blob-180-1200
```

**仍需真机验证。** 没有在原手机或真实蜂窝链路上进行 net3 复测。无法事后确定 41789 ms 时具体断掉的通道。未验证持久断网、后台冻结、多人抢占或持续更低的吞吐。后续可按同一 revision 查看 input_submit、speech_route、speech_reserve、stream_repair、stream_fallback、connection_retry、speech_interrupted 和 speech_resumed，结合媒体进度和录屏判断。未向线上会话注入测试请求。

---

## 之前的 net1 调查与 net2 修复（以下均为历史记录）

2026-12-15，上海时间。**第二段已经开始播放，随后浏览器的流式媒体时钟停住。** 现网 `20261215-net1` 的两次有对白的会话中，5 轮多段回答都在第二段开播后 309–480 ms 进入 `waiting`。最久一轮到下一次换轮仍停在第二段约 0.242 秒处，前后相隔约 91.6 秒。直接原因是播放器在分片追加完成后没有检查播放进度，下载成功却不再前进时没有恢复路径。具体哪个浏览器内部条件触发了首次欠载仍待真机验证。

[脱敏事件及流水线摘录](stutter-second-segment/events.json) · [原片隔离回放](stutter-second-segment/closed-replay.json) · [修复补丁](../patches/stutter-second-segment.patch) · [故障注入结果](stutter-second-segment/final.txt)

**10:12:20 已更新 8870 静态文件。** 更新前确认活动会话数为 0，先换模块再换首页。逐个请求首页和三个 JS，[服务返回的哈希](stutter-second-segment/served.json)与[测试版清单](stutter-second-segment/files.json)一致，监听 PID 不变。已打开的页面仍运行旧代码，下一次加载页面生效。没有启动线上测试会话、重启服务、改写 `state/current.json` 或清理 runtime。

## 现场记录

确认 127.0.0.1:8870 的 Uvicorn PID 16368，09:35:48 启动，健康接口与 owner 指向 `releases/latent-20261214-live`。检查该版本启动后至 10:04 的 `runtime/`。A 为 `45ade138de1d`，B 为 `ec58b11835dc`，另一个会话 `72ecb34b24aa` 没有对白。按同一 revision 内的 segment_index=2 取样，排除单段和被新输入打断且未生成第二段的轮次。5/5 只描述这批样本，不能推算全体用户发生率。

| 会话 / 轮 / 第二段序号 | 第二段发布时间 | 两段发布间隔 s | 第二段开播至 waiting ms | 完整追加相对 waiting ms | 后续未见恢复的观察窗 s | 窗口终点 |
|---|---|---:|---:|---:|---:|---|
| A / 1 / 2 | 09:54:39.297 | 4.295 | 480 | −967 | 11.572 | 提前结束，段内 0.375 s |
| A / 2 / 13 | 09:56:33.004 | 4.746 | 406 | +852 | 29.927 | 提前结束，段内 0.337 s |
| A / 3 / 23 | 09:57:45.083 | 4.745 | 478 | +3314 | 30.240 | 最后遥测 |
| B / 1 / 2 | 09:59:00.286 | 4.705 | 309 | +1248 | 91.619 | 换轮，随后报段内 0.242 s |
| B / 4 / 9 | 10:01:30.636 | 4.774 | 374 | +393 | 26.189 | 最后遥测 |

服务端用 `events.jsonl.at`，前端用同页 `browser.items[].at_ms`，不跨设备相减。浏览器遥测批量上报，接收时间不能替代事件发生时间。最后遥测只能说明窗口内未见恢复，不能证明此后仍在卡。提前结束的 `speech_end` 也可能由停止、断连、换轮触发，不能算自然播完。

### 能排除什么

- **导演、回执和 GPU**。每轮在首段发布前已报 `generation_done`。第二段在首段发布后 1.56–3.04 ms 进入 `generating`，5 次均只渲染一次。`pipeline_timeline.jsonl` 与各段 `NNNN.profile.json` 交叉核对，应用 GPU 排队约 0.002–0.004 ms，Tela 任务窗口 4.036–4.480 s，转码 119–133 ms。每轮首段长 4.958 s，第二段均在首段播完前进入浏览器队列。后续段在卡停期间继续生成和下载。任务窗口含主机工作，不是纯 GPU 内核计时。
- **网络可引起初次欠载，但解释不了长停**。A1 的浏览器先在 59914 ms 完整追加第二段，60401 ms 切入，60418 ms 画出首帧，60881 ms 才报等待。此时媒体时钟为 5.333 s，扣掉首段恰为 0.375 s。之后第 3、4 段也追加完毕，到 72453 ms 停止时仍是 0.375 s。`speech_download` 在读取结束并逐块等待 SourceBuffer 的 updateend 后才记录，不能据此推定解码成功。
- **第二段已切入**。五轮均为 direct 音频、流式续段，首段结束至第二段 clip_start 仅 0–1 ms。等待时均为 readyState 2、未暂停、无媒体错误码。B1 在 34586 ms 报 waiting，35834 ms 第二段追加完成，54207 ms 第六段也已追加，54208 ms 的 suspend 仍显示 5.200 s。126205 ms 换轮，126223 ms 的段内时间仍为 0.242 s。没有 stream_fallback。没有真机录音，无法从画布首帧推算实际首声。
- **请求证据边界**。预请求在 generating 即发出，服务端 `early_segment` 等待发布，headers_ms 包含生成时间。B1 第二段为 4694 ms 等响应头、2674 ms 读体与追加。8870 使用 `--no-access-log`，`web-8870-20261215-093548.stderr.log` 有 4 条无会话及请求标识的 WinError 10054，不能据此归因。没有逐包链路、逐次 played 到达时间或真机解码器日志。

## 修复与边界

原 `static/speech-stream.js` 的 12 秒超时只看下载，读完就清除。`static/player.js` 依赖 currentTime 推进到下一段，遇到 waiting 只做记录。补丁 net2 在收到 waiting、当前片所有追加已完成、距段尾超过 100 ms 且前台媒体时钟连续 1.5 秒几乎不动时，调用已有的 recoverStream，从段内时间切到普通 MP4。该页面播放器后续回答继续用原生路径。保留生成、编码、分辨率、帧率和原始音画。代价是恢复时可能重新取片，后续切换可能增加短暂等待。1.5 秒是触发阈值，不是恢复上限。

## 验证及未完成项

在独立端口使用 Chrome 156，所有回放和故障注入均未连接生产会话。

| 测试 | 实测结果 |
|---|---|
| A1 已关闭会话前四段，保持实际发布时间，300 ms / 1 Mbps | [旧版](stutter-second-segment/closed-replay.json)和[最终版](stutter-second-segment/final-replay.json)的 direct、Web Audio 流式路径均能自然播完。最终版未报等待、掉帧或回退。桌面 Chrome 未自然复现真机卡停 |
| 第二段约 0.3 s 处冻结播放时钟并派发 waiting | [旧版](stutter-second-segment/baseline.txt)观察 3.208 s 后仍停在 0.311 s，未恢复。[最终版](stutter-second-segment/final.txt) direct / Web Audio 分别在 1.525 / 1.532 s 后恢复，第三段正常结束 |
| 已追加完成后再限速到 300 ms / 1 Mbps，触发相同故障 | 1.513 s 触发恢复，2.362 s 重新开播，段内位置 0.31736 → 0.31739 s |
| 短暂等待 350 ms、模拟未追加完 2.2 s、换轮取消 | 均未误触发。另测两条音频路径的[取消请求、换轮、停止、断连、挂断](stutter-second-segment/final-lifecycle.txt) |

[测试脚本](../scripts/test_second_segment.py)使用独立自测素材 net-release，提前派发三段以隔离播放故障。用 playbackRate=0 模拟时钟停止，注入时 Chrome 的 readyState 为 4，线上为 2。该测试验证恢复逻辑，不复现底层解码器状态。早期调试见[首轮注入](stutter-second-segment/recovery.txt)、[限速测试](stutter-second-segment/validation.txt)、[首次修复回放](stutter-second-segment/patched-replay.json)与[控制测试](stutter-second-segment/lifecycle.txt)。首次修复回放 direct 有一个占位采样，未见流式回退。

尚未完成真机复测。旧版遥测没有设备型号、精确缓冲区间或解码器错误，无法进一步断言是特定 Safari 版本、分片时间戳还是设备解码问题。net2 在卡停回退时附带媒体源类型、已追加序号、时钟、readyState 与缓冲范围。后续可核对 stream_fallback、同序号续播位置及下一段是否顺序开播。

## 复测与回滚

在仓库根目录运行。复测沿用本机已存在的 QA 素材，仅启动隔离 HTTP 服务。最后一条只检查反向补丁。

```powershell
$src = 'releases/latent-20261214-live'
& .venv/Scripts/python.exe -X utf8 scripts/test_second_segment.py $src
& .venv/Scripts/python.exe -X utf8 scripts/test_stutter_network_browser.py $src --fixture net-release
git -c core.autocrlf=false apply --check -R patches/stutter-second-segment.patch
```

回退时先确认四个线上文件仍匹配 net2 清单，在空闲时去掉最后一条命令中的 `--check` 执行，恢复 net1。原有 stutter-network 部署脚本会检查 net1 哈希，若需再回退该版，应先回退本补丁。
