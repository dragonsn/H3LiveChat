# 8870 麦克风识别与 v2 对白字幕

2026-12-17 22:12（上海），已上线 [v2](http://127.0.0.1:8870/v2/)。开麦听写走 Qwen3-ASR-0.6B INT8，字幕默认开启。点击右上角齿轮，关闭「对白字幕」即可隐藏当前和后续字幕。选择保存在当前浏览器的 `h3-v2-captions` 中，对话历史仍在设置的「聊天历史」里。

## 麦克风实测

在 8870 新开一个测试会话，用 Chrome 的麦克风按钮打开系统默认 48 kHz 录音设备 Voicemeeter Out B1。用 WinMM 向已有的 Voicemeeter Input 总线播放 `zh45_clean.wav`。未替换浏览器设备、WebSocket、会话或提交接口，也没有更改系统设备设置。通过 AudioWorklet 发出 76 块，服务端收到 76 块，丢弃 0 块，回传 6 次预览并提交 1 次。最终文字为「如今，为这次赛事服务的志愿者们更为年轻。」从 `capturing` 到第一条预览约 829 ms，从 `transcribing` 到收到最终文本 637 ms。单句测试覆盖系统虚拟声卡，未测物理麦克风、手机收音、扬声器回声和房间噪声。

[中间回显](live-partial.jpg) · [最终回显](live-final.jpg) · [线上帧记录](live.txt) · [隔离听写回归](dictation.txt)

### 30 条固定回放

按 [原评测](../asr-bench-20261217/README.md) 的中文、普通英文、口音英文三组，各取编号 03、09、15、21、27、33、39、45、51、57。每组 4 条干净语音，10、5、0 dB 各 2 条。两种识别器都用相同的 Silero 800 ms 前后缓存。每条输入的 16 kHz PCM16 以 100 ms 一块附加 epoch，走[发布版处理函数](../../scripts/test_mic_asr_replay.py)的上采样、MeetingVAD、transcribe、有效句判断和提交。传输与会话使用测试替身，终句串行计时，禁用中间预览。评分单独使用评测环境的 `score.tokens` 和 Levenshtein 距离。

| 按片尾前交付计，漏检和未收尾按空 | 中文 CER | 普通英文 WER | 口音英文 WER | 热解码 P50 / P95 |
|---|---:|---:|---:|---:|
| [Qwen3 逐条结果](qwen3.csv) | 4/142 = 2.82% | 22/129 = 17.05% | 20/89 = 22.47% | 661 / 884 ms |
| [发布版 SenseVoice auto 逐条结果](sensevoice.csv) | 4/142 = 2.82% | 21/129 = 16.28% | 20/89 = 22.47% | 79 / 126 ms |

| Qwen3 | 干净 | 含噪合计 | 仅自然收尾 | 解码 P50 / P95 |
|---|---:|---:|---:|---:|
| 中文 CER | 6.00% | 1.09% | 2.82% | 552 / 678 ms |
| 英文 WER | 11.11% | 21.33% | 6.14% | 796 / 904 ms |
| 口音英文 WER | 19.51% | 25.00% | 16.87% | 710 / 813 ms |

- 两组各 28 条自然交付。`en33_10` 到片尾仍未收尾，`l215_5` 漏检，都是 PRESTO 餐厅噪声，共计 21 个词的删除错误。没有用文件末端强制送出补分。`l239_5` 英语被 Qwen3 听成中文。小样本没有复现全量评测的英文优势，不适合据此推断总体改善。
- 30 条切分状态和交付尾点与原 Silero S8 记录一致，28 条 Qwen3 文本与对应离线切片结果完全一致。中文数字规整沿用原评测，包括 `zh39_5` 的 cn2an 格式警告。
- 预热 2.246 秒，CPU 4 线程，最多新增 80 token。解码统计 28 次 `transcribe`，包括锁、重采样和本地进程通信。按每句参考终点到 VAD 送出的时长加本句热解码，Qwen3 的 P50/P95 为 1437/1744 ms，SenseVoice 为 903/1072 ms。该估算不含浏览器、网络、对话或视频生成。

### 连续说话与半双工

收到 `transcribing` 后，v2 会停送音频，正常提交后还会等待回复和播放结束。另用隔离 WebSocket 以实际 100 ms 节奏打开 `dictation=1`，在上一句的 VAD 终点后不等浏览器停送，立即续传 `en03_clean` 从第 1 秒开始的语音，收到终句即停。下表记录服务端忙时的实际丢块数，每块 100 ms。提交由本地测试会话即时确认。[测试日志](busy.txt)

| 上一句 | Qwen3 忙时 / 丢块 | SenseVoice 忙时 / 丢块 |
|---|---:|---:|
| zh03_clean | 482 ms / 4 | 79 ms / 0 |
| en21_0 | 897 ms / 9 | 117 ms / 1 |
| l233_10 | 782 ms / 7 | 126 ms / 1 |

连续抢说有丢句首的风险。这 3 次受控测试只量化解码期间的窗口，无法估算真实用户丢句率。没有改动半双工门控、排队或打断策略。

## 字幕验收

使用发布版 HTML、真实播放器和仓库现有 MP4，在隔离 Chrome 里发送测试 `reply_delta` 与 `segment`，未为截图生成新视频。字幕取正在播放的 `segment.text`。同一段的 `reply_delta` 在服务端先发，若直接绑定它，预取时会提前显示下一段。现在随 `clip_start` 更新，结束、打断、切轮或挂断时清空。长句按媒体时间每次显示至多两行，未做逐字对齐。

| [竖屏 390 × 844](caption-portrait.jpg) | [下一段两行](caption-next.jpg) |
|---|---|
| ![第一段](caption-portrait.jpg) | ![下一段](caption-next.jpg) |

![横屏 844 × 390](caption-landscape.jpg)

[设置中关闭](caption-setting-off.jpg) · [同一段继续播放，字幕已隐藏](caption-off.jpg) · [界面回归](ui.txt)

已检查字幕底边高于输入框和通话控件，页面无横向或纵向滚动。还检查了预取、长句翻页、开关即时生效、刷新保留、恢复显示、待机与停止。使用浏览器模拟手机尺寸，未在实体手机上验证。

## 接入与回退

- 旧麦克风固定调用台词校验的 SenseVoice，起说只留 4 块。[voice.py](../../app/voice.py) 保留重采样和异步锁，注入[独立识别器](../../app/mic_asr.py)。`H3_ASR_MIC=qwen3` 是默认值。Web 启动时预热，加载超过 10 秒、单次解码超过 4 秒、进程退出或报错时，当前句和后续请求使用原有 SenseVoice，重启 Web 后再尝试 Qwen3。实测缺目录、缺权重、强制加载和解码超时、子进程退出均可回落。[单元与语音控制测试](unit.txt)
- [audio_input.py](../../app/audio_input.py) 默认保留含触发块的 8 块原音，起说连续两块 ≥ 0.60，收尾连续八块 < 0.35。只对检测支路做原有归一化，ASR 不叠加服务端降噪。仓库原先收尾 800 ms，发布版原先 500 ms。线上收尾判定增加了 300 ms，前置缓存本身无需额外等待。台词校验 `native_asr.py` 两处均未改，仓库原值 `zh`，发布版原值 `auto`。
- [设置与字幕节点](../../ui/v2/overlay.html)、[样式](../../ui/v2/call.css)、[显示与持久化](../../ui/v2/call.js)、[播放器事件接入](../../ui/v2/client.patch) 只进入 v2。[构建脚本](../../scripts/build_ui_v2.py) 的 `--mic-asr` 保留发布版已有听写和会话回收逻辑。两个入口共享麦克风后端，v1 首页、客户端脚本、播放器及收音模块字节不变。
- 模型 `csukuangfj2/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25` 复用 `C:\H3lab_asr\q06`，六个文件通过[原清单](../asr-bench-20261217/hashes.csv)的 SHA-256。仓库与发布版的 `runtime/asr-qwen3` 均为目录联接，`runtime/` 已忽略。可用 `H3_ASR_QWEN_DIR` 指定模型目录。D 盘没有复制权重。
- [部署记录](deploy.txt) 中两次 `active_sessions=0`，只重启 Web。测试通话按原有生命周期唤醒并释放 Tela。通话后复核 `runtime/engine.json`、`state/` 三个文件、台词校验及 v1 文件哈希均未变。[上线后回退预检](rollback-check.txt) 已通过。

仅切回识别器时，在启动 Web 的进程环境中设置 `H3_ASR_MIC=sensevoice`，空闲时重启 Web，保留字幕及 800 ms 切分。完整撤回使用下列命令，保留 `C:\H3lab_asr\integration-20261217\bundle`。脚本核对状态和文件版本，恢复旧页面、旧麦克风与旧 VAD，移除新识别模块，保留 C 盘模型和闲置联接。

```powershell
pwsh -File .\scripts\deploy_mic_captions.ps1 -Rollback -CheckOnly
pwsh -File .\scripts\deploy_mic_captions.ps1 -Rollback
```

在仓库根目录复测，不会向线上会话发送语音。重复回放时可改 `$env:H3_ASR_MIC` 对比同一组切分。

```powershell
.venv\Scripts\python.exe -B -m unittest scripts.test_mic_asr scripts.test_voice_control
.venv\Scripts\python.exe -B scripts\test_ui_v2.py
.venv\Scripts\python.exe -B scripts\test_ui_v2_dictation.py
$env:H3_ASR_MIC = 'qwen3'
.venv\Scripts\python.exe -B scripts\test_mic_asr_replay.py "$env:TEMP\mic-replay.json"
C:\H3lab_asr\.venv\Scripts\python.exe -B scripts\test_mic_asr_replay.py --score "$env:TEMP\mic-replay.json"
```
