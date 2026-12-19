# Anchor 漂移控制

2026-12-15 16:08 已上线 [8870](http://127.0.0.1:8870/)。[部署日志](anchor-toggle/deployment.txt)记录两次空闲复核和新 Web 进程。16:11 仅更新 HTML 的图标声明，未重启。

**默认关闭，初始强度 0.25。** 进入通话后展开底部「调试参数」，打开「Anchor 漂移控制」，按需填写 0 到 1 的强度（步进 0.01），点「应用」。看「当前开启 · 强度 0.25」确认服务端已接受。出现「待应用」时，下方仍显示实际值。「恢复关闭」一键关闭并重置为 0.25，无需再点应用，不改其他参数。已提交或已缓冲的画面不会重算。

| 关闭 | 开启 |
|---|---|
| ![关闭](anchor-toggle/off.png) | ![开启](anchor-toggle/on.png) |

仅当前会话有效，挂断后新通话默认关闭。设置与统计保存在 Web 会话内存里，不进浏览器本地存储、全局引擎设置或导演状态。实验功能可能改变脸型和动作，详见[此前 102 次递推对照](tela-postprocess/anchor.md)。首帧参考未启用，原有 Color Match 和渐进 H3 Soft 继续运行。

## 渲染路径

- 会话调试接口为 `GET /api/sessions/{sid}/debug` 和同路径 POST。只提交 `{"anchor":{"enabled":true,"strength":0.25}}` 保留其余参数。旧版后台推送不改 Anchor。强度越界、非数字或非布尔开关返回 422。
- 首次开启后，从本会话新生成的第一段对白建立参考。历史尾文件只留 7 步，不能代表整段，既不拿它代替首段也不补渲染。首段通过同一次请求的 `X-H3-Anchor: capture` 在尾文件元数据里带回 24 组均值与样本标准差。按实际父段传递，分支不混用。待机继承已有参考，切镜、重置或无对应参考时由新对白重建。临时关闭后沿同一链再开可复用原参考。
- 续接通过已有 canvas 元数据传入参考和强度。原生代码在 DiT 后、VAE 解码与导出尾部前校正视频。参考和当前段统计都排除前 7 个 latent 时间步。每通道的标准差比限制在 0.82 到 1.15，分母至少 1e−5。新增区第 1 到 10 步的权重从 0.1 倍线性递增到 1 倍设定强度，之后保持。冻结区、音频不参与变换。普通续接只提交一次渲染，校正后的同一张量用于解码和递推。
- 关闭时无 Anchor 请求头、canvas 字段或校正。未改 320×512、对白 24 fps、静默待机 16 fps、步数、采样器、CRF 27 或限码率 480k。逐段可看 `*.attempt0.h3.submitted.json` 中的 capture / apply、强度、作业 ID，以及引擎日志中的实际校正耗时。

## 交付和复测

[Web 补丁](../patches/anchor-web.patch) · [私有 Tela 补丁 `anchor-native.patch`](../patches/README.md) · [文件摘要](anchor-toggle/files.json) · [安全部署脚本](../scripts/deploy_anchor.ps1)

发布目录和本机编译目录受 Git 忽略。原生代码使用 `tools/live-7` 的独立副本 `tools/live-7-anchor`。将私有仓库的 `0cb92fe` 源码按 LF 导出到副本。假设私有仓库位于同级目录 `../tela`，从 H3LiveChat 根目录执行 `git -c core.autocrlf=false apply --check --no-index --directory=tools/live-7-anchor/native ../tela/patches/anchor-native.patch`。检查通过后去掉 `--check`，再执行副本的 `compile.cmd`。部署仅接受已核验的 exe 摘要，重编译生成不同摘要时需重新做对照。旧的 `tela-live7.exe` 保留。Web 与原生补丁已在临时副本完成正反向摘要校验。

在项目根目录 PowerShell 运行。完整回滚用 `pwsh -NoProfile -File scripts/deploy_anchor.ps1 -Rollback`，会回到安装前的 color-soft-v2。安装用同一脚本不带开关。脚本核对进程归属、文件、会话、连接和引擎，忙时退出。仅开关 Anchor 用上方按钮即可。

```powershell
$py = '.venv/Scripts/python.exe'
& $py -B -X utf8 scripts/test_anchor_toggle.py -v
& $py -B -X utf8 scripts/test_anchor_browser.py --panel
& $py -B -X utf8 scripts/test_tela_postprocess.py -v
& $py -B -X utf8 scripts/test_tela_publication.py -v
# 以下两项使用真实 GPU，请分开在空闲时运行
& $py -B -X utf8 scripts/test_anchor_native.py
& $py -B -X utf8 scripts/test_anchor_browser.py --live
```

## 验证记录

- Chrome 双会话隔离、0.37 自定义强度、非法输入、后台推送、恢复关闭均通过。3 项 Anchor 回归、11 项后处理和 3 项发布测试通过。
- 15:59 在独立端口 18973 用历史花房种子渲染。[首段、关闭续接与 0.25 续接](anchor-toggle/result.json)的尾张量与各自历史分支最大绝对误差均为 0。首次校正 0.321 ms。第四个作业遇到线上会话接入，测试程序已主动让出 GPU。
- 16:04 检查仍有会话，未重启。16:07:55、16:08:01 两次检查均为 0 会话、0 连接、引擎休眠。部署前后及两轮 Chrome 自测完成后正式 `state/current.json` SHA-256 均为 `EBD8664501B95641EE2882F6D38EBA2D8874FC55B29263F249364FCC635E1457`。较 15:54 初查有变化，发生在原服务的用户会话期间。没有回写该文件或清理历史 runtime。
- [离线逐值回放](anchor-toggle/archive.txt)使用[上线的 C++ 函数](../scripts/test_anchor_archive.cpp)处理历史实验的 100 份续段输入，验证两个场景各 5 条分支。历史区逐值不变，完整输出相对存档最大绝对误差为 0。此次回放不计为新增渲染。
- [自动化测试结果](anchor-toggle/tests.txt)。[隔离测试](../scripts/test_anchor_browser.py)沿用项目的无消息租约，8870 只申请与释放本次自测会话。Chrome 156 在 18873 连接相同代码的自测副本，8 个发布文件摘要与 8870 逐一匹配，写入独立 selftest 状态。实际使用正式 8766 的 `tela-live7-anchor.exe`、导演、ASR 和原发布流程。两轮均在同一浏览器会话先关后开，输入相同的二十秒故事要求，台词和种子由正常链路生成。
- 16:08 首测开关各 4 段，8/8 播完，零丢帧。控制台出现两条 404，单独复现了站点图标请求，添加内联空图标后复测无 404。[首次逐段记录](anchor-toggle/first-checks.json) · [抽帧](anchor-toggle/first-samples.jpg) · [引擎日志](anchor-toggle/first-native.txt)。

### 16:11–16:12 最终版 Chrome 实播

[浏览器记录](anchor-toggle/browser.json) · [逐段核验](anchor-toggle/checks.json) · [原生耗时](anchor-toggle/native.txt) · [首、中、尾帧](anchor-toggle/samples.jpg) · [核验脚本](../scripts/score_anchor_browser.py)

| 当前设置 | 播完 | 发布帧数 | 渲染提交 | 渲染中位 | 整段中位 | 采样丢帧 |
|---|---:|---:|---:|---:|---:|---:|
| 关闭 | 4/4 | 476 | 4 | 4.503 s | 4.812 s | 0 |
| 开启 0.25 | 4/4 | 476 | 4 | 4.206 s | 4.484 s | 0 |

8 个不同作业，均 141 帧渲染、跳过 22 帧、发布 119 帧，320×512、24 fps、3 步、H.264 和 AAC。每段仅一次提交和一次 render_attempt。第 1–4 段无 Anchor 参数，第 5 段 capture，第 6–8 段使用同一参考摘要，输入逐段匹配实际父尾摘要。3 次校正分别为 0.341、0.314、0.364 ms，待机也有 27 和 32 步的原生校正记录。开关两轮负载和生成内容不同，耗时不能证明加速。没有额外排队、重采样或额外渲染往返。

浏览器控制台、页面和播放器错误均为空。逐帧解码 952 帧，未见黑屏、冻结或破帧。抽帧中仍有眼部比例和背景变化，不能保证长链运动稳定。第 8 段第 101→102 帧（从 0 编号）缩略图帧差 0.0631，超过现有 0.06 告警阈值。[连续 6 帧](anchor-toggle/peak.jpg)可见背景快速移动，人物仍连续。原生片对应帧全图 RGB 平均绝对差为 0.0745，发布后为 0.0643，画面中央 x=100..219、y=110..449 为 0.0193，其余区域为 0.0792。此处在段内，不是续接边界。ASR 对关闭 2 段、开启 3 段报转写不完全匹配。逐字核对，除标点外均为「它 / 他」或「地 / 的」同音差异，未阻塞播放，未自动重试。

### 告警复核

16:19 等到线上空闲后在 18973 [重跑四个固定种子作业](anchor-toggle/fixed-seed.json)。首段、关闭续接、开启的第二和第三段尾张量与历史存档各自完全相同，校正输出已实际参与递推。

另将第 8 段的同一父张量、提示词、种子 1465037720、发布参数和父级后处理统计保持不变，只关闭本段 Anchor 重渲染。[两版对照](anchor-toggle/peak.json)在同一位置超过告警阈值，关闭 0.06315、开启 0.06314。[第 100–102 帧，上关下开](anchor-toggle/peak-pair.jpg)均能看到背景运动。该告警可在本段关闭时复现。此对照不排除更早的校正对父段构图的影响。16:20 回滚预检通过，未执行回滚，服务保持上线。

本机最终样本在 `qa-records/anchor-toggle/chrome-20261215-161111`。可用 `& $py -B -X utf8 scripts/score_anchor_browser.py qa-records/anchor-toggle/chrome-20261215-161111` 重算。
空闲时可运行 `& $py -B -X utf8 scripts/test_anchor_native.py --compare qa-records/anchor-toggle/chrome-20261215-161111` 复核告警。
