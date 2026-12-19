# 挂断、超时与显存释放

2026-12-15 在 RTX 4090、Windows WDDM、8870 单进程 Web 上验证。实际部署目录为 `releases/latent-20261214-live`。该目录被 Git 忽略，另存可分发的 [完整代码补丁](../patches/hangup-web.patch)。仓库根目录的旧版 app 不服务 8870。

## 行为

- 点击挂断立即停止画布动画、视频和音频输出，释放麦克风与相机，关闭 SSE、语音和重连，清掉会话 ID。发送 `DELETE /api/sessions/{sid}`。离页通过 `pagehide` 和 `sendBeacon` 请求 `POST /api/sessions/{sid}/hangup`，浏览器拒绝排队时回退到 keepalive DELETE。强杀浏览器或断网可能丢失通知，由看门狗兜底。停止朗读仍只取消当前轮。
- 服务端先标记关闭，SSE 发送 `session_closed`，停止工作协程、回复、识别、待机、诊断及队列。提交前再次检查取消状态，已经 POST 的任务按自己的 job ID 向 Tela 发送 DELETE。并发挂断时等待提交应答以取回 ID。关闭标记保存在新会话目录的 `closed`，旧 ID 返回 410，重复挂断幂等。不会清空历史。
- 仍有其他活动会话时保留共享进程，不发全局中断。单个 job 的取消应答无法证明 GPU 内核瞬间结束。最后一个会话关闭后退出本地 8766 对应的 Tela，停止 GPU 轮询。对 Web 自己拉起的进程使用进程句柄，对预先启动的进程核对路径、监听参数和文本编码器。远程 Tela 不做进程管理。
- Web 继续监听 8870。重新加入、发文字或新开页面会创建新会话，按现有 `engine.json` 和原启动参数拉起 Tela。消息与待机等待同一启动过程。休眠时 `/api/health` 的 `tela.sleeping` 为 true，读取健康状态不会唤醒模型。已经打开的旧页面需要刷新一次以载入新版脚本。

## 超时

`H3_SESSION_TIMEOUT_S` 为 Web 进程的整数秒环境变量，默认 300，最小 1。按单调时钟每秒检查。消息、语音起声、设置、取消、播放确认、普通 `/idle/next`、`/idle/activity` 和 `/telemetry` 请求续期。只读快照和 SSE 保活不续期。

页面会自动生成待机预取、播放打点、片段切换通知和调试设置重发。新版前端用 `X-H3-Background: 1` 标记这些请求，服务端仍处理它们，但不重置计时。否则无人操作的页面会一直自我续期。输入、麦克风活动及不带此标记的上述 POST 正常续期。

修改阈值前确认 `/api/health` 中 `active_sessions` 为 0，且 8766 没有运行中或排队任务。在仓库根目录用 PowerShell 执行。测试后把环境变量移除并重复停启 Web 即恢复默认值。仅改 Web 不需要主动预热 Tela。

```powershell
$live = '.\releases\latent-20261214-live'
$env:H3_SESSION_TIMEOUT_S = '30'
& "$live\Stop-Web.ps1" -Port 8870
& "$live\Start-Web.ps1"
Invoke-RestMethod http://127.0.0.1:8870/api/health | Select-Object active_sessions,session_timeout_s,tela
```

## 实测

| 场景 | 整卡占用 MiB | Tela 状态 |
| --- | ---: | --- |
| 01:46:01 手动挂断前 | 15,727 | PID 78408，专用显存约 14,404 MiB |
| 01:46:07 手动挂断后 | 1,351 | 进程退出 |
| 01:46:40 新会话首段完成 | 15,693 | PID 11464 |
| 01:47:14 超时挂断后 | 1,270 | 进程退出 |
| 01:49 Chrome 超时复测前后 | 15,737 → 1,363 | PID 36052 退出 |

整卡取自 `nvidia-smi --query-gpu=memory.used --format=csv`。WDDM 下 `nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv` 报进程显存 N/A。首个进程的数值取自 Windows `Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory` 的 DedicatedUsage，15,103,471,616 字节。退出后进程从计算列表消失。

- 手动在途挂断 `4ab4ed80acb8` 时 1 个运行任务、0 个排队任务。job `vid_00068238_68d6241d` 取消 HTTP 200，约 2.94 秒后进程退出。快照和新待机请求均返回 410。关闭后直至下一会话提交的约 33.7 秒内，全局新增渲染请求为 0。
- 冷启动 `903932d13e79` 到 8766 ready 用时 22.34 秒，到真实待机片段 HTTP 200 用时 27.88 秒。telemetry 后持续轮询快照，30.38 秒观察到 410。未发送会提交导演状态的真实对白。
- Chrome 双会话复测中关闭一个会话后其快照 410，另一会话 200，进程持续运行。无人操作页面 `33d23d1f549c` 有四次自动待机提交，在 30.11 秒超时，在途 job `vid_00000525_d7f76653` 取消 HTTP 200。手动和自动挂断后均观察约 4 秒，新增会话请求 0，媒体池清空，自动重连未唤醒。离页后旧 ID 返回 410。
- 恢复默认 300 秒后，在同一页面连续加入并挂断两次。Chrome 模拟麦克风与相机轨道均变为 ended，音频上下文 suspended，第二次使用新 ID。冷启动未完成时挂断也能退出 Tela。未使用物理采集设备。

原始证据位于部署目录的 `runtime/hangup.jsonl`（按 sid 查看 submit、closed、cancel、released、start、ready）、`verify_hangup_30.log`、`browser_hangup_pass2.log`、`browser_mic_hangup.log`。测试前后 `state/current.json` SHA-256 均为 `EA1ABA250FC1093B95A8CECD4FD8F37E01C17EFEB70571A2365C63F58B60D0CB`。

最终核对时 8870 返回 300 秒、0 个活动会话、Tela 休眠，8766 无监听，整卡 1,353 MiB。按会话 ID 对齐 11 条关闭记录与全部提交记录，关闭后新增提交为 0。离线回归命令为 `.venv\Scripts\python.exe -B scripts/test_hangup.py`，覆盖排队、回复及待机协程取消、双会话隔离、重复挂断、关闭后拒绝重开和快照不续期。回滚补丁已通过 `git apply --check -R`。

## 回滚

确认没有活动会话和 GPU 任务后，在仓库根目录执行。先检查补丁是否匹配，若冲突则停止并比对部署目录内的 `runtime/hangup-original-0143` 原文件。旧版需要原启动脚本预热 Tela。回滚不删除历史 runtime 或修改导演状态。

```powershell
git apply --check -R patches/hangup-web.patch
if ($LASTEXITCODE) { throw '补丁与当前部署不匹配' }
& .\releases\latent-20261214-live\Stop-Web.ps1 -Port 8870
git apply -R patches/hangup-web.patch
if ($LASTEXITCODE) { throw '回滚失败' }
pwsh -NoProfile -File .\scripts\live-latent.ps1
```

