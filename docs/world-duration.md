# 世界过场时长

[生成选项](world-duration/panel.png)里的「世界过场时长（秒）」接受 5 到 60 的整数，默认 30。修改后离开输入框即自动保存，当前通话下次从普通聊天进入游戏或电影时生效。已有计划保留原预算。直接换世界、世界内的追加任务、改画风、退出、待机和重连保持原行为。

## 实拍

点击世界名观看视频。首行来自[部署后 8870 实际通话](world-duration/tests/online.txt)，其余为同机 RTX 4090 上的隔离 worker，读取线上配置副本。使用原创角色岚。无任务口语为“你穿越到了《街霸2》的世界里”和“你跑进了《侏罗纪公园3》这个电影里面”。

| 世界 | 目标秒数 | 段数 | 视频秒数 | GPU 渲染秒数 | 导演秒数 | 证据 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| [上线后 8870 · 街霸 2](world-duration/online/cutscene.mp4) | 30 | 6 | 29.75 | 44.32 | 5.94 | [抽帧](world-duration/online/frames.jpg) · [测量](world-duration/online/measurement.json) · [逐镜](world-duration/online/render.json) |
| [街霸 2](world-duration/arcade/cutscene.mp4) | 30 | 6 | 29.75 | 44.81 | 8.44 | [抽帧](world-duration/arcade/frames.jpg) · [测量](world-duration/arcade/measurement.json) · [逐镜](world-duration/arcade/render.json) |
| [马里奥风格浮岛](world-duration/isles/cutscene.mp4) | 30 | 6 | 29.75 | 45.59 | 6.20 | [抽帧](world-duration/isles/frames.jpg) · [测量](world-duration/isles/measurement.json) · [逐镜](world-duration/isles/render.json) |
| [GTA 海岸公路](world-duration/roads43/cutscene.mp4) | 30 | 6 | 29.75 | 41.97 | 6.51 | [抽帧](world-duration/roads43/frames.jpg) · [测量](world-duration/roads43/measurement.json) · [逐镜](world-duration/roads43/render.json) |
| [泰坦尼克号温室](world-duration/liner/cutscene.mp4) | 30 | 6 | 29.75 | 44.48 | 7.06 | [抽帧](world-duration/liner/frames.jpg) · [测量](world-duration/liner/measurement.json) · [逐镜](world-duration/liner/render.json) |
| [侏罗纪公园 3](world-duration/park/cutscene.mp4) | 30 | 6 | 29.75 | 45.72 | 6.49 | [抽帧](world-duration/park/frames.jpg) · [测量](world-duration/park/measurement.json) · [逐镜](world-duration/park/render.json) |
| [街霸短档](world-duration/arcade5/cutscene.mp4) | 5 | 1 | 4.96 | 6.91 | 3.38 | [抽帧](world-duration/arcade5/frames.jpg) · [测量](world-duration/arcade5/measurement.json) · [逐镜](world-duration/arcade5/render.json) |
| [GTA 上限档](world-duration/max-roads/cutscene.mp4) | 60 | 12 | 59.50 | 91.23 | 9.21 | [抽帧](world-duration/max-roads/frames.jpg) · [测量](world-duration/max-roads/measurement.json) · [逐镜](world-duration/max-roads/render.json) |

时长按发布帧数除以 24 计算。GPU 列是各段 Tela 请求墙钟时间之和，含推理、主机和返回开销。导演列是本轮决策耗时。冷启动、换角和发布另计。按原播放逻辑，客户端会先预取并收齐本轮再播放。片长与等待时间不同。合片直接复制音视频流，逐个文件已用 FFprobe 解码计帧。

[五组导演决策](world-duration/plans)各给出 6 镜。目标结束后继续观察周围变化。过短时由有限的观察镜头补足，单镜仅一个窗口。镜数为目标秒数除以五向上取整，最多 12 镜。每镜最多发布 119 帧，并受总帧数均分后的整数上限约束，重新起镜同样适用。缩短时复用同步抽帧和音频变速，短档位动作可能更快。持续沉默优先，正常无台词镜头使用环境音。用户新指令沿用原有取消机制。

[Chrome 6 段回放](world-duration/tests/arcade-chrome.txt)先撤销未完成的队列，再按真实渲染节奏投递，流式和普通 MP4 分别为 29.77、29.83 秒。[12 段回放](world-duration/tests/max-chrome.txt)加速投递、正常播放，分别为 59.55、59.70 秒。

画面存在随机性。GTA 表中取种子 43，[种子 1356 的第一版](world-duration/roads/cutscene.mp4)同样为 29.75 秒，[前半段侧转](world-duration/roads/frames.jpg)，60 秒档开头也有侧转。浮岛多出了水管和金币。丛林片以人物反应为主。额外的 7 秒实拍在外层超时期间遇到 FFmpeg 管道中断，未计入实拍结果。时长专项已覆盖 5–60 每个整数。

## 上线与复查

[部署记录](world-duration/tests/deploy.txt) · [线上入场](world-duration/online/entry.json) · [健康与哈希](world-duration/tests/post-health.txt) · [8 个文件](world-duration/files.json) · [可逆补丁](../patches/world-duration.patch)。两次检查均为零会话、零连接且引擎休眠。部署仅重启 Web。引擎与用户配置的 SHA-256 保持原值。回退时在仓库根目录执行 `pwsh -File scripts/deploy_world_duration.ps1 -Rollback`，同样要求服务空闲。

[原 121 项](world-duration/tests/post-unit.txt) · [6 项时长专项](world-duration/tests/post-duration.txt) · [43 步世界回放](world-duration/tests/post-43.txt) · [28 轮普通对话](world-duration/tests/post-baseline.txt) · [5 组分镜回放](world-duration/tests/post-entries.txt) · [设置验证](world-duration/tests/test_generation_options.txt) · [60 秒下的切换和普通指令](world-duration/tests/controls60.txt) · [音视频窗口](world-duration/tests/media.txt)
