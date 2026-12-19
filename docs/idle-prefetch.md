# 静音待机链的单步预取

2026-12-14 · 隔离候选版 `20261214-idle1` · **默认关闭，未上线**。

在无头 Chrome 回放 [drift6](../research/drift6/REPORT.md) 的 12 次交接时，开启后 `ended → playing` 空档 P50 从 1.464 秒降至 0.018 秒，P90 从 2.503 秒降至 1.014 秒。逐对节省量中位数为 1.412 秒。**使用真实成片和历史延时，未实测新 GPU 推理或手机网络。** 仍有两次空档超过 1 秒。

## 代码和开关

报告使用的 [latent 发布版](../releases/latent-20261214-live/static/app.js) 有 `shot_version`、`lastEndpoint` 和尾帧过渡。仓库根目录的 `static/` 使用更早的协议。8870 直接提供发布目录里的静态文件，因此改动放在独立的 [app.js](../releases/idle-prefetch/static/app.js)、[player.js](../releases/idle-prefetch/static/player.js) 和 [index.html](../releases/idle-prefetch/static/index.html) 中。HTML 和模块引用均已更新缓存版本号。Git 忽略 `releases/`，可用[完整三文件补丁](../patches/idle-prefetch.patch)复建。

| 候选页面参数 | 行为 |
|---|---|
| `?idlePrefetch=1` | 开启。收到合格的直接子片 JSON 后，同时下载本片、请求下一片 |
| `?idlePrefetch=0` 或省略 | 关闭。恢复确认起播后才请求后继的时序，保留打断和资源清理修复 |

按页面加载读取，不写本地存储。可在控制台查看 `window.h3.idlePrefetch` 和 `window.h3.build`。只有候选代码识别这个参数。默认关闭，待验证手机网络、真实 GPU 抢占和对白延迟后再决定是否全面启用。

## 从 A 到 B 再到 C

1. A 是播放器确认起播的端点。只由播放器推进 `lastEndpoint`。前端为 A 的子片 B 同步占用第一个位置，发起原有的 `/idle/next`。请求、下载、待播和等待 `play()` 确认期间都占着该位置。250 毫秒补偿轮询和微任务共用这条路径。
2. `onIdleJSON` 收到 B，经校验后由 `pumpPlayback` 先启动 B 的 `preload`。不等 Blob 完成，就可以用 B.id 请求 C。仅当 B 是 A 的直接子片、有连续镜头版本、`kind=h3idle` 且 `audible=false` 才允许投机。最终对白在播时，若缓存命中早于对白首帧，新增的投机请求等首帧画上画布再发。原有对白预载路径保持不变。
3. 第二个位置只容纳 C 的在途请求或 JSON。即使瞬间命中缓存，也不下载 C 的 MP4、不创建其视频元素、不请求 D。B 下载成功后重验父链，才可写入 `dynamicIdle`。B 真正触发 `clip_start` 后，移除 B，C 成为直接子片。若 C 仍在途，沿用原请求。若已收到 JSON，就开始预载 C 并允许请求 D。
4. 尾帧呼吸保留原端点。无版本开场节拍和原有彩蛋配对不参与新增预取。活动通知和对白锚点只取实际播放侧的 ID。浏览器本地 `callDiagnostics.marks` 可查 `idle_request`、`idle_json`、`idle_ready`、`idle_discarded` 和 `clip_start`，没有扩大服务端遥测白名单。

### 失效和前台优先

- 请求记录会话、角色、revision、镜头版本、父 ID 和本地 epoch。回包与预载完成时复查。切换到待机片前，播放器再核对父 ID、角色和镜头版本。会话校验使用请求所属的会话，服务端共享缓存中的 `item.session` 可能是最初生成它的会话。
- 文字输入、提交、麦克风电平和语音采集会同步打断生成待机。只节流连续输入的服务端通知，不延迟本地暂停。输入框有草稿时不续发。输入时保留已播放端点用于对白交接，页面可显示本地尾帧呼吸。
- 改角色或应用设置、revision 更新、断网、页面隐藏或退出、前台生成和入队都会清理旧分支。取消 POST 和未完下载，回收未播 Blob、视频元素和已取出但尚未确认起播的待机片。清理只针对待机，不取消正在启动的对白。父片下载失败时连同后继一起放弃。后继单独失败时保留可用父片。
- 204 释放相应位置，至少等待 250 毫秒再由轮询重试。保留原服务端 epoch、busy、锁、前台让路和取消检查。输入沿用 `/idle/activity` 的 interrupt。隐藏等情况仍有任务在途时也尽力通知服务端。原接口会递增整个 Web 进程的 epoch，并对该会话设置 15 秒待机抑制，可能影响其他标签页或恢复时机。断网时通知可能送不到。
- 投机最多多算一片。打断前已经完成的片可能留在服务端缓存。浏览器 abort、服务端让路、DELETE 回执都不能证明 GPU 已停。没有改后端、生成参数或用户 `state/current.json`，没有清理现有 runtime，也没有重启或向 8870/8766 提交测试任务。

## 验收

### 两条历史链的真实浏览器播放

[逐次数据](idle-prefetch-replay.json) · [回放脚本](../scripts/accept_idle_prefetch.py) · Chrome 156.0.8078.35。每组 v54 I1–I9、v55 I1–I5 共 14 片、12 次交接。沿用报告里有浏览器起播记录的配对。各组使用独立页面并行运行。

