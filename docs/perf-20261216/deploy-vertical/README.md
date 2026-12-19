# 8870 三项性能优化与分辨率预设上线记录

2026-12-16 18:29:05（上海时间）完成切换。服务目录为 `releases/latent-20261214-live`。18:28:49、18:28:55 两次确认 0 会话、无已建立的 Web 连接、Tela 休眠。通过 WMI 独立启动隐藏的 Web 进程，监听 PID 从 54084 变为 94712。[切换日志](deploy.txt) · [切换前](before.json) · [引擎就绪](warm.json) · [生成后](after-render.json) · [挂断后](after.json)

**挂断后健康检查通过，384×640，active_sessions=0，LLM 正常，ASR 无错误，Tela 恢复按需休眠。** 休眠时 `tela.sleeping=true`、`tela.ok=false`，实测预热和渲染时均为 `tela.ok=true`。

## 发布内容与配置

- 应用 [Web 补丁](../../../patches/perf-top5-vertical.patch)，逐文件校验 5 个 Python 文件。原生使用隔离实验 `%TEMP%\h3-916-1216\probe\tela.exe`，已核对构建日志、4 个补丁源文件和 3 个依赖 DLL。原生源码顺序为 Anchor → top5 测点（[私有 Tela 补丁 `perf-top5-native.patch`](../../../patches/README.md)） → 提前交接（[私有 Tela 补丁 `perf-top5-vertical-native.patch`](../../../patches/README.md)）。沿用 `bin/tela-live7-anchor.exe` 文件名，兼容现有启动与进程归属检查。新 EXE 的 SHA-256 为 `c9f9ee80ce04226e8cad3cbfcca97a9ed5629388e167123d411604991f83e6d9`。[8 个文件的前后哈希](files.json)
- [启动和页面补丁](../../../patches/perf-vertical-live.patch) 在 Start-Web.ps1 启用 `H3_EARLY_TAIL=1`、`H3_BINARY_CANVAS=1`、`H3_NVML=1`。三项通过环境变量控制，Web 与 Tela 进程均已核验。提前交接通过请求头启用，二进制上传和驱动查询由 Web 处理。[实际命令行和环境](process.json) · [Web 日志](web.txt) · [原生日志摘录](native.txt)
- 新增 320×576、384×672、416×704、416×736、448×800。保留 320×512、352×544、384×640、448×640、512×640 和自定义。读取 [8870 返回的选项](sizes.json)，另在 [离线 Chrome](settings.txt) 逐个触发保存并拦截请求。初始选中 384×640，无自动写入。选择预设或自定义只提交宽高。
- [原始 SHA-256](protected.json) 在切换、生成、挂断和回滚预检后保持一致。没有写入 `runtime/engine.json` 或 `state/current.json`。保留 turbo 1.0、MysticXXX 0.7、INT4 解码、4 步、Spark on / 4096 / 0.2 / 0.2、Anchor 强度 0.25 且开关关闭。保留原本的对白 3 步和 `debug.spark=off` 覆盖，待机实际为 4 步、Spark on。未修改 fps16 实验、帧率、采样器、提示词或其他默认值。

## 384×640 真实生成

[实测脚本](smoke.py) 使用已有虚构成年主持人 Lin 的同尺寸起始尾张量和后处理状态，单独建立可恢复的测试会话。通过 8870 的 resume、messages、segments、played、idle/next 和挂断接口跑一次中文逐字对白与两段待机。使用真实导演、8766 原生引擎、GPU Guard 与发布链。只对本次测试会话挂断。[运行记录](smoke.txt) · [逐段数据](actual.json) · [解码及连续性校验](audit.py)

| 项目 | 实测 |
|---|---|
| 对白 | 6 段均为 141 帧渲染，发布 119 帧，24 fps，H.264 + AAC，音频均非空 |
| 相邻发布间隔 | 5.038、4.995、5.391、4.761、5.016 秒，p50 **5.016 秒** |
| 提前交接 | 前 5 段均观察到 encoding，尾张量在原生 I/O 开始后 14.05–17.90 ms 可交接。下一任务进入 in_progress 比前一段写片等待结束早 238–276 ms。末段正常等写完 |
| 二进制 canvas | 6/6 对白请求为 binary_canvas，核对每段父摘要。静默走原 JSON 路径 |
| NVML | Web 已加载 nvml.dll，GPU Guard 连续更新。另核实[显存、利用率查询](nvml.txt)均返回数值，保留原有回退 |
| 待机 | 90→68 帧耗时 3.949 秒，107→85 帧耗时 3.945 秒。16 fps，两段均无音轨 |
| 连续性和发布 | 全部 8 段均从上一尾张量续接，7 格、跳过 22 帧，形状 24×7×40×24。后处理帧计数 124→991，0 切镜、0 回退。每个 HTTP 媒体响应与发布文件逐字节一致，逐帧解码通过 |

6 次对白原生任务均 completed，无重试、生成错误、发布错误或诊断异常。ASR 逐字匹配 5/6，第 2 段“晨雾”识别成同音的“尘雾”。后几段有亮度保护触发，状态计数连续。两次先行检查在发出对白前结束，分别因取证脚本选错 Python 环境和误选 Web 子进程，均已挂断。改用含 psutil 的解释器和实际监听 PID 后完成全链路。

**性能口径** 取同一轮相邻 `segment_ready_at` 之差，5 个间隔中 4 个超过 119/24 ≈ 4.958 秒可播时长，不能保证无缓冲。未计手机传输和播放。原[隔离实验](../vertical-916.md)的 372 ms/段来自 384×672、INT8、4 步、无后台每秒监控的配对中位数。单项分别为 257、62、43 ms。本次未在生产反复切换开关做 A/B。复核[原实验 24 对 RGB/PCM 摘要](../vertical/before-ffmpeg.csv)全部一致，范围限于该批编码前样本。

## 回归与回滚

三开关启用，在正式补丁构成的临时副本上通过 [118 项回归](regress.txt)，覆盖角色身份与切换、语言、相机、沉默、唱歌、变形、长对白、后处理、Anchor 等。另有 [22 项专项测试](test_vertical.txt)，含继承重跑，覆盖写片失败、取消、跨镜头、二进制、NVML 回退等。[挂断、播放器 revision 和重连](reconnect.txt)均通过。

在仓库根目录用 PowerShell 7 执行。第一条只检查，第二条执行回滚。

```powershell
pwsh -NoProfile -File .\scripts\deploy_perf_vertical.ps1 -Rollback -CheckOnly
pwsh -NoProfile -File .\scripts\deploy_perf_vertical.ps1 -Rollback
```

[部署与回滚脚本](../../../scripts/deploy_perf_vertical.ps1) 使用本机 `runtime\perf-vertical-20261216-1825\before` 和 `after` 两套完整副本，请保留这两个目录和 files.json。脚本要求 8870 空闲、无已建立连接、8766 已休眠，校验归属和哈希，切回 8 个文件并独立重启 Web。不会回写用户配置或会话状态。回滚后如需重新上线，去掉 `-Rollback`。已完成[线上只读预检](rollback-check.txt)和[临时副本实际回滚与重放校验](rollback-roundtrip.txt)，线上保持新版本。
