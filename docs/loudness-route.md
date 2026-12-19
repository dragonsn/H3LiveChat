# 手机音量开满仍偏轻

2026-12-15 18:14（上海）已在 8870 上线 `20261215-audio-route1`。结束现有通话后刷新，加入通话，在麦克风按钮下方查看音频选项。

**最值得排查的是开麦时手机采用的录放音模式。已证实旧版关麦后仍持有采集轨道，无法从旧日志认定这部手机用了听筒。** 三段对白都有未静音的直放记录。发布过程有可复现的响度差，但没有发现额外的音量倍率。没有连接到可做声学测量的 iPhone 或安卓手机，不能声称真机已切到外放或提升了多少分贝。

## 使用方法

1. 如果出现“对白输出”，优先在列表里明确选择手机扬声器。浏览器公开设备且允许切换时，可以保持开麦。选“系统默认”撤回选择。浏览器未提供可选设备时不显示此项。
2. 若没有扬声器选项或声音仍轻，勾选“声音偏轻？试用媒体播放”。角色说话时释放本页麦克风，整轮播完后自动重新请求采集。首次使用或重新开麦可能需要授权，看到“麦克风已开”后再说话。默认不勾选，保留连续开麦，避免每轮重授权或丢失开头几个字。
3. 也可以在长对白中点“麦克风已开”，关麦后继续听同一段。保持关麦时可继续打字。再点“麦克风已关”恢复语音，若对白还在播放则等播完恢复。拒绝或无法恢复授权时回到文字对话，可点“加入通话”重试。

## 证据

### 样本会话

在 `releases/latent-20261214-live/runtime/87579b24cca0/events.jsonl` 中，`app_build` 为 `20261215-system-volume` 且 `direct_audio=true`。浏览器记录 9 次麦克风输入提交标记和 2 次文字输入标记。服务端 `voice_closed` 累计接收 463 块语音、提交 8 次。浏览器标记包含识别尝试，不等于实际提交数。

| 段号 | 浏览器 playing 时间（上海） | route | muted |
|---|---|---|---|
| 0012 | 17:54:26.089 | direct | false |
| 0013 | 17:54:41.661 | direct | false |
| 0015 | 17:54:58.993 | direct | false |

- `static/player.js` 的 direct 表示元素直放。iOS 和 Safari 走这条路径，常规安卓 Chrome 有 AudioContext 时走 Web Audio。这里的 direct、`speech_route=native` 和 `clip_start.audible=false` 都不能证明听筒、外放或无声。最后一个字段来自待机素材标记，普通对白通常没有这个字段。直放也没有分析器的 `first_sound` 记录。
- 旧版 `static/app.js` 只在加入语音后调用带回声消除、降噪和自动增益的 getUserMedia。打字本身不开麦。静音和回复期间通过 worklet 与 WebSocket 的 `voice_gate` 禁止上行，没有停止采集轨道。摄像头独立请求 `audio:false`。见[旧版实测](loudness-route/baseline.txt)。
- [上一轮补丁](../patches/system-volume.patch)去掉的是**有声待机按 0.12 倍播放**，原来普通对白设为 1。无声待机没有可放大的对白音轨。这次样本已在上一轮补丁之后。

### 原片与发布片

用 FFmpeg 8.1.2 对 14 个已发布段号逐一配对 `NNNN.attempt0.h3.mp4` 和 `NNNN.mp4`。表中响度为 integrated LUFS，平均和峰值来自 volumedetect，单位 dBFS。中间两列重放既有滤镜，不改文件。

| 段 | H3 双声道 | 裁剪变速后双声道 | 混成单声道 | 发布 AAC | 发布减原片（LU） | 平均原片 → 发布 | 发布峰值 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 0012 | -10.2 | -10.0 | -10.9 | -12.7 | -2.5 | -15.2 → -14.1 | 0.0 |
| 0013 | -10.6 | -10.7 | -12.0 | -13.4 | -2.8 | -16.2 → -14.9 | 0.0 |
| 0015 | -13.9 | -13.9 | -14.1 | -14.8 | -0.9 | -18.9 → -16.5 | 0.0 |

[全量 CSV](loudness-route/pairs.csv)中，14 段发布后比原片低 0.9 至 3.6 LU，逐段差值均值为 -2.33 LU。按 `app/pipeline.py`、`app/media.py` 和 `app/postprocess.py` 重建处理链，裁剪和时间调整平均 +0.03 LU，单声道混音平均 -0.84 LU，其余 AAC 编解码及时间封装差异平均 -1.52 LU。0012、0013 去掉前 22 帧重叠再做 102/100 倍变速，0015 没有这两步。按现有 32 kHz、单声道、48 kb/s AAC 配置单独重编音频，转为 ADTS 比对，**14/14 与发布音轨逐字节一致**。没有额外压低的处理步骤。

