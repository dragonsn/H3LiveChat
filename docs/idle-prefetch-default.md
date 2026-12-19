# 8870 静音待机预取默认开启

2026-12-15，线上构建 `20261215-idle2`。打开 [通话页面](http://127.0.0.1:8870/) 即启用，已打开的手机页面需刷新一次。[关闭预取](http://127.0.0.1:8870/?idlePrefetch=0) 只影响当前页面，去掉参数重新加载即可恢复。控制台可查看 `window.h3.build` 和 `window.h3.idlePrefetch`。

## 合并方式

以 `releases/latent-20261214-live/static/` 的挂断版为起点，使用同一发布目录下的 `runtime/hangup-original-0143/static/` 作为共同基线，统一换行后与 [候选版](idle-prefetch.md) 三方合并。逐处整合请求、输入、轮询、离页和媒体释放逻辑。原候选补丁基于更早版本，请勿直接用于当前部署。

| 线上文件 | 变更 |
| --- | --- |
| [app.js](../releases/latent-20261214-live/static/app.js) | 只有 `idlePrefetch=0` 关闭提前请求。同步更新播放器导入、诊断及遥测的构建号。 |
| [player.js](../releases/latent-20261214-live/static/player.js) | 切换前核验父片、角色和镜头版本。取消下载、未确认起播的待机以及未播 Blob，保留挂断和重新加入逻辑。 |
| [index.html](../releases/latent-20261214-live/static/index.html) | 入口脚本改为 `app.js?v=20261215-idle2`，保留调试设置自动重发的后台标记。 |

收到直接子片 B 的 JSON 后先开始下载 B。若镜头有版本、父链匹配且 B 为静音待机，即以 B 的 ID 请求 C。B 确认起播前只保留 C 的请求或 JSON，不下载 C、不再向后请求。对白首帧、无版本开场、前台打断及 204 退避沿用候选版限制。关闭开关时等 B 起播再请求 C，仍保留取消和清理。

[挂断与超时](hangup.md) 沿用线上协议。自动待机、片段通知、后台取消及遥测带 `X-H3-Background: 1`，实际输入仍续期。挂断先清空会话 ID、取消预取，再走原有 DELETE。离页使用 sendBeacon POST 到 `/api/sessions/{sid}/hangup`，排队失败回退到 keepalive DELETE。SSE 的 `session_closed` 和当前会话的 HTTP 410 均停止本地播放与重连。

## 线上验证

重启前核实 8870 归属、`active_sessions=0`、`tela.sleeping=true` 且 8766 无监听。使用发布目录的 Stop-Web 和 Start-Web 脚本重启，Web PID 从 67660 变为 114876，超时仍为 300 秒。Chrome 156.0.8078.35 访问真实 8870，使用已有 v81 尾帧和本机 Tela，不提交对白。页面及新版模块均返回 200，无 JavaScript 异常。控制台另有站点图标 `/favicon.ico` 返回 404。

以下为浏览器 `callDiagnostics.marks` 的相对时间，单位毫秒。每行比较 B 的 JSON、对 C 的首次请求和 B 起播。正的提前量表示请求早于起播。

| 模式 | B 的 ID 前缀 | B idle_json | C idle_request | B clip_start | 提前量 |
| --- | --- | ---: | ---: | ---: | ---: |
| 默认 | bbda816b | 19980.9 | 19981.6 | 20001.3 | 19.7 |
| 默认 | d29dc587 | 25029.9 | 25030.5 | 25046.8 | 16.3 |
| 默认 | 82965174 | 30658.4 | 30658.9 | 30680.2 | 21.3 |
| 关闭 | 4f48396a | 20818.7 | 20832.0 | 20831.5 | −0.5 |
| 关闭 | 6a6103d5 | 25516.8 | 25797.1 | 25796.4 | −0.7 |
| 关闭 | de279cd9 | 30601.8 | 30764.0 | 30763.6 | −0.4 |

两组各连播三段。默认会话 `ccd07062782d` 前两次提前请求返回 204，重试后成功。前片 ended 到后片 playing 的两次空档为 83.3 和 667.2 毫秒。关闭会话 `522ce1e13828` 为 5.4 和 8.8 毫秒。两次运行的生成耗时不同，样本很少，不能由这组本机数据推断开启后一定更流畅。

默认会话 16 次、关闭会话 13 次自动请求均有后台标记。手动挂断时 DELETE 返回 200，在途任务 `vid_00000569_335ed62c` 取消返回 200，约 2.03 秒后 Tela PID 45952 退出。整卡显存从 15,679 降至 1,304 MiB，活动会话从 1 降到 0，`tela.sleeping=true`，旧会话返回 410，浏览器媒体池清空。可按会话 ID 查看发布目录中的 `runtime/hangup.jsonl`。

- 离页复测中，浏览器对 `/api/sessions/e2082505f6e9/hangup` 的 sendBeacon 返回 true。服务端记录关闭和取消，旧 ID 返回 410，活动会话归零，Tela 休眠，显存从 15,675 降至 1,301 MiB。
- 另一次默认模式测试给每个待机 MP4 人为增加 1.5 秒下载等待，推理仍用真实 8870。会话 `d6a7201fb25a` 第二段 JSON 在 31,411.2 毫秒到达，第三段请求在 31,411.9 毫秒发出，第二段在 32,925.9 毫秒起播，提前 1,514.0 毫秒。两次交接空档分别为 5,175.0 和 4.0 毫秒，第一次遇到连续 204。测试期间另有会话加入，挂断本次会话后活动数从 2 降至 1，本次任务取消成功，旧 ID 返回 410。测试脚本原先假设独占服务，最后一项休眠断言未通过。服务按设计为另一会话保留了 Tela。
- 四个测试会话均已关闭。逐一核对 `runtime/hangup.jsonl`，关闭后新增提交均为 0。测试仅触发静音待机，没有更改后端代码、生成参数或清理历史 runtime。
- 发布目录 `state/current.json` 只读核对。测试前和全部测试会话关闭后的 01:58:31，v81 的 SHA-256 均为 `EA1ABA250FC1093B95A8CECD4FD8F37E01C17EFEB70571A2365C63F58B60D0CB`。随后另一个线上会话于 01:58:36 提交对白，01:58:40 状态更新至 v82，`/api/director` 的预览路径属于该会话。保留线上更新，前端回滚不涉及这个文件。

## 相同延时下的离线对照

用 [Chrome 回放脚本](../scripts/accept_idle_prefetch.py) 的 Replay 加载本次发布目录。默认组访问不带参数的页面，关闭组带 `?idlePrefetch=0`。两组均使用 v54、v55 的相同历史 MP4 和延时，每组 12 次交接。浏览器实际解码播放，全部请求由测试拦截。下表单位为毫秒，未实测手机网络。

| 模式 | 空档 P50 | 空档 P90 | 空档 ≤125 ms | 播放中途缓冲 |
| --- | ---: | ---: | ---: | ---: |
| 关闭 | 1,449.4 | 2,510.9 | 0/12 | 0 |
| 默认 | 7.8 | 1,021.2 | 7/12 | 0 |

两组各两次输入均同步暂停待机，模拟任务在打断后完成的次数均为 0。默认组仍有两次空档超过 1 秒。提前发请求能与下载重叠，无法保证 GPU 立即接单。

Node 语法检查、挂断回归和 15 项预取边界检查通过。另用拦截请求的 Chrome 页面，在后继请求尚未返回时分别触发 SSE `session_closed`、HTTP 410 和手动挂断。三次均取消在途请求，媒体池和 Blob 数归零，派发 online 后没有重连。未在生产环境缩短超时或等待完整的 300 秒超时周期。

以下命令从仓库根目录复验边界检查。将测试的静态资源路径指向线上文件，测试 API 仍在浏览器内拦截。

```powershell
node --check releases/latent-20261214-live/static/app.js
node --check releases/latent-20261214-live/static/player.js
.venv/Scripts/python -B scripts/test_hangup.py
@'
import asyncio, sys
sys.path.insert(0, 'scripts')
import accept_idle_prefetch as replay
import test_idle_prefetch as checks
replay.CANDIDATE = replay.BASE
asyncio.run(checks.main())
'@ | .venv/Scripts/python -B -
```

## 回滚

单页回退用 `?idlePrefetch=0`。全量回滚使用[此次三文件补丁](../patches/idle-prefetch-default.patch)，只撤销本次前端改动，保留挂断版。Git 忽略发布目录，补丁可在挂断版上正向应用。已在临时副本完成反向、正向应用和逐字节核对。以下命令在仓库根目录运行，保留原 LF 换行。

```powershell
$ErrorActionPreference = 'Stop'
$live = '.\releases\latent-20261214-live'
$patch = 'patches/idle-prefetch-default.patch'
git -c core.autocrlf=false apply --check -R $patch
if ($LASTEXITCODE) { throw '发布文件已变化，先检查差异' }
$h = Invoke-RestMethod http://127.0.0.1:8870/api/health
if ($h.active_sessions -ne 0 -or !$h.tela.sleeping -or
    (Get-NetTCPConnection -State Listen -LocalPort 8766 -ErrorAction SilentlyContinue)) {
    throw '等待会话结束和 Tela 休眠'
}
& "$live\Stop-Web.ps1" -Port 8870
try {
    git -c core.autocrlf=false apply -R $patch
    if ($LASTEXITCODE) { throw '回滚失败，请核对文件' }
} finally {
    & "$live\Start-Web.ps1"
}
Invoke-RestMethod http://127.0.0.1:8870/api/health | Select-Object active_sessions,session_timeout_s,tela
```

刷新页面后检查入口恢复为 `app.js?v=20261215-close1`。无需修改后端、导演状态或删除历史运行数据。
