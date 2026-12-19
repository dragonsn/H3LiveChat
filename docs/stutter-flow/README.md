# Chrome 限速连续对话

以 20261215-idle2 为基线。测试输出保存在 qa-records/flow1892，录屏取自网页原始 Canvas 与 Web Audio。全部指令交给已配置的导演服务，使用 RTX 4090 上的原生 8766。用 8870 的无消息测试会话管理引擎生命周期，18892 负责隔离的会话、导演自测状态与真实媒体服务。

[基线逐轮](before/turns.csv) · [基线逐片](before/segments.csv) · [基线统计](before/summary.json) · [播放器事件](before/browser.json)

录屏以首个动态待机起播为起点，不含首次模型装载。Chrome 156 视口 412×800，CDP 设 latency 100 ms、下载 500000 B/s、上传 200000 B/s。播放器画布 320×512，MediaRecorder 以 30 Hz 采集，媒体本身静音待机 16 fps，有声对白 24 fps。输入为六条真实文本，包含动作、聊天和问答。首帧以实际 canvas 绘制标记为准，首声以每段 Web Audio 分析器 RMS 首次超过 0.008 为准。录屏和分析器测的是数字音频，未测手机硬件输出。无测试对白写入线上状态。

基线录屏 103.39 秒，6 次输入全部触发暂停，6 次在途待机让出。Chrome 播放帧没有丢弃。首帧 5.003–9.098 秒。基线 39.982 秒停播按约 30 Hz 的播放器采样统计，各区间取首尾差。包括末帧呼吸形变、暂停和已结束。首轮导演首连 ConnectError 耗时约 4.06 秒，原配置回退到同一模型的第二次请求约 0.57 秒。

## 逐轮实验

| 构建和录屏 | 逐轮、逐片 | 首帧中位 | 首声中位 | 停播合计 | 最大交接 | 解码丢帧 / 片中缓冲 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [原版](before/playback.mp4) | [对话](before/turns.csv) · [片段](before/segments.csv) | 6.183 s | 6.483 s | 39.982 s | 9099.3 ms | 0 / 0 |
| [flow1](round1/playback.mp4) | [对话](round1/turns.csv) · [片段](round1/segments.csv) | 5.955 s | 5.963 s | 2.067 s | 1581.1 ms | 0 / 0 |
| [flow2](round2/playback.mp4) | [对话](round2/turns.csv) · [片段](round2/segments.csv) | 5.056 s | 5.181 s | 1.367 s | 621.1 ms | 0 / 0 |
| [flow3](round3/playback.mp4) | [对话](round3/turns.csv) · [片段](round3/segments.csv) | 5.691 s | 5.866 s | 0.067 s | 72.5 ms | 0 / 0 |
| [flow4](round4/playback.mp4) | [对话](round4/turns.csv) · [片段](round4/segments.csv) | 5.482 s | 5.607 s | 0.000 s | 26.4 ms | 0 / 0 |
| [flow8](round8/playback.mp4) | [对话](round8/turns.csv) · [片段](round8/segments.csv) | 5.391 s | 5.457 s | 0.000 s | 30.8 ms | 0 / 0 |

每组固定六条文本和相对停顿，导演实时返回，模型输出与 seed 不固定。小样本包含网络和生成波动，不能把差值全部归因于代码。每组均无 12 秒提示。gap_ms 为上一段 ended 到新片 clip_start。主动打断无 ended 时，从上一段最后一次采样起算，包含约 33 毫秒的取样误差。录像中的停播由 held、breath、ended、paused 或 readyState 小于 2 判定。单个样本的停播区间首尾差为 0。片中缓冲只统计该元素、该 URL 已经 playing 后的 waiting 或 stalled。首帧前的等待和预加载时的 stalled 不计入。原始浏览器记录为各轮 browser.json，起止区间见 holds.csv。所有组均按实际播放速度全程录像，不拼接，不循环待机片。

1. flow1 在同镜头下保留正在播放和已下载的静音片。后台渲染可与语音、打字和导演解析并行。发布对白时即启动下一段待机，前端按父片和版本认领。输入到首帧的六个长空档全部消失，但第六轮跳过 1.23 秒片头静音，留给下一段的时间太短。
2. flow2 保留 107 帧窗口内全部 85 张新画面，维持 16 fps，较原 79 帧增加 375 毫秒可播时长。加快同一提供商双端点配置下首次连接失败的回退，用本地 libav 直接读已发布音轨。六段原始基线经两种解码后浮点 PCM 逐样本相等。仍先下载完整 Blob，第六轮第一段待机生成完成到浏览器 ready 又用了 803 毫秒。
3. flow3 让对白后的第一段只渲染 4 组完整新帧，90−22=68 帧，16 fps，4.25 秒。其余延续 107−22=85 帧。用支持 Range 的 faststart MP4 直接预加载，不等待整个 Blob，并给短对白保留至少 3.80 秒的可播时间。记录真实起播位置修正预取截止时间。第 4 轮仅余 72.5 毫秒交接，其他交接在约一个采样周期内。逐轮事件可核查等待预取收尾的成本，6 轮最多 578 毫秒。模型、分辨率、采样步数和精度均维持原设置。静音续接按 16 fps 呈现全部新帧，和旧版抽帧方案相比，单位动作时间约延长 7.6%。

