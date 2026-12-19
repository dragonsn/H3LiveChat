# H3 Live Chat 线上 latent 交接

2026-12-14，Windows，工作目录 `D:\GITHUB\H3LiveChat`。交付时 [Web](http://127.0.0.1:8870/) 为 `latent-20261214-live`，默认 `H3_HANDOFF=latent`。Tela 0.5.19（ABI 5，RTX 4090，SM 89）只监听本机 8766，Web 只监听本机 8870。上游版本字符串未改，用路径和哈希区分补丁版。

## 启动与自检

在 PowerShell 运行以下命令。已有相同模式且进程正常时，启动脚本会保留现有进程。切模式前先结束通话并等渲染队列清空，重启 Web 会断开连接。

```powershell
Set-Location D:\GITHUB\H3LiveChat
$env:H3_HANDOFF='latent'
pwsh -NoProfile -File .\scripts\live-latent.ps1
Invoke-RestMethod http://127.0.0.1:8766/health
Invoke-RestMethod http://127.0.0.1:8870/health | ConvertTo-Json -Depth 5
```

未设置变量也默认开启。检查 Tela 的 `ready=true`、`residency.degraded_reason` 为空，Web 的 `handoff=latent`、`selftest=false`、`tela.ok=true`、`llm.ok=true`、`asr_error=null`。Web 原有 `/api/health` 也可用。接口反映配置和连通性，实际交接看下文的连续两条请求。无需另起 LLM，保留原有局域网模型与备用提供方配置。未新增系统自启动项。

| 交付时进程 | 文件与启动方式 |
|---|---|
| Tela PID 112916 | `D:\GITHUB\H3LiveChat\releases\latent-20261214-live\bin\tela.exe`，从新 release 调用 `app.engine.start()`，实际执行 `tela.exe serve --listen 127.0.0.1:8766` 并追加 `app.engine.args(app.engine.load())` 生成的模型与量化选项 |
| Web PID 46336，启动进程 77248 | `D:\GITHUB\H3LiveChat\releases\latent-20261214-live\Start-Web.ps1 -Port 8870` 调用项目 `.venv\Scripts\python.exe -m uvicorn app.server:app --host 127.0.0.1 --port 8870 --no-access-log` |

进程号会变。以监听进程及新 release 的 `runtime\web-8870.owner.json` 为准。核对完整命令可运行以下只读检查。

```powershell
Get-NetTCPConnection -State Listen -LocalPort 8766,8870 | ForEach-Object {
    Get-CimInstance Win32_Process -Filter "ProcessId=$($_.OwningProcess)" |
        Select-Object ProcessId,ExecutablePath,CommandLine
}
```

## 一键回滚

**只回到像素链**。在同一 release 内切换，现有对话文件和状态继续可用。变量由进程启动时读取，仅在终端里赋值不会改变运行中的服务。已有新版 Tela 可以继续驻留，关闭时不要求它导出尾码。冷启动 off 会选原版 Tela。

```powershell
$env:H3_HANDOFF='off'; pwsh -NoProfile -File .\scripts\live-latent.ps1
(Invoke-RestMethod http://127.0.0.1:8870/health).handoff
```

应返回 `off`。正常对白检查新请求的 `refs` 和 `first_frame`，不应带 `_handoff`、`_context` 或 canvas。恢复默认用 `$env:H3_HANDOFF='latent'; pwsh -NoProfile -File .\scripts\live-latent.ps1`。

**原 Web 与原二进制一起切回**。这会重新加载模型，使用原 release 自己的状态和历史。新 release 上线后产生的数据保留在新目录，两边不会自动同步。只想保留最新对话时优先用上面的 off。

```powershell
pwsh -NoProfile -File .\scripts\live-latent.ps1 -Original -CheckOnly
pwsh -NoProfile -File .\scripts\live-latent.ps1 -Original
Invoke-RestMethod http://127.0.0.1:8766/health
Invoke-RestMethod http://127.0.0.1:8870/api/health
```

脚本检查监听进程归属、目标二进制哈希和渲染队列。归属不明时不会强杀进程。原版 Web 用 `/api/health`，没有新版的 handoff 字段。此次已实测 off 生成，并用 `-Original -CheckOnly` 验证完整回滚目标，未实际换回原版二进制。

## 改动前备份

原文件均保留在原处。部署前已复制并逐文件核对 SHA-256，原 release 共 5,736 个文件。没有清理 runtime 历史。完整回滚直接使用原件，保留以下备份供恢复。

| 内容 | 绝对路径 |
|---|---|
| 原程序 | `C:\AI\ComfyUI_41\ComfyUI-Easy-Install\ComfyUI\custom_nodes\ComfyUI-Mie-Tela\.runtime\tela-v0.5.19\bin\tela.exe` |
| 原程序备份 | `D:\GITHUB\H3LiveChat\releases\backup-20261214-1816\tela.exe` |
| 原 release | `D:\GITHUB\H3LiveChat\releases\director-20261213-live` |
| 完整目录备份 | `D:\GITHUB\H3LiveChat\releases\backup-20261214-1816\director-20261213-live` |
| 校验清单 | `D:\GITHUB\H3LiveChat\releases\backup-20261214-1816\manifest.json` |

原 exe 与备份 SHA-256 均为 `6e06999a1ccecb6f6960ad8ede66b9261f06da21d2baf8893848e6c993fd0176`。验收前后原件、备份和新 release 的 `state/current.json` 均为版本 49，SHA-256 为 `2e98d9e35d53ebaaa5c63a8c264e002ba97ee6d20f02ddaf4a4dea3b63282a3b`。正式用户之后的正常对话仍按原逻辑提交状态。

## 真实对话与交接证据

启动时两个端口都空闲。新 Web 在 8870 使用 `H3_SELFTEST=1`，导演只读写 `state/selftest.json`，以先前实验的虚构成年银发仙女尾帧起步。通过 `POST /api/sessions`、两次 `POST /api/sessions/{sid}/messages` 和播放确认，走真实 LLM、GPU 渲染、下载、发布，再请求一次待机。随后重启 Web 实测 off，再用启动脚本恢复正式状态。始终是同一个 8766 进程。正式 Web 已重新下载第二段，哈希与生成文件一致。

| 轮次 | Tela 任务 | 实际结果 |
|---|---|---|
| 首轮「你好，你觉得今天的风怎么样？」 | `vid_00000094_6aa85d95` | [首段视频](http://127.0.0.1:8870/media/6059b3504dea/0001.mp4)，bootstrap 并导出 430,160 字节。台词「今天的风很轻柔，吹得人很舒服。」ASR 将「得」识别成「的」，严格匹配未通过 |
| 续轮「那我们接下来去哪儿玩呢？」 | `vid_00000189_bbb7b846` | [续段视频](http://127.0.0.1:8870/media/6059b3504dea/0002.mp4)，「去那片发光的森林探险吧。」ASR 匹配。Tela 渲染 3.431 秒，消息到发布约 14.74 秒 |
| 续轮后待机 | `vid_00000246_3bfed639` | 第二段尾码接入，124 帧无声，`continuity=latent` |
| off 回滚 | `vid_00000418_d78250bf` | [像素链视频](http://127.0.0.1:8870/media/f0b87d48a51e/0001.mp4)，引用上一轮 PNG，`canvas=false`、`tail_header=null`、`refs=true`、`first_frame=true` |

对白发布为 320×512、24 fps、100 帧、约 4.17 秒，H.264 与 AAC。四段已完整解码。下列路径相对于新 release `D:\GITHUB\H3LiveChat\releases\latent-20261214-live`。

- [续轮请求](../releases/latent-20261214-live/runtime/6059b3504dea/0002.attempt0.h3.request.json) 有 `_handoff=latent`、`_context`、`_digest`。[实际提交摘要](../releases/latent-20261214-live/runtime/6059b3504dea/0002.attempt0.h3.submitted.json) 记录 HTTP 请求头与画布标记。[会话事件](../releases/latent-20261214-live/runtime/6059b3504dea/events.jsonl) 记录 `handoff_input=latent`。
- 尾码 `handoff-cache/6059b3504dea/0001.tail.safetensors` 与 Tela 按任务下载结果逐字节相同。SHA-256 与第一段 `0001.tail.handoff`、第二段请求及以下日志中的 parent 一致。
- [成片](../releases/latent-20261214-live/runtime/6059b3504dea/0002.mp4) 为 `runtime/6059b3504dea/0002.mp4`，SHA-256 为 `1ef1fa1a9d408224dc2b737f22aba3cde5cc591f7522eb0cae6cda3148d9ebbe`。
- [off 提交摘要](../releases/latent-20261214-live/runtime/f0b87d48a51e/0001.attempt0.h3.submitted.json) 与对应请求保留在 `runtime/f0b87d48a51e/`。
- [Web 验收日志](../releases/latent-20261214-live/runtime/web-8870-20261214-181944.stderr.log) 摘录如下。Tela 运行日志在 `runtime/tela-current.log`，正式 Web 启动日志为 `runtime/web-8870-20261214-182238.stderr.log`。

```text
INFO:     job=vid_00000094_6aa85d95 handoff=latent X-H3-Tail=7 canvas=False refs=True first_frame=True parent=None h3-tail=430160
INFO:     job=vid_00000189_bbb7b846 handoff=latent X-H3-Tail=7 canvas=True refs=False first_frame=False parent=bef6cc77a16472638028a9245a5fb848aa55ea36c01d35333c6b4caa7a55108e h3-tail=430160
```

仓库下 [验收目录](../qa-records/live-latent-20261214) 保存编译日志、启动后健康快照、`check.py`、消息正文、Tela 任务 JSON、ffprobe 结果、`clips.json`、`latent.log`、`off.log` 与五项补丁回归测试结果。真实生成脚本要求隔离状态，正式实例上会拒绝执行。

## 重编与限制

使用实测的 context-18769 [私有 Tela 补丁 `context-18769-tela.patch`](../patches/README.md)，从 `tools/tela-source/v0.5.19/native` 复制到独立的 `tools/live-1214/native` 编译。配套 [完整上线 Web 补丁](../patches/live-latent-web.patch) 已包含 context-18769 Web、默认开启、健康检查、提交摘要和自检隔离，应用目标是原 release 的新副本。不要再叠加实验 Web 补丁。release、构建目录和 QA 数据均为本机文件。

在 `tools/live-1214` 使用 VS 2022 x64、MSVC 14.38、CUDA 12.8、Ninja。构建命令见本机 `compile.cmd`，编译日志见 [build.log](../qa-records/live-latent-20261214/build.log)。

```powershell
cmake -G Ninja -S native -B build -DCMAKE_BUILD_TYPE=Release -DH3_TESTS=OFF -DCMAKE_CUDA_ARCHITECTURES=89
cmake --build build --target h3-cli h3 -j 10
```

CLI 静态链接重编的 h3_engine，另产出共享库。新 release 的 `bin` 同时放置原版 CUDA 运行依赖 `cublasLt64_12.dll` 与 `cudart64_12.dll`。

| 文件 | SHA-256 |
|---|---|
| `bin/tela.exe` | `9f1299e0454df66e3102832b66d5ad6d6892711bf34490099b8566f6778085ca` |
| `bin/h3.dll` | `46c780dd610e30d07d989cd4243555b0a8d5fe11ff32b05263500822b5d2b0a3` |

- **首次接续**。历史输入没有尾码，第一段允许用图起步并导出最后 7 个潜时间步，下一段将末 2 步写入画布并锁定前缀。换镜头、重置或角色外观修改可能重新起步。已有标记但尾码缺失或损坏时拒绝接续，可重开镜头或用 off。
- **身份与接缝**。[历史对照](context-18769.md) 里 latent 的人脸相似度低于单帧，长链可能漂移。此次相邻发布帧的 RGB 平均绝对差为 8.06，转待机为 16.81（0–255）。可能有视觉跳变、短暂重复、口型偏移。两轮样本无法证明长期稳定。
- **资源与兼容**。仅验证 100 和 124 帧单窗。尾码每千段约 430 MB，目录无自动回收，勿删除当前链引用的文件。换权重后另起镜头。新旧 Tela 的版本号相同，若出现尾码下载失败，先核对监听进程路径及 SHA-256。
