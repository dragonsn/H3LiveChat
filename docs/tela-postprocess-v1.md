# 初版存档 · 8870 跨段匹色和渐进柔化

下文保留 14:44–14:51 的初版实测。当前使用 v2，补丁、部署脚本以及下文链接到的文件清单已更新。请按[线上报告](tela-postprocess-live.md)操作。

2026-12-15 14:44（上海）。`latent-20261214-live` 已默认启用 `color-soft-v1`。部署时两次检查零会话、8766 无监听，校验进程归属后仅重启 Web。正式导演文件 SHA-256 保持 `AC3C8A9357FDA42E62EBB0CD7A1A523A1B399038B3BAC0D0FC28B0C7A8A7E4A8`。未清历史 runtime，未修改 Tela、权重或 ComfyUI。

**[花房换景五段带声录屏](tela-postprocess/closeup.webm) · [全身四段带声录屏](tela-postprocess/playback.webm) · [花房逐段对照，左关右开](tela-postprocess/tela-soft-02.jpg) · [全身对照](tela-postprocess/tela-soft-01.jpg) · [历史主链对照](tela-postprocess/history.jpg)**

## 接入与回滚

[完整发布补丁](../patches/tela-postprocess.patch) · [变更前后哈希](tela-postprocess/files.json) · [部署脚本](../scripts/deploy_tela_postprocess.ps1)。发布目录受 Git 忽略。代码已实际应用，勿重复打补丁。

在项目根目录新开 PowerShell，执行对应的一行。脚本等空闲并校验文件和进程。环境开关在 Web 启动时继承，后续另开终端启动默认恢复开启。关闭后走原缓存键、原去重与转码分支，跳过参考读写。反向补丁在独立副本验证恢复原文件哈希。

```powershell
# 关闭并重启
$env:H3_POSTPROCESS='0'; pwsh -NoProfile -File scripts/deploy_tela_postprocess.ps1 -RestartOnly
# 开启并重启
$env:H3_POSTPROCESS='1'; pwsh -NoProfile -File scripts/deploy_tela_postprocess.ps1 -RestartOnly
# 完整代码回滚
pwsh -NoProfile -File scripts/deploy_tela_postprocess.ps1 -Rollback
```

- `native_worker → pipeline → media` 与 `idle → media` 共用发布分支。沿用 320×512、对白 24 fps、静默待机 16 fps、原 3/4 步、x264 veryfast、CRF 27、最大码率和缓冲各 480k、GOP 24、AAC 单声道 48k。启动器原有字幕修复关闭。通过 PyAV 解码，排除历史 22 帧和原定抽帧后处理，音频保留原过滤器。异常记录 postprocess_fallback 后从原片重试旧发布。
- `postprocess.py` 按父 latent 路径取独立的 .soft.npz，保存帧号、参考及最后缩略图。开启时待机缓存键分版本，尾图取原片，原始 latent 不经滤镜。上线时按父摘要校验并回读正式当前链 0023–0027，初始化 583 帧统计，仅新增末端统计文件。无父链或缺统计时从新段起算。跨段和段内相邻 48×48 缩略图 MAE 超过 0.22 重置。导演切镜无父码，直接重建。
- 前 12 帧保护并取各通道均值与标准差平均，强度 0.5，无时间平滑，增益限制 0.8–1.25，位移限制 ±0.12。细节混合为 0.2 × clip((i−118)/833,0,1)，高斯 49 点、σ=8，调色为零。CPU OpenCV 面积缩略、8 位 LUT 和可分离卷积，两线程最多四帧在途。与调研浮点版本有量化和缩略采样差异。

## 上线后实测

按[项目录屏流程](../scripts/measure_playback_buffer.py)在 8870 申请无消息会话，使用实际 8766、导演、Chrome 及与上线六个文件逐字节一致的 18873 自测副本，独立导演状态。未向正式会话提交对白。两次挂断均返回 200。录屏直接采集播放画布和声音，含等待。对同一批真实 raw 关闭处理重发，比较最终 MP4。九段 AAC 数据逐字节一致，父摘要、去重和帧数通过。另将历史主链原片用新旧分支重发。

