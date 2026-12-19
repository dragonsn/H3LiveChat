# 连续指令与真机生成测试

[左右对比录屏](compare.mp4) · [完整原版](baseline.mp4) · [复用连接后六轮](pooled.mp4) · [限速动作](mixed.mp4) · [麦克风链路实验](micshort.mp4)

对比屏按两次录制各自的开始时间对齐，保持原速，至较短一侧结束。音轨 1 为改后，音轨 2 为改前。后续指令随各轮实际结束而发送，两边没有人为对齐对白。视频主体是未经拼接的网页播放器 Canvas，标签根据同次浏览器日志后加。Canvas 不包含聊天按钮、错误条等页面元素。

手机原片按 30 Hz 读出 1666 帧。裁取 x=90–449、y=225–909，缩至 160×288 灰度图，仅用于计算[相邻帧绝对差均值](phone-mae.csv)。按差值小于 3/255 找到约 3.13–19.23、24.40–27.73、34.17–43.97、48.40–52.30 秒四段低运动。这个阈值能筛查飞行中的大幅停顿，不能判定一般静态场景是否卡住。原片开始时已有等待提示。未将原片时钟强行匹配到某条服务器会话。

测试目录为 qa-records/continuity。Chrome 156 无头模式，412×800 视口，18885 独立 Web，真实 DeepSeek、Tela 8766 和 RTX 4090。状态指向各自的 selftest.json，起点为成年虚构角色 Fairy 的同一 I4 尾码。8870 只用于管理引擎的空会话，测试指令、视频、事件和状态写入隔离目录。下面是候选版对照，部署结果以[主文档](../stutter-fix.md)为准。

| 版本 | 六轮首帧中位 | 六轮首声中位 | 输入至首帧间视频空档合计 | 单次交接最大空档 |
| --- | ---: | ---: | ---: | ---: |
| [原版](baseline-turns.csv) · [逐片](baseline-clips.csv) · [事件](baseline.json) | 5.697 s | 5.972 s | 33.575 s | 6311.1 ms |
| [原待机窗口，连续预取](v1-turns.csv) · [逐片](v1-clips.csv) · [事件](v1.json) | 6.069 s | 6.461 s | 0.084 s | 18.4 ms |
| [短待机窗口实验](short-turns.csv) · [逐片](short-clips.csv) · [事件](short.json) | 6.624 s | 6.749 s | 0.076 s | 17.3 ms |
| [保留全部 85 帧](full-turns.csv) · [逐片](full-clips.csv) · [事件](full.json) | 5.775 s | 5.878 s | 0.106 s | 19.6 ms |
| [混合窗口 continuous5](rapid-turns.csv) · [逐片](rapid-clips.csv) · [事件](rapid.json) | 7.253 s | 7.403 s | 0.102 s | 18.4 ms |
| [连接复用 continuous6](pooled-turns.csv) · [逐片](pooled-clips.csv) · [事件](pooled.json) | 5.463 s | 5.913 s | 0.089 s | 16.8 ms |

所有版本按相同六句话和同样的相对时间输入。包括挥手、点头和普通聊天。提交至首帧以 Canvas 首次画出本轮对白为准，首声为当前片 WebAudio RMS 超过 0.008 的第一帧。视频空档从前片 ended 或切到 tail-breathe 计至下一片 clip_start，按实际输入到起播的交集求和。待机中途直接切入对白没有 ended，不记为空档。逐片 render_s 对对白为原生渲染计时，对无声待机包含发布。prepare_s 是对白 generating 到可发布，含 render_s。首帧和首声不含冷启动时间。

两轮候选均未回放旧片或延长等待提示阈值。第一轮保留 107→79 待机窗口，但第 4 句额外等待 3.094 s。第二轮使用 90→68 作为前 3 个无声窗口，每秒仍为 16 帧，22 帧前缀之外全部原生帧都发布。预取收尾等待中位由 0.891 降至 0.500 s，但第 6 轮导演解析用了 3.649 s，实际首帧中位未改善。这两轮均为调参实验。

第三轮保留 107 帧窗口的全部 85 个新帧，仍以 16 fps 交付。对白就绪即在服务端启动子片和后继，不等浏览器起播，最多预取两片。收到指令后，导演和待机可并行，解析完成的分类型状态反馈中位 0.583 秒。若预计覆盖不足，只等已在生成的直接后继收尾，收尾中位 0.258 秒，最长 1.781 秒。随后选择能覆盖对白渲染时间的最近父片，取消更远的推测。客户端按镜头版本、角色和父链校验，收到对白立即切换。与本机基线相比首帧中位慢 78 ms，首声中位快 94 ms。仅六次，不能把小差值视为确定的速度提升。未出现 12 秒提示或中途缓冲。可核对[原版媒体](baseline-media.json)和[改后媒体](full-media.json)，包括实际分辨率、帧率、步数、独立待机 seed 和尾码校验。只看录屏 PTS 或静止帧会漏掉原版的尾帧形变。

## 限速和语音

隔离 Chrome DevTools 网络设定为延迟 120 ms，下行 2.5 Mbps，上行 1.25 Mbps。录制结束再关闭限速导出视频。没有经过公网隧道，也没有在物理 iPhone 上重测。

