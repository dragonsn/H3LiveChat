# 通话中切换语言、方言和口音

在 [8870 通话页](http://127.0.0.1:8870/) 输入「说英文」，再说「你开始说四川话」。角色当轮就应讲四川话，菜单选中「四川话」，按钮回到「发送」「停止朗读」「挂断」。试日语时可说「日本語で話して」或「说日语」。新通话还可直接用「こんにちは」打招呼。

**[30 秒带声短版](multilang/director-v2/highlights.mp4)** · [六轮完整录屏](multilang/director-v2/final.webm) · [模拟麦克风](multilang/director-v2/microphone.webm) · [日英连续对白、粤语、韩语](multilang/director-v2/extended.webm)

## 怎么用

新通话从中文开始。自动跟随时，导演结合本轮语义选择语言。明确指定后会固定偏好，直到再次指定或要求自动跟随。比如用中文问「你会什么魔法？」时，已指定英语的角色继续说英文。希望只改界面，可以说「请只把界面换成英文，继续说日语」。中文方言总是用中文界面。菜单同样向导演提交自然语言请求。已有对白和即时提示词保留原文。

| 目标代码 | 示例 | 通常的界面 | H3 对白标记与发音提示 |
|---|---|---|---|
| `zh` | 换回普通话 | 中文 | `[Chinese]`，普通话 |
| `en` | Switch to English | 英文 | `[English]` |
| `ja` | 日本語で話して | 日文 | `[Japanese]`，东京口音和日语音高变化 |
| `sc` | 你开始说四川话 | 中文 | `[Chinese]`，成都口音、声调、节奏及方言词 |
| `yue` | 老友，转返广东话同我打个招呼啦 | 中文 | `[Chinese]`，广州粤语发音和口语词汇 |
| `dongbei` | 不如来点东北味儿，咱唠两句 | 中文 | `[Chinese]`，哈尔滨口音 |
| `en-GB` | How about a British accent from now on? | 英文 | `[English]`，英式发音和词汇 |
| `en-US` | Speak English with an American accent | 英文 | `[English]`，美式发音和词汇 |
| `ko` | 한국어로 말해 주세요 | 韩文 | `[Korean]`，首尔口音 |

| 意图 | 中文与方言 | 英文 | 日文 | 韩文 |
|---|---|---|---|---|
| 停止播放 | 停止朗读 | stop playback | 再生停止 | 재생 중지 |
| 停止动作 | 停到起 | stop moving | 動きを止めて | 동작을 멈춰 |
| 沉默 | 莫出声 | stay silent | 黙って | 조용히 해 |
| 继续或恢复讲话 | 接到说、繼續講 | resume speaking | また話して | 다시 말해 |
| 换角色 | 变成一位成年园丁 | Change into an adult gardener | 大人の庭師に変身して | 성인 정원사로 변신해 줘 |
| 动作 | 招招手 | wave once | 手を振って | 손을 흔들어 |
| 挂断 | 挂断、收線 | hang up | 通話を終了して、電話を切って | 통화 종료 |

通话仍为半双工，角色播放时可用按钮或文字。挂断、停止播放和没有持续动作时的简短停止指令保留整句快捷控制，避免等待导演。讨论、否定或引用这些词不会命中快捷控制。其他动作、沉默、继续、换角色与复合要求由导演处理。沉默时只切语言会继续沉默。逐字复述保留原话，完整的 `sing: “原词”` 等既有直唱命令沿用当前语言。

## 导演输出与执行

[增量补丁](../patches/multilang-director.patch) 对应实际运行目录 `releases/latent-20261214-live`，基线为 [上一版多语言补丁](../patches/multilang.patch)。根目录的旧版 app 不参与 8870 服务。DeepSeek 一次规划返回 `language`、`requested_seconds`、`shots`。以下为英文切四川话时的语言对象。

```json
{
  "language": {
    "switch_language": true,
    "target": "sc",
    "ui_language": "zh",
    "pinned": true,
    "switch_only": true
  }
}
```

- `switch_language` 决定是否改变口语，`target` 始终给出本轮最终的语言、方言或口音代码。`ui_language` 单独给出最终界面，可在口语不变时改界面。`pinned` 表示下轮是否仍固定此偏好。`switch_only` 表示该轮只有语言设置，执行时保留身份、场景、动作和沉默。
- `app/language.py` 的 `PROFILES` 提供有限的发音提示、标签、默认界面及用词。扩展同一语种的口音时增补配置和菜单选项。增加独立界面语言还需要翻译 `static/i18n.js`、补充即时控制及录音验证。
- `app/conversation.py` 在普通和定时计划里都要求语言字段。传给导演的是当前会话偏好、最近对话、场景和原始输入。缺字段、代码无效、禁止切换但目标不同、中文方言配非中文界面都会触发原有的一次结构修正。再次失败时保留原语言并提示重试，不根据关键词改判。所有镜头、续接段、原创歌词均使用同一决定，发音描述仅取自配置。
- 通过校验且本轮仍有效后，`app/server.py` 才提交决定并发出 `language` 事件。HTTP 和语音 WebSocket 确认可能早于导演返回，客户端按语言决定的版本同步 SSE 与快照。重连可恢复，挂断后新会话重置，语言不写入全局画面快照。
- 日语分窗按假名和汉字估时，避免拆开小假名、促音和长音符，优先在自然停顿处切开。时长仍是近似值，较长回复优先保留全文。画质、连续播放和合成链路保持原配置，使用原有 DeepSeek、H3 原生音视频和 SenseVoice 自动识别。

## 2026-12-15 实测

同一个 Chrome 页面、同一个自测会话连续输入六轮。下表取 [最终录屏](multilang/director-v2/final.webm)，每轮都只调用了一次导演。短版保留每轮五秒，画面和音频均来自该录屏。[短版语种核验](multilang/director-v2/recording-asr.json)从 MP4 解码音轨，每五秒送入现有 SenseVoice 的自动模式，不传预期语种。

| 短版起点 | 输入 | 角色台词 | 界面 | 音轨识别 |
|---|---|---|---|---|
| 0 秒 | こんにちは | こんにちは！今日もいいお天気だね。 | 日文 | `ja` |
| 5 秒 | 说英文 | The sky here is always bright and blue. | 英文 | `en` |
| 10 秒 | 你开始说四川话 | 要得噻，今天这个天巴适得板。 | 中文 | `zh` |
| 15 秒 | 日本語で話して | この空、今日もきれいだね。 | 日文 | `ja` |
| 20 秒 | 换回普通话 | 好嘞，咱就好好说普通话。 | 中文 | `zh` |
| 25 秒 | 说日语 | この空、今日もきれいだね。 | 日文 | `ja` |

三轮日语的菜单均为「日本語」，按钮为「送信」「再生停止」「通話終了」。[发布片记录](multilang/director-v2/final.json)保留导演决定、实际页面文字、H3 提示词、音轨识别和视频参数。三轮均带 `<d>[Japanese]`。短版后两轮日语的「きれい」被转写为「綺麗」。最后一轮在原始发布片转写时多了一个「ね」。中文普通话和四川话均识别为中文，但部分字词转写有误，如「巴适」识别成「八十」，末轮普通话的「说普通话」也没有正确转写。[首轮完整录屏](multilang/director-v2/japanese.webm)的普通话则逐字匹配，见[首轮记录](multilang/director-v2/japanese.json)。识别结果可以验证语种，不能据此断定每个音节准确或口音地道。

- [语音输入记录](multilang/director-v2/microphone.json)通过 Chrome 模拟麦克风、PCM、WebSocket、VAD 和 SenseVoice 实测「こんにちは → Switch to English → 用四川话说 → 说日语」。日语问候取自首轮录屏开头的 H3 原声，中文和英语测试输入用系统已装的 Huihui、Zira。录屏只收角色音轨，输入显示在识别栏。没有测试实体麦克风。
- [连续对白记录](multilang/director-v2/extended.json)中日语故事两段均为 `ja`，之后粤语为 `yue`、韩语为 `ko`，英文故事两段均为 `en`。两段日语分别从 8.86 秒和 13.81 秒开始。首次测试中日语十秒请求被拆成三段，按假名估时后复测为两段。东北话及英美口音做了导演、菜单及提示词测试，未做音轨或母语者听评。
- [36 轮真实导演测试](multilang/director-v2/director.json)覆盖九个目标、否定和引用、只改界面、保持偏好、带动作或换角色、沉默和恢复讲话。36 轮语种、界面与动作模式均符合预期。35 轮一次返回，自动从日语切到英语的 “How are you?” 触发了一次结构修正。
- 录屏视口为 464×1192，角色发布片为 320×512、24 fps。普通对白保持 3 步，短答渲染 124 帧发布 100 帧，连续故事每段渲染 141 帧发布 119 帧。7 步 latent 前缀、采样器、码率及后处理未调整。[短版对齐记录](multilang/director-v2/highlights.json)核对了每段播放器音轨和剪辑音轨的波形。

## 上线与复测

[部署记录](multilang/director-v2/deployment.txt)显示 22:31 两次检查均为 0 个活跃会话、0 个连接、Tela 休眠，仅重启 8870 Web。独立启动器退出后再次验证[健康状态](multilang/director-v2/health.json)和静态资源。正式 `state/current.json` 上线前后 SHA-256 相同，未清理历史 runtime。全部对话实测使用 18873 的独立副本和 `state/selftest.json`。仅在正式服务空闲时向 8870 建立不发消息的临时会话唤醒 8766，有其他会话接入时中止自测。

[51 项功能回归](multilang/director-v2/tests.txt) · [13 项分窗和媒体测试](multilang/director-v2/network.txt) · [375 像素浏览器测试](multilang/director-v2/ui.txt) · [麦克风和播放器测试](multilang/director-v2/mic-tests.txt) · [文件哈希](multilang/director-v2/files.json) · [补丁往返检查](multilang/director-v2/roundtrip.txt)

在仓库根目录运行。带 `--live` 的测试调用已配置的导演，除 `--director` 外还会使用 GPU。录屏依赖 Chrome、Playwright 的 FFmpeg 和系统 FFmpeg。测试输出在 `qa-records/director-lang` 的新目录内。

```powershell
$py = '.venv/Scripts/python.exe'
& $py -B -m unittest -v scripts.test_multilang scripts.test_singing scripts.test_long_dialogue scripts.test_anchor_toggle scripts.test_tela_postprocess
& $py -B scripts/test_stutter_network.py
& $py -B scripts/test_multilang_ui.py
& $py -B scripts/test_loudness_route.py
& $py -B scripts/measure_multilang.py --live --director
$env:PLAYWRIGHT_BROWSERS_PATH = "$PWD\qa-records\multilang\browsers"
& $py -B scripts/measure_multilang.py --live --japanese
& $py -B scripts/measure_multilang.py --live --japanese-voice
& $py -B scripts/measure_multilang.py --live --extended
```

将自测打印的 browser 目录和新的 WebM 输出路径依次传给 [score_multilang.py](../scripts/score_multilang.py)，即可合并视口与原声，导出逐段 JSON。对每轮只有一段短答的录屏，可再用 `--highlights 完整录屏.webm 短版.mp4` 裁去等待时间。

[部署脚本](../scripts/deploy_multilang.ps1)默认应用本次增量，`-CheckOnly` 只预检，`-Rollback` 回到上一版。仅在需要操作更早的[旧版多语言补丁](multilang-v1.md)时加 `-Legacy`。脚本先校验补丁、文件、进程归属和空闲状态。