| 模式 | 空档 P50 | 空档 P90 | ≤125 ms | 播放中途缓冲 | 打断后模拟任务仍完成 |
|---|---:|---:|---:|---:|---:|
| 发布版原代码 | 1463.6 ms | 2503.0 ms | 0/12 | 0 | 0/2 |
| 候选关闭 | 1463.8 ms | 2499.3 ms | 0/12 | 0 | 0/2 |
| 候选开启 | 17.65 ms | 1013.74 ms | 8/12 | 0 | 0/2 |

- Playwright 拦截全部 HTTP 请求，真实解码历史对白与 119 帧待机 MP4。按 [pairs.csv](../research/drift6/pairs.csv) 逐片对后继 POST 注入 `play_candidate + next_render`，对成片注入 `done_wait`。每条链首片用原 `render_s` 与 1.5 秒下载延时起步，不计首片之前的空档。历史数据未单独记录 JSON 送达时间，回放把完成至 waiting 的延时放在媒体下载侧，未模拟额外 JSON 下行、网络竞争或 v55 首片暂停。
- 使用同一页面的媒体事件时钟，按前片 `ended` 至后片首次 `playing` 计量。仅统计首次 `playing` 之后、`ended` 或打断之前的 `waiting` 和 `stalled`。分位数按排序后 `(n−1)p` 线性插值。桌面启动成本较低，结果不能外推为手机实测。
- 每条链最后一片起播 150 毫秒后输入，下一次模拟任务仍在途。各组两次都收到中断并停止计时。所有已完成的待机 JSON 都对应实际起播片。这里没有覆盖打断恰好发生在额外一片已完成、尚未播放的情况。

### 输入打断与对白

[12 轮独立打断对照](idle-prefetch-interrupt.json)。每轮首片快速返回，前置对白跳至尾部，待机起播 150 毫秒后触发文字 input，立即提交，模拟回复到达并播放真实对白 MP4。时间从派发 input 前量至播放器首次把回复画到 canvas，包含本地清理，排除真实 LLM、GPU 和公网开销。

| 模式 | 输入同步暂停待机 | 回复首帧 P50 | 回复首帧 P90 | 打断后模拟任务仍完成 |
|---|---:|---:|---:|---:|
| 发布版原代码 | 0/12 | 46.35 ms | 77.09 ms | 0/12 |
| 候选关闭 | 12/12 | 45.70 ms | 51.94 ms | 0/12 |
| 候选开启 | 12/12 | 45.60 ms | 51.65 ms | 0/12 |

此样本未见前端首帧延后。原版有两次约 80 毫秒的样本，不能据此判断预取会加速对白。

### 服务端让路验证与边界测试

[隔离让路测试](../scripts/test_idle_prefetch_yield.py) 在临时目录用原 Web 代码、独立 selftest 状态、真实父尾码和 FFmpeg 重新发布前两片。用 HTTP 模拟器代替 Tela，并模拟 GPU 可用。前两个作业返回存档 raw 与尾码，第三个保持进行中。开启时第三次请求在第一片播放时提交，原版和关闭时都在第二片起播后提交。三组均在第二片起播、第三片在途时输入。

每组一次，均记录 `idle_yield_requested → idle_yielded`，仅向第三个模拟作业发 DELETE，打断后新增 `idle_render_done` 均为 **0**。从测试入口收到 interrupt 至模拟器收到 DELETE，原版 14.8 毫秒、关闭 16.3 毫秒、开启 24.1 毫秒。单次样本受轮询相位影响。机器只有一张与线上共用的 GPU，独立 Web 无法共享线上的前台锁，未向线上推理服务提交负载。**真实 GPU 打断后无效渲染数未测。**

[浏览器边界测试](../scripts/test_idle_prefetch.py) 通过了快速回包限深、直接子片晋升、去重、204 退避、错父、错版本、错角色、非待机、有声、下载失败、无版本开场和多种取消场景。覆盖下载中、已待播和 `play()` 未确认三个窗口。Node 语法检查通过，补丁正向和反向应用在临时副本上均逐字节核对通过。

## 复验与回滚

在仓库根目录用 PowerShell 执行。当前候选已经包含改动。若只有补丁和原发布目录，先在**新的隔离目录**复建候选，勿覆盖线上静态文件。

```powershell
$target = 'releases/idle-prefetch'
if (Test-Path -LiteralPath $target) { throw '候选目录已存在，无需再应用补丁' }
New-Item -ItemType Directory -Path "$target/static"
Get-ChildItem -File releases/latent-20261214-live/static | Copy-Item -Destination "$target/static"
git apply --check --directory=$target patches/idle-prefetch.patch
if ($LASTEXITCODE -eq 0) { git apply --directory=$target patches/idle-prefetch.patch }
```

测试依赖本机 Chrome、项目虚拟环境、FFmpeg 和原发布目录的历史媒体、交接文件。以下命令只输出结果，不覆盖已记录的数据。

```powershell
node --check releases/idle-prefetch/static/app.js
node --check releases/idle-prefetch/static/player.js
.venv/Scripts/python -B scripts/test_idle_prefetch.py
.venv/Scripts/python -B scripts/accept_idle_prefetch.py
.venv/Scripts/python -B scripts/accept_idle_prefetch.py --interrupt-trials 12
foreach ($mode in 'before','off','on') {
  .venv/Scripts/python -B scripts/test_idle_prefetch_yield.py $mode
}
```

**快速回滚**用 `?idlePrefetch=0` 重新加载候选页面，或删除参数。需要还原包括打断逻辑在内的全部改动时，在已打补丁的副本中反向应用三文件补丁，再刷新页面。当前线上无需回滚。

```powershell
$target = 'releases/idle-prefetch'
git apply --reverse --check --directory=$target patches/idle-prefetch.patch
if ($LASTEXITCODE -eq 0) { git apply --reverse --directory=$target patches/idle-prefetch.patch }
```