- [三轮语音](micshort-turns.csv) · [逐片](micshort-clips.csv) · [浏览器](micshort.json) · [媒体](micshort-media.json)。Chrome 文件麦克风输入取自基线前三段语音，每隔 17 秒注入一段。AudioWorklet、WebSocket、Silero VAD、SenseVoice、导演、生成、播放走真实路径。计时从最后一个高于阈值的采集块开始。短窗实验中最大交接空档 15.6 ms，首声 6.74–8.36 秒。第二段只识别出“嗨”，此测试不能证明识别准确率。
- [持续动作四轮](movetest-turns.csv) · [逐片](movetest-clips.csv) · [浏览器](movetest.json)。全 85 帧方案将首个待机的描述与 MP4 放进同一 HTTP 响应。在持续摆动、挥手、聊天和停止指令中，两次对白结束后首片仍迟到 369.5 和 501.4 ms。首声最长 10.11 秒，其中解析 3.47 秒、预取收尾 1.03 秒、生成到发布 4.93 秒。
- [混合窗口同组四轮](mixed-turns.csv) · [逐片](mixed-clips.csv) · [浏览器](mixed.json) · [媒体](mixed-media.json)。continuous5 把对白后的第一段改为 90 帧生成、68 帧发布，后续用 107 帧生成、85 帧发布。均为 16 fps，跳过同样 22 帧重叠前缀，不再抽掉新帧。比原 107→79 方案多 6 帧，动作按同一帧率播完需多 375 ms。17 段视频，最长交接空档 49.4 ms，输入等待期空档合计 43 ms。首帧中位 7.850 s，首声中位 7.933 s。最慢的挥手指令中，导演用 3.595 s，已预取够用的片段，额外等待 0 s，生成至发布 5.465 s，首帧 9.333 s，首声 9.483 s。

## 导演请求的连接复用

[混合窗口六轮媒体核验](rapid-media.json)中，23 段视频的交接均不超过 18.4 ms。第 2 和第 6 轮中导演解析分别用时 3.627 s 和 3.501 s。首声中位数比原版慢了 1.43 秒。逐次跟踪 httpx 的 HTTP/1.1 和 TLS 事件，发现每次看到数据流的结束标记就跳出，导致该连接无法入池。相同提供商的七次极短独立调用中，前三次在结束标记处退出，三次均新建连接，随后四次完整消费结束块，只有第一次需新建连接。网络及模型波动可能共存。

continuous6 只对已收到完整结束标记的 DeepSeek 请求多读至 HTTP 结束块，收尾最多 80 ms，晚到数据不再拼入 JSON。即使连接随后中断也保留已完成的答复，取消仍向上传递。模型、提示词、参数、主备地址和密钥来源不变。短对白跳过片头静音时至少保留 3.85 秒播放时间，以便下一段完成渲染和下载。这可能使长静音开头的首声稍晚。

浏览器录屏右侧为 continuous6。[网络时序](pooled-network.jsonl)记录 6 次完整 POST，1 次 TLS 握手，后 5 次复用，未记录认证头和请求内容。导演已确认的分类反馈中位 479 ms，最慢 671 ms。六轮 21 个片段，[媒体核验](pooled-media.json)测得 15 个不同待机 seed。第 4 轮在 508 ms 完成导演解析，当时可用画面仅余 5.34 s，渲染至发布实际用了 5.42 s。等待预取完成增加了 2.56 s，首声 8.64 s。原版与 continuous6 的首声中位只差约 60 ms，样本不足以证明普遍提速。原版和候选都没有触发 12 秒提示。

画面切换仍采用原有播放器的转场，没有加长、插帧或降码率。以录屏中切入对白前 85 ms 至切入后 280 ms 的相邻帧灰度绝对差峰值作辅助观察，缩至 160×256 后，[原版](baseline-cuts.csv)为 6.93–13.13，[continuous6](pooled-cuts.csv)为 8.52–14.15。新片可能从还未播完的动作切入对白。不同随机结果的自然动作也会增加这个数值，不能据此证明动作完全无跳变或主观清晰度相等。

## 复测和回退

以下为本目录独立构建。continuous7 在 continuous6 上增加语音起点和语音确认时保留当前片、过滤过期确认，并避免把持续环境音电平当成会话活动。[回归记录](final-regression.txt)包含队列、请求、挂断、7 位 latent 前缀及预取分支。另用 Chrome 访问实拍 MP4，在移动视口和 iPhone UA 下验证[直接音频分支](direct-audio.txt)。公网根地址只读访问返回 302 密码页，没有用生产会话发送测试文本。基线从已进入动态待机开始，未覆盖引擎休眠后加载模型的 15–16 秒。

[代码补丁](../../patches/continuity-4090-final.patch)从 idle2 制作，[清单](files.json)每项按改前、改后顺序列出哈希。[部署脚本](../../scripts/publish_continuity.ps1)默认只检查。只有线上与清单改前完全一致、没有会话、8766 已释放、没有其他验收正在运行时才可应用。其他构建的回滚请使用[主报告](../stutter-fix.md)对应命令。

```powershell
pwsh -NoProfile -File scripts/publish_continuity.ps1
pwsh -NoProfile -File scripts/publish_continuity.ps1 -Apply
pwsh -NoProfile -File scripts/publish_continuity.ps1 -Rollback
pwsh -NoProfile -File scripts/publish_continuity.ps1 -Rollback -Apply
```

复跑时给每轮取新名称，不覆盖历史运行。基线和候选快照位于 qa-records/continuity 下的 original、fast 和 final。脚本需本机角色资源、已有锚点文件和已配置的导演服务，使用无消息会话启动本机引擎，新增录制在隔离目录。语音回放的输入来自已录制的 baseline。

```powershell
.venv/Scripts/python -B scripts/measure_continuity.py check_old 6 original
.venv/Scripts/python -B scripts/measure_continuity.py check_new 6 final
.venv/Scripts/python -B scripts/measure_continuity.py check_mic 3 final --mobile --mic
.venv/Scripts/python -B scripts/summarize_continuity.py check_old check_new check_mic
.venv/Scripts/python -B scripts/verify_continuity_media.py check_old check_new check_mic
```
