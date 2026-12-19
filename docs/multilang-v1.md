# 通话中切换普通话、英语和四川话

在 [本机通话页](http://127.0.0.1:8870/) 说出或输入 **说英文**，接着试 **用四川话说，邀我和你一起聊天**。也可以用页顶的语言菜单。选择菜单会提交一条切换指令，角色会以当前身份回应。语音输入需先加入通话并允许使用麦克风。

**[20 秒带声对比](multilang/compare.mp4)** · [完整语音通话 38 秒](multilang/voice.webm) · [完整文字通话 43 秒](multilang/typed.webm)

| 目标 | 可直接说或输入 | 界面 | 交给 H3 的对白 |
|---|---|---|---|
| 普通话 | 说中文、换回普通话、Switch back to Mandarin | 中文 | `<d>[Chinese] 我的魔法能点亮整片天空。</d>` |
| 英语 | 说英文、请用英语回答、Switch to English、Speak English | 英文 | `<d>[English] My magic can light up the whole sky.</d>` |
| 四川话 | 用四川话说、切换到中文四川话、讲川话、Switch to Sichuanese | 中文 | `<d>[Chinese] 我的魔法巴适得板噻。</d>`，附成都口音、声调与节奏描述 |

## 如何使用

- 新通话默认中文。未明确指定时，纯英文输入跟随英语，含汉字的普通中英混合输入优先中文。明确切换后，这通电话一直沿用选定语言，直到再次切换。比如先说“说英文”，再用中文问“你会什么魔法？”，角色仍用英文回答。语言跟随会话恢复，挂断后新通话重置。
- 把切换指令放在开头，后续要求用逗号隔开，或用英文 and 连接。例如“说英文，用十秒钟讲讲你的翅膀”或 “Switch to Mandarin and wave once”。仅切换语言时保留角色、外观、场景和当前动作。正在保持沉默的角色不会因切换而开口，另说“可以说话了”或 “resume speaking”。
- 导演按当前主角的身份和场景用第一人称回应。普通对白、长回复的每段、原创歌词都会得到目标语言指令。指定原词或明确复述时优先保留原话。界面文案、按钮、阶段提示和无障碍标签跟随切换，用户输入、历史记录和已有即时提示词不会被翻译。
- 四川话使用中文标签，H3 额外收到 `the Sichuan dialect of Chinese with a distinct native Chengdu accent, local Sichuanese tones, pronunciation and lilting conversational rhythm`。导演另有方言用词要求，例如“摆龙门阵”“安逸”“巴适得板”，并按语境使用语气词。长回复的发音说明也随之改变。

| 意图 | 中文或四川话示例 | 英文示例 |
|---|---|---|
| 停止播放 | 停止朗读、停止播放 | stop reading、stop playback |
| 停止当前动作 | 停下来、停到起 | stop、stop moving |
| 继续或解除沉默 | 继续、接到说、可以说话了 | continue、go on、resume speaking |
| 沉默 | 保持沉默、莫出声 | stay silent、stop talking |
| 换角色 | 变成一位成年魔法师 | Change character to a friendly adult wizard named Rowan |
| 动作 | 招招手、点一下头、跳舞 | wave once、nod once、start dancing |
| 挂断本通电话 | 挂断、结束通话 | hang up、end the call |

“停止”及 “stop” 在没有持续动作时停止播放。挂断和停止播放由完整短命令触发，否定、复述和句中讨论不会按这一类快捷命令执行。动作、继续内容、换角色等由导演结合语境规划。**仍是半双工通话**，角色播放期间麦克风暂停，此时可按按钮或输入文字控制。任意位置的复合指令、重口音识别和自动辨别其他语种不在本次验证范围内。

## 录屏核对

角色是独立自测快照中的成年精灵。三次语音指令通过 Chrome 模拟麦克风、PCM、WebSocket、VAD 和现有 SenseVoice 送入同一通电话。只用 Windows 已装的 Huihui、Zira 制作测试输入。录屏保留角色的 H3 原声，没有混入模拟麦克风的指令声，实际识别文字显示在界面上。没有使用实体麦克风、摄像头或手机。

| 对比版起点 | 输入 | 界面和标签 | SenseVoice 对发布音轨的独立转写 |
|---|---|---|---|
| 0.55 秒 | 说普通话 | 发送、停止朗读、挂断 · Chinese | 我的魔法能点亮整片天空 |
| 5.52 秒 | switch to english | Send、Stop、Hang up · English | my magic can light up the whole sky |
| 10.50 秒 | 用四川话说 | 发送、停止朗读、挂断 · Chinese + 成都口音 | 我的魔法八十得班噻 |
| 15.43 秒 | 用四川话说，邀我和你一起聊天，只说一句。 | 中文 · Chinese + 成都口音 | 来嘛给我摆会龙门阵噻安逸得很 |

**口音限制。** 普通话和英语短句在忽略标点、大小写及空格后逐字匹配。两条四川话原词分别为“我的魔法巴适得板噻。”和“来嘛，跟我摆会儿龙门阵噻，安逸得很。”。转写能核对“龙门阵”“噻”“安逸得很”等说法，两句均未逐字匹配。当前环境没有可供直接听辨的音频回传，未做母语者听评。不能据转写认定成都口音地道，也不能区分全部同音字差异来自发音还是识别。口音由现有 H3 提示词引导，强弱和咬字可能波动。

[语音记录](multilang/voice.json)和[键盘记录](multilang/typed.json)逐段保留实际 UI、发送给 Tela 的完整提示词、原词、转写与媒体参数。语音版从 8.23、20.88、33.25 秒依次开始。键盘版从 8.40、21.04、26.00、37.87 秒开始。两段英文均为 `[English]`，均带有 `Calm measured English`，两段音轨转写均匹配。键盘版中文自我介绍的“住在”识别为“就在”。语音版挂断时 Windows 记录一次连接重置，浏览器无页面错误，两轮挂断均确认服务端会话已移除。

两份完整录屏使用真实 Chrome 页面与同一时段的播放器 Web Audio，保留轮间等待。用同步帧定位页面起点、发布片音频互相关定位音轨，完整录屏直接复制 Opus 音轨。[短版](multilang/compare.json)剪取前三段语音和末段文字通话，转为 MP4。四段音轨与发布片的波形相关系数为 0.965–0.999。录屏是含界面的 464×1192、25 fps。实际角色发布片均为 **320×512、24 fps**，普通对白 3 步，短句渲染 124 帧发布 100 帧，英文长答每段渲染 141 帧发布 119 帧。动作 4 步、7 步 latent 前缀、采样器、CRF 27、视频上限 480 kbps、音频 48 kbps 均沿用原配置。没有新增模型或角色配音链路。

## 实现与复测

[源代码补丁](../patches/multilang.patch)针对 8870 实际运行的 `releases/latent-20261214-live`，该目录由 Git 忽略。根目录旧版 app 不参与服务。语言状态随会话事件恢复，通过 HTTP、WebSocket 及 SSE 同步，保存在会话内，未加入全局画面快照。SenseVoice 从固定中文改为自动语言识别。英语分窗保留完整单词，字符上限按英语放宽，沿用原有语音时长预算。

- [12 条输入识别](multilang/inputs.json)、[13 条真实导演结果](multilang/director.json)、[44 项上线后回归](multilang/postdeploy-tests.txt)、[375 像素界面切换](multilang/ui-tests.txt)、[麦克风和播放器回归](multilang/mic-tests.txt)。
- 2026-12-15 19:25 上线。[两次空闲检查](multilang/deployment.txt)均为零会话、零已建立连接、Tela 休眠，采用独立隐藏启动器只重启 Web。[启动器退出后健康检查](multilang/health.json)通过。正式 `state/current.json` 上线前后哈希一致，历史 runtime 保留。自测在 18873 写独立的 `state/selftest.json`。使用 8766 时仅向 8870 建立不发消息的临时会话以唤醒引擎，其他会话接入则退出自测。
- 录屏之后补充了无标点复合指令匹配、英文菜单选项和调试状态文案。最终代码已复跑导演、UI 和离线回归。[13 个文件摘要](multilang/files.json)及[补丁往返验证](multilang/roundtrip.txt)可供核查。

在仓库根目录运行。带 `--live` 的测试会调用已配置的导演，除 `--director` 外还会使用 GPU，输出到新的 `qa-records/multilang` 子目录。语音测试需要系统自带的两种测试音色，完整录屏需要 Playwright 配套的 FFmpeg。

```powershell
$py = '.venv/Scripts/python.exe'
& $py -B -m unittest -v scripts.test_multilang scripts.test_singing scripts.test_long_dialogue scripts.test_anchor_toggle scripts.test_tela_postprocess
& $py -B scripts/test_multilang_ui.py
& $py -B scripts/measure_multilang.py --live --director
$env:PLAYWRIGHT_BROWSERS_PATH = "$PWD\qa-records\multilang\browsers"
# 首次缺少录屏工具时执行
& $py -m playwright install ffmpeg
& $py -B scripts/measure_multilang.py --live --voice
& $py -B scripts/measure_multilang.py --live
```

把本次打印的 browser 目录和一个新 WebM 路径依次传给 [score_multilang.py](../scripts/score_multilang.py) 可导出完整录屏与核对 JSON。回滚用 `pwsh -NoProfile -File scripts/deploy_multilang.ps1 -Rollback`，附加 `-CheckOnly` 可只预检。[部署脚本](../scripts/deploy_multilang.ps1)会检查版本、补丁、文件摘要、Web 进程归属与空闲状态。
