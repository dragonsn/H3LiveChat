# 连续对话实测与代码说明

## 复现条件

在本机 RTX 4090、Chrome 156.0.8078.35 下，使用原生 Tela 8766、DeepSeek 和真实 FFmpeg 发布。8870 只创建无对白的测试会话管理显存，18873 运行隔离发布副本。每次启动复制独立 selftest，起点是 drift5 中同一位虚构成年精灵的尾帧和尾码。程序不向 8870 发对白，不写线上导演状态。测试使用默认预取、412×800 视口，浏览器端 Canvas 和 Web Audio 实时录制。Chrome 通过静音参数避免从机器扬声器外放，首声是当前媒体独立分析器 RMS 首次超过 0.008 的时刻。

按顺序输入「晚上好，你今天过得怎么样？」「向我挥一下手，跟我打个招呼。」「你最喜欢什么颜色？」「轻轻点一下头，告诉我为什么。」「你喜欢看星星吗？」「那你想去哪里看星星？」。从首次动态待机或上轮对白结束起分别等 1.1、2.4、1.4、3.7、0.85、2.2 秒，填入文字后等 0.8 秒再回车，最后额外等待 6 秒。录制从第一段动态待机开始，不含加载模型，控制组和试验组都使用真实随机待机种子。录屏以 30 Hz 采集，播放器和 MP4 的源帧率不变。

## 怎么读这些数字

- 每轮 CSV 中的 first_frame_ms 与 first_sound_ms 都从 input_submit 算起。前者取浏览器第一次真正画出对白的回调，后者取数字音频。gap_ms 是前一对白 ended 到其直接待机子片开始播放。margin_ms 是 ended 减去该子片 Blob 可用时刻。空值表示缺少该事件。
- held_ms 按同一测量脚本在角色画布采样时读取 held 和 breath，累计冻结或单帧形变占位时间。原播放器内部 fallback_seconds 恒为零，无法作对照。clock_gaps250 是采样中媒体时钟或片段 ID 连续 250 ms 以上不变的区间数。replay_ms 统计播放同一段无声视频第二遍以后的时间，单独报告，不能算成新增帧。
- 录屏另用 PyAV 按实际 PTS 解码，画面缩至 96×64，计算相邻 BGR 帧的平均绝对差除以 255。主阈值 0.0004 和播放器的静止检测保持一致，同时列出 0.002 阈值下的敏感性结果。编码噪声、自然静止、眨眼等均会影响结果。另核对了[原手机录屏中央区域](mov-motion.json)，阈值 0.002 时有 28 个至少 250 ms 的低变化间隔，最长 700 ms。录屏设备和场景均不同，手机数值不直接代入实验前后差值。
- render_ms 采用各段服务端原字段，待机含发布和尾帧保存，对白为单次原生 HTTP 任务耗时。native_ms 来自 Tela 自报 wall_ms。http_residual_ms 含驱动排队、轮询、上传与下载等，不能全部归因于抢占。所有时间差取同端时钟。trace 中的原始时戳保留各自单位。
- 每段对白和待机由真实模型生成。DeepSeek 网络首包、模型回复、GPU 波动和动作复杂度都会改变耗时。中位数之差不具备可加性，不能把总体快慢都归因于某一个开关。

## 代码路径

1. 原播放器在键入、语音电平、VAD 捕获和提交时重复中断，暂停当前动态待机，丢弃已预载的子片。候选版本给有版本、父片和角色校验的无声片保留播放权。允许一次匹配的用户提交跨 revision 沿用同一镜头的子片，设置修改、断线、隐藏、停止、挂断和新对白到达仍清理过期分支。
2. 只有本镜头已完整下载的静音 16 fps MP4 可以在缓冲耗尽时按原速从头续播。恢复新片就立即切走。不会回到素材库，也不循环对白和音轨。复用可能让动作重复。启动阶段尚无任何动态片时，仍可能显示首张预览。
3. 最后一段对白提交有效尾码后，服务端主动启动首段待机。浏览器按 revision、shot_version 和 speech 父 ID 取回同一任务。关闭预取时不主动启动。工作线程由事件唤醒，外部导演请求可与冷启动重叠，真正推理仍受 GPU 锁、健康检查和显存保护约束。
4. NVML 直接读取显存和利用率，失败回退到 nvidia-smi。利用率超过 10% 时短时复查，最长约 400 ms，期间不持有 GPU 锁。仍忙时返回 204。CPU 进程内解码最终 AAC 做音量检查，保留 CLI 回退。发布编码、分辨率、音频、模型、量化和采样不变。
5. 12 秒仍允许用户继续说话，保留等待遥测，在状态栏显示进度。错误和最终超时仍单独报告。新版本对浏览器只在非录制、非转场的直接音频设备上降低诊断像素读取频率，视频绘制和音频采样不受影响。