| 样本，关 → 开 | ΔE100 百分点 | Δ皮肤 Y′ | Δ全帧 σ | 末段鼻梁近白 % | 接缝 RGB MAE |
|---|---:|---:|---:|---:|---:|
| [花房 600 帧](tela-postprocess/tela-soft-02.csv) | +3.45 → −0.50 | +3.23 → +0.73 | +5.66 → +0.98 | 0 → 0 | 9.80 → 9.29 |
| [全身 481 帧](tela-postprocess/tela-soft-01.csv) | −0.14 → −2.12 | +6.76 → +2.94 | +1.79 → −0.25 | 2.10 → 1.08 | 11.89 → 11.63 |
| [历史 11 段 1309 帧](tela-postprocess/history.csv) | +15.07 → +9.31 | +13.46 → +5.43 | +5.95 → +0.92 | 11.90 → 0.001 | 11.77 → 10.32 |

[评分代码](../scripts/score_tela_postprocess.py)沿用[调研口径](tela-plugin-upgrade-survey.md)，Δ 取末段减首段，接缝取跨段均值。新对白实际眼距约 30 和 14 px，放宽 YuNet 眼距下限从 44 到 10 px，两侧共享关闭版关键点，有效 600/600、468/481。全身小脸仅作趋势参考。历史链保留原门槛。

花房切换时从 0 开始，段间累计至 600，无内部误重置，末段全图 Y′ 177.16 → 177.45，未见明显压暗。全身末段 E100 下降较多，可能损失发丝细节。单条接缝也可能变差，例如全身第一处 11.84 → 11.91。尚未排除缓慢主动换光被拉回，或剧烈运动触发阈值。

[四段时序](tela-postprocess/tela-soft-01.json)与[五段时序](tela-postprocess/tela-soft-02.json)实播 20.043 和 25.297 秒，零占位，浏览器最大丢帧计数 1 和 6，最长低音量间隔约 817 ms。两轮首声 7.14 和 7.15 秒。处理统计按每帧测量和像素工作耗时相加，段均 1.42–3.51 ms/帧，含并行重叠。实播发布阶段 382–455 ms/段，关闭后离线重发 105–135 ms/段，负载不同，不能直接归因。续段总耗时约 5.04–5.17 秒，超过 4.96 秒的播放窗，长回复存在缓冲耗尽风险。未做同负载多轮延迟验证。

新 Web、QA、待机及 Tela 日志未发现新增异常或回退。两次浏览器错误列表为空。16 项本地测试通过，包括[开关、分支、硬切、亮场与渐进权重](../scripts/test_tela_postprocess.py)。另对恢复的旧版和关闭分支核对九种窗口的 FFmpeg 参数及返回值，完全一致。原编码器重复运行文件哈希也会变化，不能承诺跨次 MP4 字节一致。

## 三轮对白与实际换景

[三轮完整带声录屏](tela-postprocess/scenes-v1.webm) · [逐段数据](tela-postprocess/soft-scenes-01.csv) · [时序和文件摘要](tela-postprocess/soft-scenes-01.json) · [首末帧对照](tela-postprocess/soft-scenes-01.jpg)

14:50–14:51 使用同样的隔离方式实跑三轮。第一轮木屋 4 段，第二轮保持镜头 3 段，中间实际选中的两段待机分别为 68 和 85 帧。父链计数为 481 → 549 → 634 → 991。第三轮明确切换明亮温室，首段不带父缓存，计数从 0 到 600。两条链内均无误切。12 段 AAC 逐字节一致，浏览器无报错，最大丢帧计数 7，零占位。各场景内沿实际父链统计相邻发布帧，包括待机，排除主动切镜。播放器可能提前离开待机，接缝值只描述文件。

| 场景，关 → 开 | ΔE100 百分点 | Δ皮肤 Y′ | Δ全帧 σ | 末段鼻梁近白 % | 接缝 MAE |
|---|---:|---:|---:|---:|---:|
| 木屋 991 帧 | +3.95 → −1.48 | +4.68 → −0.28 | +7.29 → +1.06 | 0 → 0 | 10.30 → 9.33 |
| 温室 600 帧 | +3.93 → −0.12 | +9.02 → +5.46 | +4.73 → +0.79 | 0 → 0 | 9.29 → 8.92 |

温室首段全图 Y′ 175.79 → 175.48，末段 176.01 → 175.60。木屋末段 R−B 从 31.72 降至 27.49，温室首段保持在 6.97 → 6.84。温室没有继承木屋的暖色。木屋接缝与段内运动之比从 2.91 变成 2.96，仍需单独解决接缝。原始实验脚本为 [test_tela_scenes.py](../scripts/test_tela_scenes.py) 和 [score_tela_scenes.py](../scripts/score_tela_scenes.py)。