双声道与单声道的 R128 读数不能直接换算成手机声压。用 [FFmpeg dualmono](https://ffmpeg.org/ffmpeg-filters.html#ebur128-1) 模拟单声道送左右两路测量，三段发布片分别为 -9.7、-10.4、-11.7 LUFS。该假设下全组相对原片为 -0.6 至 +2.2 LU。这个对照只说明声道口径的影响。三段 0.0 是解码样本峰值，不代表真峰值或手机实际音量。

### 为什么不全程强设 playback

- [W3C Audio Session](https://www.w3.org/TR/audio-session/) 定义播放或录放用途，未提供物理听筒状态。[WebKit 的 MediaDevices 实现](https://github.com/WebKit/WebKit/blob/main/Source/WebCore/Modules/mediastream/MediaDevices.cpp#L157-L160)会在不兼容的类别覆盖下拒绝音频采集，返回 InvalidStateError。不能依赖录音时强制 playback 来维持双向语音。
- [WebKit iOS 实现](https://github.com/WebKit/WebKit/blob/main/Source/WebCore/platform/audio/ios/AudioSessionIOS.mm#L210-L243)在未偏好听筒时给 PlayAndRecord 加 DefaultToSpeaker。[WebKit 218012](https://bugs.webkit.org/show_bug.cgi?id=218012#c49) 和 [236219](https://bugs.webkit.org/show_bug.cgi?id=236219) 有开麦后路由、媒体响度随设备和版本变化的报告。即使仍走扬声器，也可能听起来偏轻。这些资料不能替代本机实测。
- [Chromium Android 音频管理器](https://github.com/chromium/chromium/blob/main/media/audio/android/audio_manager_android.cc#L727-L759)在部分启用输入处理的路径会进入通信模式，最后一个输入流关闭后恢复。逐流选设备等分支有例外，不能据此断定安卓用了听筒。
- playsinline 控制视频呈现。改用 Web Audio 本身也不能指定扬声器。[元素 setSinkId](https://developer.mozilla.org/en-US/docs/Web/API/HTMLMediaElement/setSinkId) 和 [AudioContext.setSinkId](https://developer.mozilla.org/en-US/docs/Web/API/AudioContext/setSinkId) 依赖具体设备、浏览器支持和权限。空 ID 表示系统默认。实现按能力检测，保留用户的耳机选择，不按名称猜测或强制重定向。

## 代码与验证

[补丁](../patches/loudness-route.patch)仅修改实际发布目录下的 `static/app.js` 和 `static/index.html`。保留原有播放器、输入约束、模型、分辨率、帧率、步数、音视频码率及画质设置。

- 手动关麦或开启媒体模式后的有声播放会断开输入源，调用 [track.stop()](https://developer.mozilla.org/en-US/docs/Web/API/MediaStreamTrack/stop)，有 Audio Session API 时请求 playback。重新采集前还原 auto，挂断清理本页设置。其他应用或标签页也可能占用麦克风。无 API 或写入失败时仍执行轨道释放。
- 语音连接和原来的防回声机制保留。连续回复中间不反复开麦，播放结束、解除锁定、回声保护期结束且页面可见才恢复。手动关麦优先，挂断后迟到的采集流立即停止。
- 在原有浏览器遥测中增加 `audio_session`，记录平台类别、会话请求与读回、轨道状态、播放路径、是否选了输出及错误名。无设备名称或 ID。页面可查看 `window.callDiagnostics.marks.filter(m=>m.name==='audio_session')`。这些字段不能直接读取系统混音器或物理出口。
- [部署记录](loudness-route/deploy.txt)显示 18:14:04 和 18:14:10 两次均为 0 会话、0 活动连接，Tela 休眠。只更新静态文件，Web PID 96120 前后不变，未由本任务启动或重启服务。`state/current.json` 哈希不变，未清历史 runtime。[文件哈希](loudness-route/files.json)与 HTTP 响应一致。
- [发布后测试](loudness-route/postdeploy.txt)从 8870 下载页面和静态资源，核对哈希后在隔离服务回放，未创建线上测试会话。Chrome 156 使用模拟麦克风，原生轨道关麦后从旧版 live 变为 ended，恢复后继续发送 PCM。另模拟 iOS 直放和安卓 Web Audio 分支及设备 API，验证切换输出、选择失败、停止朗读、双段连播、手动关麦优先、权限拒绝、API 异常、挂断后迟到授权。无增益节点、音量写入或播放器错误。[播放器四组回归](loudness-route/player.txt)覆盖直放和 Web Audio 各自的 MSE 与独立 MP4，交互前预览静音一次，交互后无音量或静音写入。
- 真机复核可先断开耳机和蓝牙，保持同一台手机、同一距离、同一系统音量。长对白中途关麦，记录是否从顶部听筒转为底部或双扬声器，是否仅响度改变。再试自动模式，确认整轮无中途切换、播完后下一句能识别。若关麦前后无变化且纯文字播放也轻，需继续检查该机媒体输出、浏览器或外接设备，不能归因于麦克风。

## 复测与回滚

在仓库根目录执行。音频分析只读样本，浏览器测试使用独立端口、模拟采集和本地样本。

```powershell
.\.venv\Scripts\python.exe scripts/measure_loudness_route.py
.\.venv\Scripts\python.exe scripts/test_loudness_route.py
.\.venv\Scripts\python.exe scripts/test_system_volume.py
```

[部署脚本](../scripts/deploy_loudness_route.ps1)使用 Web 部署互斥锁并校验进程归属、文件版本与空闲状态。忙碌或版本变化时退出。[隔离正反向验证](loudness-route/roundtrip.txt)确认回滚后两份文件与原版哈希相同。回滚后刷新页面即可回到 system-volume，无需停 Web。

```powershell
.\scripts\deploy_loudness_route.ps1 -Rollback -CheckOnly
.\scripts\deploy_loudness_route.ps1 -Rollback
```

重新发布可执行 `.\scripts\deploy_loudness_route.ps1`。