## 分项证据

- [微基准原始数值](micro.json)使用相同六段发布 MP4 比较。PyAV 与 FFmpeg 解码后的 16 kHz 单声道浮点 PCM 全部逐样本相等，耗时中位 7.65 与 36.96 ms。12 组利用率查询 NVML 中位 0.226 ms，nvidia-smi 46.96 ms。单测收益只在实际触发相应检查时适用。
- 第一版 [trial](trial-summary.json) 的 88.82 秒内有 6 轮对白，0 毫秒占位，1 次 2.63 秒静音视频复用，最长低变化间隔 116 ms。[逐轮](trial-turns.csv) · [逐片](trial-idle.csv) · [退让](trial-waits.csv) · [浏览器和原生时序](trial-trace.json)。首轮在待机渲染 2.72 秒时才抢占，随后原生 HTTP 耗时比 Tela 自报多 1.00 秒。第二版在玩家提交时提前让出不接近完成的待机作业，让残余 GPU 工作与导演推理重叠。接近完成且仍属于同一镜头的片段可完成发布。对白就绪后不主动等待机渲染。
- [浏览器回归](browser-tests.txt)包括预取开关、错误父片、取消、挂断和 Chrome 下的直接音频分支。[超时记录](timeout.json)来自独立 watchdog 测试，持续轮询而不产生用户活动，300.34 秒关闭。此项未持有 GPU，真实显存释放另按 8870 的会话日志核对。

## 语音确认顺序

使用第一组实验中第一段对白的原音轨作为 Chrome 文件麦克风输入，WebSocket、VAD、ASR、导演和 GPU 实际运行。CDP 设 100 ms 延迟、下载 500000 B/s、上传 200000 B/s。以客户端收到 VAD 结束前最后一次 RMS 超过 0.008 的 100 ms 输入块为起点，首帧和首声包含识别等待。每组仅一次，无法评估硬件回声和真实移动网络。

| 版本 | 首帧 | 首声 | 等待时重播 | 对白后交接 | 对白结束时子片余量 |
|---|---:|---:|---:|---:|---:|
| [motion2](mic.mp4) · [时序](mic-turns.csv) · [逐片](mic-idle.csv) | 5.464 s | 5.581 s | 2.60 s | 142.3 ms | −125.7 ms |
| [motion3](mic3.mp4) · [时序](mic3-turns.csv) · [逐片](mic3-idle.csv) | 4.746 s | 4.862 s | 0 s | 19.0 ms | 0.1 ms |

[原始事件](mic-trace.json)中，voice_ack 前清空等待标志，版本更新销毁两个同镜头待机任务。motion3 保留转写期计时器，先接纳新版本，拒绝过期确认，避免提前跳到下一待机。仅电平变化不刷新会话活动时间。见[复测事件](mic3-trace.json)和[浏览器回归](motion3-tests.txt)。语音结束至首声的差值有约 586 ms 来自导演耗时波动。交接余量几乎耗尽，网络再慢仍可能冻结。motion2 测试 Windows 在断开连接时出现一次 WinError 10054 回调，浏览器没有记录播放错误。motion3 未出现该回调。

## 复跑

从项目根目录使用现有模型、导演配置、Chrome 和 FFmpeg。每次用新的运行名。脚本将 app 和 static 复制到隔离目录。第三个位置参数为空时起点取现场发布代码。--mobile 仅限速，--voice 后接输入文件。--delay 只供额外注入导演等待，所有正常统计都未使用。

```powershell
.venv/Scripts/python.exe -B scripts/measure_playback_buffer.py check_before 6 before
.venv/Scripts/python.exe -B scripts/measure_playback_buffer.py check_after 6 work
.venv/Scripts/python.exe -B scripts/report_playback_buffer.py check_before check_after
.venv/Scripts/python.exe -B scripts/check_buffer_quality.py check_before check_after
.venv/Scripts/python.exe -B scripts/compare_playback_buffer.py check_before check_after
```
