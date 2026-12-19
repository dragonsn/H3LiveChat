# 8870 双历史重锚上线与回滚

2026-12-17 15:09（上海）在 [8870 通话页](http://127.0.0.1:8870/) 上线。实际目录为 `D:\GITHUB\H3LiveChat\releases\latent-20261214-live`。部署前 15:09:00 和 15:09:06 两次确认 `active_sessions=0`、Tela 休眠、无占用连接。[切换记录](deploy.txt) · [挂断后健康状态](post-health.json) · [启动路径检查](startup-check.txt)

## 怎么测

刷新网页。通话文字下方的「停止朗读」和「挂断」之间有 [立即重绘](redrawn.png)，英文界面显示 Redraw now。等同一镜头有几段画面后点击一次，按钮变为「已排队」。当前已播放的画面保持不变，浏览器丢弃旧待机预取。下一段尚未开始生成的有效续接使用双历史，成功发布才消耗请求，年龄重置为 1。连续点击合并，预取取消不会消耗请求，挂断不会把排队中的点击带到重连后。

- 线上两个启动入口 `Start-Web.ps1` 和 `scripts/live-latent.ps1` 在 latent 模式默认使用 `H3_PREFIX_REFRESH=pulse`、`H3_SPLIT_HISTORY=1` 和 `bin/tela-live7-split.exe`。Web 冷启动、唤醒和引擎重启均使用该路径。没有启用实验用 lens，也没有添加生成选项。
- 自动和手动都限于 384×640、7 格、4 或 8 步、全噪声 latent 窗口。原生再次校验形状、冻结区与起始 sigma。自动还要求内置单人角色的初始场景字段完全匹配、同一镜头、无运镜、动作、过场或演唱。动态访客、自定义布景、世界、多人或人数不明确等只保留手动能力。按导演数据判断，无人脸计数或首帧质量检测。
- 开场段年龄为 1。父段年龄 ≥4 且高通 RMS 比值 ≥1.075、与开场的 RMS 距离 ≥0.46 时在下一段触发，父段年龄到 8 时必触发。真正切镜重新取根，绕过自动条件的分支保持手动模式直到新开场。只在已验证的父路径或预取字节上传递谱系。每会话最多 512 个索引，冷重连读取私有目录中最近已提交的对白分支。
- 开场本身没有双历史。无根、旧版会话缺少映射或切镜时，必须先建立本镜头的根，手动请求等到下一次可以续接才执行。若根就等于上一段，两个输入相同，画面修正可能不明显。损坏的根不会拿全局其他片段代替。已开始推理的对白不会被中断。

## 一键回滚

在仓库根目录、所有通话挂断且 8766 休眠后，用 PowerShell 7 执行以下命令。

```powershell
pwsh -NoProfile -File .\scripts\deploy_reanchor.ps1 -Rollback
```

[脚本](../../../scripts/deploy_reanchor.ps1) 使用 [文件清单](files.json) 核验线上、备份、候选文件，检查 8870 归属、会话和连接，恢复 9 个原文件，移除本次新增的 refresh.py 和 split 可执行文件，独立重启 Web。旧版 `tela-live7-anchor.exe` 一直原位保留。忙碌或文件哈希不符时脚本停止，不强制挂断。可先加 `-CheckOnly`。回滚后可用同一命令去掉 `-Rollback` 重新上线。两种操作都不写引擎配置、全局状态和历史媒体，已生成片段会保留原来的画面影响。

请保留本机 `C:\H3lab048\reanchor-live-20261217\backup` 和 `C:\H3lab048\reanchor-live-20261217\stage`，前者含原始应用、前端、启动脚本、旧 Tela 及两份配置快照，后者含发布文件。重链工作目录为相邻的 `native`。D 盘上线后约余 1.6 GiB。[副本双向演练](rollback-rehearsal.txt) 和 [线上只读回滚检查](rollback-check.txt) 已通过，线上未实际撤回。

## 真实结果

[浏览器日志](smoke.txt) · [触发事件](events.jsonl) · [原生记录](tela-e1cfce572b89.txt) · [连续三段视频](online.mp4) · [抽帧](frames.png) · [帧数校验](ffprobe.json)

15:09:25 用 Chrome 打开 8870，测试会话 `e1cfce572b89` 以实验 V 组虚构主持人的画面为开场。未调用外部导演。8766 进程 27100 实际运行 split 文件。15:09:52.438 点击后原预取取消返回 200。15:09:57.775 第 3 段触发一次，任务 `vid_00000437_d68598cb`，原生 `split_in t=32 ms=1.4427`、`split_out ms=0.0613`。第 4 段正常接续。15:10:03 页面挂断，未完成的后一段取消成功，15:10:06 引擎释放。浏览器无 JS 错误。[任务及父子关系](online.json) · [取消与释放](lifecycle.jsonl)

| 待机段 | 输入年龄 | 重锚格数 | 生成及发布耗时 |
|---|---:|---:|---:|
| 2 | 1 | 0 | 4.43 s |
| 3 | 2 | 7 | 4.25 s |
| 4 | 1 | 0 | 4.21 s |

视频直接拼接 3 个已发布的静音片段，共 255 帧，16 fps，约 15.94 秒。中间一段从约 5.31 秒开始。画面有模型生成的乱码字幕和口型运动。此次确认实际出片、接续和触发，不据此推断长时画质改善幅度。

在发布树的 `runtime/<会话 ID>/events.jsonl` 中查 `event=reanchor`。时间 `at` 为 Unix 秒，`count` 为该会话累计成功次数，`segment_index` 为对白序号或当前待机链段号，`source`、`clip`、`mode`、`job` 和 `age` 可核对来源、输出、自动或手动、任务及计龄。原生实际执行另查 `runtime/tela-current.log` 中成对的 `split_in` 和 `split_out`，未发布的取消任务不计入会话次数。

## 校验

- [原 121 项](post-121.txt)、[12 项重锚和 8 项世界专项](post-special.txt)、[43 步世界状态回放](post-world.txt) 均在安装后通过。[超时恢复](reconnect.txt) 和 [Chrome 断线重连](resume3.txt) 在隔离副本通过。新增测试见 [test_reanchor.py](../../../scripts/test_reanchor.py)。
- [自动触发 GPU 验证](native-check.txt) 在独立端口 19877 用固定单人 V 组做第 8 到第 9 段的真实对白续接，年龄从 8 重置到 1。线上浏览器实测的是手动触发。[归档数据回放](replay.txt) 用已安装代码在 4、8 步的 142 次续接中验证了正常与预取两条路径，22 个触发点全部吻合，真实前缀不变。
- [应用及启动脚本差异](release.patch) 基于 [portrait.patch](../portrait.patch) 收敛为 pulse 模式。[私有 Tela 补丁 `split-history-native.patch`](../../../patches/README.md) 单独在匹配 fork 的副本应用，重新编译 pipeline.cpp 和链接 Tela。两份补丁已在 LF 副本正向和反向检查。[编译日志](build.log) · [二进制和源文件哈希](native.json)。新 EXE SHA-256 为 `0B40E14719FB676A8E0CB92F91FDAED09CBBF333E21B1044B1D081921EBEDA29`。
- [部署前](before.json) 与 [实测后](after.json) SHA-256 相同。未修改生成参数、分辨率、步数、Spark、VAE、LoRA 或原有 Anchor。

| 文件 | SHA-256 |
|---|---|
| runtime/engine.json | `BB71C58AB871B17A8F5FD43B62F3E3C69A1A470F7B717A8165D2647FBF0AF385` |
| state/current.json | `C039A9E0ADB9B62C8AF7D2906058C9BAEE01FA30FCBE0F7C283E96DA2815CBD4` |