4. flow4 在收到输入时先检查可用片长。超过 7 秒才立即取消过剩预取，让 GPU 收尾与导演解析并行。实际只在第 1 轮保留了 297 ms 的预取收尾。全程 97.51 秒、25 段，[交接与尾帧记录](round4/holds.csv)中仅有孤立的单点采样。把相邻样本间隔算在内，不能解读为严格零毫秒。

[原版与 flow8 文字并排录像](text-comparison.mp4) · [flow8 流媒体审计](round8/audit.json) · [捕获的浏览器事件](round8/browser.json)

## 语音复测

文件麦克风重放本次自测角色生成的三段音轨，实际调用浏览器音频处理、WebSocket、服务端 VAD、ASR、导演和生成。时间从服务端报停前客户端最后一个 RMS 超过 0.008 的 100 ms 麦克风块算起，包含 VAD 和识别。此测试不能验证物理麦克风、回声和环境噪声。录屏为网页播放端输出，输入音轨单独保存在隔离测试目录的 microphone.wav。

| 构建和录屏 | 逐轮、逐片 | 首帧中位 | 首声中位 | 停播合计 | 最大交接 |
| --- | --- | ---: | ---: | ---: | ---: |
| [flow3 语音](voice3/playback.mp4) | [对话](voice3/turns.csv) · [片段](voice3/segments.csv) | 6.314 s | 6.314 s | 12.100 s | 4975.8 ms |
| [flow6 语音](voice6/playback.mp4) | [对话](voice6/turns.csv) · [片段](voice6/segments.csv) | 5.552 s | 5.652 s | 0.000 s | 20.5 ms |

flow3 在 65.47 秒中发生三处明显停顿。WebSocket 识别结果先清除等待标记，再更新版本，导致本应保留的待机队列被销毁。flow5 保留同镜头语音确认的队列，修复 SSE 与语音确认先后顺序，并阻止过期确认重新开始计时。flow6 避免把连续电平当作用户发言反复推迟预取。确认的语音起点和手工输入仍算用户活动。flow7 增加指令类别提示。flow8 合入连接复用后，六轮解析中位 456 ms，首帧和首声继续改善，但页面的 feedback_ms 仍为空。实测发现服务器没有向浏览器转发该事件。flow9 修正白名单，仅传类型、时间、版本和指令类别，单独量 feedback_ms。

## 原始问题和证据边界

手机原始 MOV 55.54 秒，30 fps。裁掉状态条和输入框，在中部 x=22–517、y=240–904 区域下采样灰度到 120×160，取相邻帧像素平均绝对差小于 3/255，持续至少 0.4 秒的低运动区间为 3.17–19.20、24.43–27.77、34.20–43.93、48.43–52.27 秒。低运动只能提示问题，不能直接推断 GPU 是否在渲染。文件开头已显示等待提示，在后续真实运动时也没有清除。保留 12 秒提示和 160 秒超时，在成功或停止时只清除过期的等待提示。受控基线也没有触发 12 秒提示，所以不能声称复现并消除了网络长尾。旧版历史事件中有一次同模型首次连接失败约 4.01 秒、重试约 2.29 秒、视频生成约 5.84 秒，总时长超过 12 秒。

## 构建与复现

[完整 flow9 补丁](../../patches/stutter-flow9.patch) · [逐文件 SHA-256](flow9-files.json) · [部署保护脚本](../../scripts/deploy_flow1892.ps1) · [语音并排对比](voice-comparison.mp4)

flow9 包含 [18885 的同提供商连接复用修复](../../patches/continuity-reuse-tls.patch)。DeepSeek 返回流结束标记后，最多再用 80 ms 消费 HTTP 结束块，允许复用 TLS 连接。首个同模型请求的连接时限 1.2 秒，保留原读超时与失败回退。没有替换提示词、模型或导演存档。上轮异常波动和本轮少量会话都不足以推断公网的长尾分布。

播放器和服务端根据会话、镜头版本和父片确认可用片段。预取估算以正在播的媒体进度校准。对白优先使用能覆盖预计渲染时间的最近一段尾码，预算普通回复 4.55 秒、动作 / 改景 5.68 秒。预计剩余不够且有直接后继在生成时，等待上限取 3.85 秒和剩余片长加 100 ms 中较小者。没有用旧片回放、补帧、低精度、降低码率或降帧来换取时间。原有 240 / 340 ms 淡入没有加长。快速横移时仍能看到原有交叉淡化的重影和片间位置变化。播放器报告的 gap 不能代表角色姿态完全连续。

