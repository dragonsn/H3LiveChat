# 8870 一键回退

在 D:\GITHUB\H3LiveChat 仓库根目录，用 PowerShell 7 运行。

```powershell
pwsh -NoProfile -File .\docs\unified-20261217\deploy_unified.ps1 -Rollback
```

回到本轮之前的 8870 版本，恢复原来的世界相机逻辑和仅固定内置人物自动重锚的策略。「立即重绘」、原生 split 和原有启动项仍在。请使用上面的命令，早期的 deploy_reanchor.ps1 对应更早版本。重新正向切换可去掉 -Rollback。只做检查时加 -CheckOnly。

- 脚本验证 8870 进程归属、活跃会话数为零、Tela 已休眠、无占用连接、预期版本以及 [12 个发布文件](files.json) 和 [3 个配套测试](qa-files.json) 的来源和目标哈希。实际切换前再次核对。忙碌或文件被改动会停止，不主动挂断他人的通话。重启失败时在安全条件下自动还原来源侧并重启。
- 保留 C:\H3lab048\unified1217\backup 和 stage，以及本目录的脚本和清单。原内容按文件保存，不复制用户历史。每次实际切换前另外在 protected-时间戳 目录保存 engine.json 和 current.json，检查切换前后 SHA-256，不覆盖配置或状态。回退不删除已经生成的媒体。
- [离线演练记录](roundtrip.log) 在独立副本实际安装、校验、回退、校验。线上只做回退检查，避免额外中断。可通过 -Rehearse 重复副本演练。
- [发布差异](release.patch) 与 [测试差异](tests.patch) 供审阅。部署和回退使用文件快照。生成及实验脚本针对部署前基线与本机工具目录，不能用来替代回退命令。
