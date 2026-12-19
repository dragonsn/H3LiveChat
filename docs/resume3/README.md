# 8870 重连回归修复 · 20261216-resume3

2026-12-16 02:16:45（北京时间）发布到 8870。手机在原浏览器刷新一次即可加载。仅更新发布目录的 static/app.js 和 static/index.html，独立 Web 仍是 PID 109544。两次空闲检查均为 0 个会话、0 个连接，Tela 休眠。画质参数未改，state/current.json 前后 SHA-256 一致。见[发布记录](deploy.txt)。

## 为什么会循环

原会话 cde8f55959ca 在 02:08:08 至 02:09:35 有 84 条服务端 attached，浏览器上报了 82 条 call_attach 和 27 条 HTTP retry。两种计数独立，遥测按 2 秒批量上报。按[浏览器时间](incident.txt)，02:09:12.224、15.229、18.246 都开始了新一轮，每轮 3 次 attach。一次恢复成功到下一次 HTTP retry 仅隔约 1 毫秒。

resume2 的 3 秒播放状态轮询走了可重放写操作的 api()。当同一快照 URL 持续返回 404 或 410 时，api() 先强制恢复，connection.connect() 中的 ensure() 再查同一个 URL 并再次恢复。重放原 GET 仍失败，轮询 catch 又宣布 HTTP 断线。500 毫秒后定时重试导致第三次恢复。每次 attach 都重置播放器和事件游标，即使 revision 保持 27。

[旧版 Chrome 复现](baseline.txt)使用原 SID 的隔离副本，持续为旧快照地址注入 410。加入后 9.5 秒内 attach 从 6 增至 15，出现了相同的中文横幅交替。线上原进程关闭了访问日志，无法追溯手机当时具体收到的是 404 还是 410，也不能确认是哪一层缓存或代理造成。未发现这一轮由 SSE 或语音通道触发重试的证据。

## 修复与验证

- 快照读取通过独立的 readSnapshot() 发出，使用 no-store 和动态查询参数。轮询失败只上报 snapshot_failed，包含 HTTP 状态和 SSE 状态。旧 attachment 或旧流的返回值丢弃。已建立的 SSE 可直接复用。
- SSE 断开、浏览器离线、语音服务报告会话丢失（4404）仍会进入连接恢复。前台命令的 404/410 恢复和重放保留。
- [8870 Chrome 156](live.txt) 使用新测试 SID 962abfa740cd 和静音模拟麦克风，61 秒内 20 次轮询，初始 attach 1 次、额外 0 次，SSE 和 WebSocket 各 1 条，横幅变化 0 次。让该浏览器上下文离线 1.6 秒，离线及退避共记录 3 个 HTTP retry 标记，联网后仅恢复 1 次，两条通道各重开 1 次，无新 attach。之后 13 秒语音块从 559 增至 689。测试 SID 已关闭。[服务端日志摘录](live-server.json)确认总 attach 为 1。
- [旧 SID 隔离测试](old-sid.txt) 从关闭状态恢复同一 SID，核对最近对话和播放器 revision 27。注入三次 410 和一次 503，61 秒内仅首次 attach，0 次重连。主动关闭隔离服务端会话后，重新挂接一次，继续观察 61 秒未再重连，语音块从 613 增至 1222。没有在用户的线上会话里发送测试内容。隔离测试通过后，关闭浏览器时 Windows asyncio 记录了一次连接重置（10054）。进程退出码为 0，[隔离会话日志](old-sid-lifecycle.jsonl)确认已关闭。
- [语音和会话回归](voice.txt) 通过新建、超时后恢复、并发关闭、手动挂断、缺失 SID、消息 410 和恢复 409。语音用录音经过真实 VAD 和 ASR，隔离环境替换回复生成。未验证手机外网隧道。

## 重跑与回滚

- 从仓库根目录使用 `.venv/Scripts/python.exe scripts/test_resume3.py --live`，仅在空闲时创建测试通话。
- 从 runtime 下包含 app、static、characters、runtime/asr 的独立副本运行 `../../.venv/Scripts/python.exe ../../scripts/test_resume3.py --sid <已关闭的副本SID>`。复制会话时带上 events.jsonl、shot.json、closed 和对应尾帧。对未修复的 resume2 副本加 --baseline 复现。
- [补丁](../../patches/resume3.patch)基于 resume2。[部署脚本](../../scripts/deploy_resume3.ps1)核对哈希和空闲状态，支持 -Rollback 回滚和 -CheckOnly 预检。
