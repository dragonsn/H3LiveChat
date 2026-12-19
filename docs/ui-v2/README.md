# H3LiveChat 通话界面 v2

2026-12-17 22:12（上海）已上线 [Qwen3 麦克风识别与对白字幕](../asr-mic-v2-20261217/README.md)。最新截图、评测和本次更新的回退命令见该记录。下方保留 19:47 版的验收与部署说明。

2026-12-17 19:47（上海）已在 `latent-20261214-live` 上线[麦克风开关与听写回显](mic-deploy.txt)。此前 18:08 [首次部署](deploy.txt)，18:14 [将聊天历史移入设置](history-deploy.txt)。两个入口共享原会话、播放器和引擎。

| 版本 | 8870 本机入口 | 飞书或手机浏览器 |
| --- | --- | --- |
| v1 | [原首页](http://127.0.0.1:8870/) | [原首页](https://192.0.2.1:8444/) |
| v2 | [全屏通话](http://127.0.0.1:8870/v2/) | [全屏通话](https://192.0.2.1:8444/v2/) |

本机两个入口均返回 HTTP 200。外网使用[原手册](../user-manual.md)里的地址，未登录时两条路径均返回 302 和登录表单。如果登录后落到首页，再打开一次 v2 链接。未在飞书真机上登录测试。

## 操作与画面

- 默认关麦。直接输入文字即可对话，不会申请录音权限。点带斜线的麦克风开始收音，开启时图标变绿。
- 开麦期间输入框只显示听写，无法聚焦或键入，发送键换成波形图标。中间结果可能随说话内容修正。最终结果由原语音链路提交一次，在输入框显示最多 4 秒。开始下一句会提前清空。
- 再点麦克风或挂断就会释放录音设备、清空听写并恢复打字。开麦前有未发送的文字草稿时会恢复草稿。红色电话挂断，圆箭头立即重绘，朗读时出现停止键。
- 当前播放的对白默认显示在输入框上方，在右上角齿轮里关闭「对白字幕」后，浏览器会记住选择。展开[聊天历史](history.jpg)可查看最近两轮对话，最新一轮在上。只有抽屉内部可以滚动。
- 语言、生成选项、启动参数、即时与导演提示词、通话录制等均沿用 v1 控件。
- 在「引擎启动参数」里选择横向预设（例如 640 × 384）或填写宽高，布局随选择切换。沿用 v1 的保存规则，实际渲染尺寸要点「应用并重启」才生效。恢复竖屏同理。
- 横向布局把输入框和通话按钮分置底部两侧，不强制旋转设备。播放器始终等比居中，比例不合时保留黑边。开场库存视频为 512 × 320，不会覆盖竖屏引擎布局。实际生成的视频按解码尺寸调整布局。

### 验收截图

下图来自本机隔离 Chrome，复用仓库已有视频。键盘图的灰色区域表示模拟的 344 px 软键盘，未使用物理手机。

| [关麦纯文字](text-only.jpg) | [听写中](interim-portrait.jpg) | [最终句子](dictation-portrait.jpg) |
| --- | --- | --- |
| ![直接打字](text-only.jpg) | ![中间结果](interim-portrait.jpg) | ![最终结果](dictation-portrait.jpg) |

| [设置入口 360 × 800](menu.jpg) | [生成选项](settings.jpg) | [引擎参数](engine.jpg) |
| --- | --- | --- |
| ![设置菜单](menu.jpg) | ![生成选项](settings.jpg) | ![分辨率与引擎选项](engine.jpg) |

![横屏听写 844 × 390](interim-landscape.jpg)

[横屏最终句子](dictation-landscape.jpg) · [横屏关麦](landscape.jpg) · [键盘模拟](keyboard.jpg) · [重绘反馈](microphone.jpg) · [桌面 1366 × 768](desktop.jpg)

## 文件与验证

### 本次修改

- [call.css](../../ui/v2/call.css)、[call.js](../../ui/v2/call.js) 和 [microphone.js](../../ui/v2/microphone.js) 负责麦克风外观、听写回显、输入锁和草稿恢复。[构建脚本](../../scripts/build_ui_v2.py) 只对 v1 文件的临时副本应用 [client.patch](../../ui/v2/client.patch)，将独立的通话模块内嵌到 v2 页面。
- 线上只替换了 `static/v2.html` 和 `app/voice.py`。[voice.patch](../../ui/v2/voice.patch) 为原语音 WebSocket 增加 v2 主动请求的 `?dictation=1`。原链路只在说完后发文字。v2 复用原 VAD 缓冲区和 SenseVoice，在连续讲话期间约每 700 毫秒尝试预览一次。识别器繁忙时跳过，中间结果不提交、不写历史。短句可能直接返回最终结果。v1 不请求预览。
- [部署脚本](../../scripts/deploy_ui_v2.ps1) 新增 `-Microphone` 选项，保留现有路由与首次部署的备份。[部署日志](mic-deploy.txt) 记录了两次 `active_sessions=0`、Tela 休眠，仅重启 8870 Web。v1 首页、客户端、播放器、收音模块、路由、`runtime/engine.json` 及 `state/` 下 3 个文件的 SHA-256 前后一致。渲染尺寸保持 384 × 640。

### 验收记录

- [听写回归](asr.txt) 和[断线补测](reconnect.txt) 使用 Chrome 的文件模拟麦克风、实际 AudioWorklet、WebSocket、Silero VAD 和本地 SenseVoice。隔离服务用模拟会话接收消息，未触发线上 GPU 生成。横竖屏均识别出「招招手换个衣服」，每次只提交一条。触屏点击、键盘输入、强制提交均无法将听写作为文字重复发送。拒绝权限、授权途中取消、说话时关麦、断线重连、挂断后打字均通过。v1 仍保留原加入按钮和可编辑输入框，只收到最终结果。
- [界面回归](qa.txt) 覆盖 360 × 800、390 × 844、800 × 360、844 × 390、1366 × 768，验证无页面滚动、解码切换横竖、两种软键盘模拟、设置、历史、默认值、语言、提示词、停止、重绘、录制与挂断。可在仓库根目录用以下命令复测，需保留本机已有的视频和语音样本。

```powershell
.venv\Scripts\python.exe -B scripts\test_ui_v2_dictation.py
.venv\Scripts\python.exe -B scripts\test_ui_v2.py
```

- [144 项离线回归](regression.txt)、v1 [生成选项](test_generation_options.txt)、[统一设置](test_unified_settings.txt)、[多语言](test_multilang_ui.txt) 通过。旧版 [test_loudness_route.py 原样运行](test_loudness_route.txt) 等待上线超时，模拟会话只提供 id、revision、drained。在临时副本补齐 preset、attachment、turns、cursor、prompt、language 后，[音频回归通过](v1-audio.txt)。仓库原测试未改动。
- [部署后 Chrome 检查](mic-http-smoke.txt) 从 8870 读取两个入口、脚本、引擎参数与视频，拦截了会话请求和事件流。v2 比 v1 只少了加入按钮，多了齿轮和关闭键。纯文字发送、页面无滚动通过，无浏览器错误。未在实体手机上测麦克风权限和系统键盘。

## 回退

直接打开根路径即可使用 v1。要撤回本次麦克风更新，保留 `C:\H3lab048\ui-v2-mic-20261217\bundle`，在仓库根目录用 PowerShell 7 运行以下命令。脚本已在副本上演练安装与撤回，[线上回退预检](mic-rollback-check.txt) 通过。执行回退会核对哈希、进程归属和空闲状态，恢复 18:14 的 v2 页面和原语音模块，仅重启 8870 Web。

```powershell
pwsh -File .\scripts\deploy_ui_v2.ps1 -Microphone -Rollback -CheckOnly
pwsh -File .\scripts\deploy_ui_v2.ps1 -Microphone -Rollback
```