关闭预取可用原有查询参数 idlePrefetch=0。旧页面、无版本开场、切换角色、后台取消等走原有或单独的失效分支。挂断和超时仍由 Session 追踪任务并调用原释放逻辑。线上超时 300 秒。随机种子保留显式指定值，未指定时的对白改用系统随机数，避免不同会话从同一固定序列开始。审计中的 [基线](before/audit.json)、[第四轮](round4/audit.json) 和 [语音修复](voice6/audit.json) 均为容器实读帧率、帧数、尺寸和请求步数。旧版单个会话内的种子本来也互异。

从仓库根目录使用 PowerShell。需本机正在运行的 8870、空闲的 8766、现有模型与凭据、Chrome、项目虚拟环境和 ffmpeg。每次实测都使用新运行名，测试脚本等待空闲，再通过无消息测试会话拉起引擎。18892 的 selftest 存档是独立副本。为避免误操作，已存在的运行目录不能覆盖。语音测试依赖本机 before 目录里的三条原始轨道。下列示例中的源目录为本机隔离版本。若在已经部署 flow9 的机器上运行，可使用 releases/latent-20261214-live 作为源目录，实测程序仍会复制到隔离目录。

```powershell
$src = 'qa-records/flow1892/dev'
.venv/Scripts/python -B -X utf8 scripts/test_flow1892.py --src $src --chrome
$env:H3_TEST_SRC = (Resolve-Path $src).Path
.venv/Scripts/python -B -X utf8 scripts/test_continuity_stream.py
.venv/Scripts/python -B -X utf8 scripts/bench_continuity.py repeat_text --src $src --mobile
.venv/Scripts/python -B -X utf8 scripts/bench_continuity.py repeat_voice --src $src --mobile --voice
.venv/Scripts/python -B -X utf8 scripts/report_continuity.py repeat_text repeat_voice
.venv/Scripts/python -B -X utf8 scripts/audit_flow1892.py repeat_text repeat_voice
.venv/Scripts/python -B -X utf8 scripts/compare_flow1892.py before repeat_text repeat_comparison
```

每轮原始浏览器观测和服务器时间线在 qa-records/flow1892/运行名 下，evidence/playback.webm 为原速录屏。文档目录中的单路 MP4 是 H.264 CRF 13、AAC、原分辨率和可变时间戳的兼容转码。并排版按录屏起点对齐，音频取自右侧录屏，左右均同步播放各自原时间线。标签取自 turns.csv 和 holds.csv，暂停至少 100 ms 才显示红字。结束先后不同，较短一路结束后显示结束提示。未压缩等待时间。片段记录可从各轮 segments.csv 追到对应生成请求。逐片 dropped 是浏览器计数，首声不是通过服务器音轨偏移反推。

## 部署与回滚

原补丁面向 releases/latent-20261214-live 的 20261215-idle2。只在 12 项源文件均匹配且 8870 没有会话、8766 已休眠并且进程归属正确时使用。先以 -VerifyFiles 校验补丁，再用 -CheckOnly 检查服务。去掉检查开关才会重启。不能将此补丁直接叠加到其他分支。回滚只针对已安装 flow9 的版本。

```powershell
./scripts/deploy_flow1892.ps1 -VerifyFiles
./scripts/deploy_flow1892.ps1 -CheckOnly
./scripts/deploy_flow1892.ps1
# 仅需回滚 flow9 时执行下面两行
./scripts/deploy_flow1892.ps1 -Rollback -CheckOnly
./scripts/deploy_flow1892.ps1 -Rollback
```


## 回归结果

[flow9 回归日志](flow9.tests.log) · [HTTP 流测试](tls9.tests.log)。29 项自动化测试覆盖会话关闭、已发布 latent、导演、父片选择、超时取消在途待机、SSE 分类信息过滤和实际逐帧发布。16 项 Chrome 检查覆盖实际 MP4 续播、预取开关、父链失效、语音确认、过期事件和挂断清理。4 项 HTTP 流测试覆盖正常结束、收尾超时、收尾异常和其他提供商。旧版导演用例改用候选源码，不再叠加它的历史补丁。仅 PNG 缓存用例为适配旧桩显式关闭 latent 和本机引擎管理。超时测试令隔离会话的最后活动时间早于 300 秒，验证真实看门狗取消待机任务并调用释放，最后一步以 mock 接收，不会杀正在测试的引擎。各轮真实 8766 的释放由 8870 会话删除和 runtime/hangup.jsonl 的 released 事件确认。

