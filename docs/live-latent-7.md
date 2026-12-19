# 线上 7 步交接与 22 帧去重

2026-12-14，`D:\GITHUB\H3LiveChat`。**已上线，默认开启**。正式 [8870 健康检查](http://127.0.0.1:8870/health) 返回 `handoff=latent`、`selftest=false`，`latent_handoff` 给出交接窗口。Web PID 7864，Tela PID 78408，仅监听本机。进程号以实时查询为准。

[连续四段回放，19.83 秒](../qa-records/live-latent-7/e6fa969ace83/four.mp4) · [逐帧测量](live-latent-7/frames.csv) · [Tela 日志](live-latent-7/tela.txt) · [Web 任务日志](live-latent-7/web.txt) · [浏览器计时](live-latent-7/browser.json)

## 怎么回滚

先结束通话，等渲染队列清空。以下命令在仓库根目录的 PowerShell 中执行。脚本检查进程归属、二进制哈希和队列。切换会重启 Web，断开现有连接。

```powershell
$env:H3_HANDOFF='off'; pwsh -NoProfile -File .\scripts\live-latent.ps1
```

此操作回到同一 release 的像素交接，已热载的 Tela 可以继续驻留。只设变量不会改变已启动的进程。验收时用隔离状态实际切过 off。[任务 vid_00002916_91b04cd3](../releases/latent-20261214-live/runtime/a8ae167bbf2b/0001.attempt0.h3.submitted.json) 的 `refs` 和 `first_frame` 均为 true，`canvas=false`、`tail_header=null`、`skip_frames=0`，发布 100 帧。恢复 7 步并核查可运行下面两行。

```powershell
$env:H3_HANDOFF='latent'; pwsh -NoProfile -File .\scripts\live-latent.ps1
Invoke-RestMethod http://127.0.0.1:8870/health | Select-Object handoff,selftest,latent_handoff,tela,llm,asr_error
```

未设环境变量时默认使用 latent。不要在正式启动时带 `-SelfTest`。旧版完整回退入口 `-Original` 仍保留，使用原 release 自己的状态和历史，见[原部署说明](live-latent.md)。

## 交接与时长

仅在确认父段尾码存在且 SHA-256 相符后扩窗。每段 24 fps，320×512。原始视频保留，用现有发布转码去重，播放器从成片的零时刻开始，无需再次跳 22 帧。沿用原提示、采样器和采样次数。

| 路径 | Tela 实际帧数 | 发布处理 | 发布帧数 | 时长 |
|---|---:|---|---:|---:|
| 待机、长镜头续接 | 141 | 取原片第 22–140 帧，按 0 起算 | 119 | 4.958 秒 |
| 普通短对白续接 | 124 | 去掉 22 帧，再沿用短片调速，102 帧均匀减 2 帧 | 100 | 4.167 秒 |
| 无尾码、切镜或 off | 107 或 124 | 维持原流程，短片 107 → 100，不裁前缀 | 100 或 124 | 4.167 或 5.167 秒 |

旧长窗 124 帧中有 5 帧重叠，净新增 119 帧。旧 Web 实际把 124 帧全播出。新长窗保持相同净增，去重后的文件比旧整片短 5 帧。旧普通对白请求 100 帧，由 Tela 上取整到 107 帧。保留 100 帧发布约定可控制首声延迟。

- Web 在 `app/handoff.py` 把父段全部 7 个潜时间步写入 37 或 42 步画布，余下位置清零。只给真实接续附带前缀。新请求的帧数与发布参数也进入待机缓存键。首段仍能导出下一段需要的尾码。
- Tela 在解析画布并设置冻结掩码后记录 `h3_live_prefix_v1=7 frozen_steps=7 canvas_t=42 frames=141`。短对白为 `canvas_t=37 frames=124`。单看 `X-H3-Tail=7` 只能确认导出长度。日志里的 `steps=3/4` 指扩散采样次数。
- 生成音频的续片单独标记 `h3_live_quiet_v1=22`。原生音频可能从首帧就开始，直接剪有吞字风险。用音频 VAE 编码静音，冻结前 37 个 40 Hz 音频位置。发布时音视频一起去掉 22/24 秒、重置时间戳。短片音频再按 1.02 倍调速。ASR、首声检测和画质诊断读取成片，播放器沿用原静音预留逻辑。事件 `render_frames` 表示原片长度，`frames` 和 `duration` 表示发布长度。对已裁片，传给播放器的 `native_frames` 与 `frames` 相等，防止二次缩放首声时间。
- 取尾帧与发布转码并行。先核验发布结果再提交导演状态。短对白临近完成时加密查询 Tela 任务状态。前端、ASR 模型和字幕显示逻辑未改。

## 连续生成证据

用 `H3_SELFTEST=1` 在 8870 跑真实 LLM、8766、发布和浏览器播放。使用已存的虚构成年银发仙女尾码。最后一次浏览器会话 [e6fa969ace83](../releases/latent-20261214-live/runtime/e6fa969ace83/0001.mp4) 回答「去那片发光的森林探险吧。」ASR 逐字匹配。为避免后台待机干扰首声，计时期间禁用自动预取。随后在同一会话从 `speech:1` 顺序请求四次 `idle/next`，每次指定刚完成的父片。逐次下载并验证 Tela 尾码、父摘要和 Web 成片内容。[父子链和文件哈希](live-latent-7/chain.json) · [画布重建和分段测量](live-latent-7/score.json)

| 续段 | Tela 任务与成片 | 生成到发布（秒） | 成片最低皮肤 Y′ | 原片暗帧 | 成片暗帧 |
|---|---|---:|---:|---:|---:|
| 1 | vid_00002245_57de3963 | 4.662 | 214.88 | 0/141 | 0/119 |
| 2 | vid_00002398_5f0d3d09 | 4.842 | 212.94 | 0/141 | 0/119 |
| 3 | vid_00002553_d319f555 | 4.608 | 212.17 | 0/141 | 0/119 |
| 4 | vid_00002713_86550319 | 4.628 | 207.63 | 0/141 | 0/119 |

按 [drift4](../research/drift4/REPORT.md) 的 YuNet 五点配准和皮肤 Y′ < 160 判定。四段原片 564/564、成片 476/476 全部检出，暗帧均为 0。单独统计的前置对白成片有 1 帧漏检，未计入四段。平均待机处理 4.685 秒，最慢一段余量仅 0.116 秒，未覆盖网络波动。另一次 [b7ebd8f2798f](../qa-records/live-latent-7/b7ebd8f2798f/score.json) 也是 0/476。

另对[已归档的 I6 分叉](live-latent-7/drift4.csv)逐帧重测。2 步原片排除前 5 帧后暗 393/476，7 步排除前 22 帧后暗 0/476。用新版代码重建的四份无声 canvas 的 SHA-256 均与研究请求相同。这项仅复核存量样本。对长期外观漂移和过曝没有单独修复。

## 首声变化

无头 Chrome，文字发送至实际播放器 `first_sound`，WebAudio RMS > 0.008，扬声器静音。旧 Web 使用隔离端口 18770，新 Web 使用 8870，共用已预热的 8766。同一父尾码、用户消息、回复文本、默认 seed 20261213，三对交替测试。六次 ASR 全匹配。下表各项单位为秒。

| 组 | 2 步端到端 | 7 步端到端 | 2 步扣除 LLM | 7 步扣除 LLM | 扣除后增加 |
|---|---:|---:|---:|---:|---:|
| 1 | 38.893 | 16.395 | 3.387 | 3.941 | 0.554 |
| 2 | 14.945 | 27.210 | 3.354 | 3.789 | 0.435 |
| 3 | 12.894 | 6.177 | 3.335 | 3.853 | 0.519 |
| 均值 | 22.244 | 16.594 | 3.359 | 3.861 | **0.502** |

模型响应耗时在 2.32–35.51 秒之间。用每轮实测 `llm_total` 扣除这部分，三次增量均低于 0.6 秒。端到端的第 2 组反而增加约 12.27 秒，其中模型多等了 11.83 秒。没有测实体扬声器。

**0.6 秒不能视作逐次上限。** [额外六种子配对](live-latent-7/playback.json)固定台词，分别测线上代码渲染发布耗时、原播放器本地回放到 WebAudio 首声耗时。相加均值 3.322 → 3.860 秒，增加 0.538 秒。20261222、20261226 两组增加 0.82、0.74 秒。若改用后端较高能量阈值 `max(0.008, 5% 峰值)`，计入播放器跳过的静音后，估计平均增加 0.779 秒。首个可测声音可能早于实际说话。这六组的 ASR 严格匹配从 5/6 变为 3/6，出现词中重复或识别偏差。保留观察策略，不自动重生成。

## 部署与复核

- 运行目录为 `releases/latent-20261214-live`。[Web 增量补丁](../patches/live-latent-7-web.patch) 相对该目录此前的两步版。[私有 Tela 补丁 `live-latent-7-tela.patch`](../patches/README.md) 相对 `tools/live-1214/native`，在独立副本 `tools/live-7` 运行 `compile.cmd` 构建。两个补丁均通过正反向 `git apply --check`。不向当前目录重复应用。
- [启动脚本](../scripts/live-latent.ps1) 校验 `bin/tela-live7.exe` 的 SHA-256 为 `fb6bf923902d71793a852b929bc441a78a2ead715e3cb89709c9ec8a20e6535d`。该 CLI 已静态链接新引擎。已重启 8766 和 8870。旧 `bin/tela.exe`、原 release 和 `backup-20261214-1816` 均保留。
- 验收只写 `state/selftest.json` 并在退出后恢复该文件。线上 `state/current.json` 前后 SHA-256 均为 `182132daefb6af5eb318ec11783b423542a5c206a0148a781f7052481c9663f0`，未清理 runtime。临时 18770 已关闭。[本机原始记录](../qa-records/live-latent-7/) 保留构建日志、请求、健康快照、播放器事件及测试前的 Web 代码。

以下命令只检查服务和已有证据。测试生成的合成片保存在临时目录。

```powershell
pwsh -NoProfile -File .\scripts\live-latent.ps1 -CheckOnly
.\.venv\Scripts\python.exe -B -X utf8 scripts/test_live_latent_7.py
.\.venv\Scripts\python.exe -B -X utf8 scripts/verify_live_latent_7.py e6fa969ace83
```
