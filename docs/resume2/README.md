# 8870 重连修复 20261216-resume2

2026-12-16 北京时间，独立 Web 已部署。补丁在 `patches/resume2.patch`，发布和回滚分别使用 `scripts/deploy_resume2.ps1` 与 `scripts/deploy_resume2.ps1 -Rollback`。脚本核对文件哈希、监听进程、活跃会话和连接数。线上状态见 [deploy.txt](deploy.txt) 和 [health.json](health.json)。

## 故障定位

- 原 SID `cde8f55959ca` 的 events.jsonl 和 hangup.jsonl 显示，01:54:34 因 300.61 秒无操作超时，01:55:28 恢复，01:55:30 收到 client 挂断，距最近活动 2.77 秒。该记录无法区分离页和手动挂断。01:55:34 再次恢复，第 24 和 25 轮发布视频。02:03:11 最后一次因 300.14 秒无操作超时。
- 原进程使用 --no-access-log，web-8870-20261216-014759.stderr.log 没有相应 HTTP 状态或异常。02:03:24 在已关闭的原会话上只读查询 [返回 410](closed.txt)。历史请求状态无法追溯，无法证明当时的 client 挂断由哪个浏览器动作触发。新版在 hangup.jsonl 中记录挂接成功、关闭进行中和恢复失败的状态码。
- 将隔离会话最后活动时间推至超时前 1 秒，以静音麦克风 Join，启动原有超时检查。旧版 [Call ended](before.txt)，新版 [online / Listening](deadline.txt)。旧版 Join 和语音握手没有刷新活动时间，且 410 会直接挂断。新版在申请麦克风前和建立语音连接时续期，保留 300 秒空闲释放。
- 当前连接收到 404 或 410 时优先恢复，关闭尚未清理完毕的 409 短暂重试。找不到可恢复记录时新建。后台预取无法挂断当前连接。SSE 立即发送注释行，客户端可跨页恢复。手动挂断和挂断指令仍生效。

## 实测

- [8870 Chrome 端到端](live.txt) 使用测试 SID `cadb9e617f5b` 和录音麦克风。新建和主动挂断后重开都识别了语音、收到并播放至少一段有声视频。关闭后快照 410，重开同 SID 的 resume 和 SSE 均 200。首轮主模型 35 秒超时并切到备用模型，通话保持正常。测试完成后无活动会话，渲染服务休眠。
- [原会话的隔离副本](isolated-sid.txt) 只复制 events.jsonl、shot.json、closed 和尾帧到临时目录。localStorage 写入原 SID，恢复中文和画面版本 30，SSE 从 894 开始，录音经过 VAD 和 ASR 到达测试接收函数。未在用户会话生成测试回复。
- [隔离 Chrome 测试](voice-final.txt) 运行实际超时检查，通过调整测试会话的最后活动时间加速。另测了客户端关闭、失效 ID、注入 410 和 409。[对话和角色恢复](history.txt)、[空闲释放](watchdog.txt) 和 [挂断](hangup.txt) 通过。隔离测试替换回复生成函数，线上测试使用真实生成服务。
- 在仓库 runtime 下的临时副本准备 app、static、characters、runtime/asr 后，从该副本运行 `../../.venv/Scripts/python.exe ../../scripts/test_resume2.py`，加 `--deadline` 复测静音 Join。线上冒烟测试为 `.venv/Scripts/python.exe scripts/test_resume2_live.py --live`，仅空闲时执行。
- 未验证外网代理和用户真机麦克风。未变更画质、模型路由和 state/current.json。
