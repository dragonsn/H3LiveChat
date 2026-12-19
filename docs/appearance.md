# 8870 预设人物与画面风格

2026-12-16 已在 `releases/latent-20261214-live` 部署。[补丁](../patches/appearance.patch)涉及 6 个文件，[清单](appearance/files.json)记录变更前后的 SHA-256。[部署日志](appearance/deploy.txt)和[上线检查](appearance/postdeploy.json)记录了两次空闲检查、独立 Web PID 12880、当时的预设目录和配置哈希。分辨率仍为 384×640，短对白 3 步，画面编辑 4 步。没有改动引擎设置或 `state/current.json`。

## 身份从哪里来

预设的 `prompt_identity` 包含全名、身份和外貌。短名 `prompt_name` 仍用于称呼与匹配。载入旧会话、切换预设和提交镜头时都从角色库取身份。临时角色保留独立的 `identity` 和 `visual`。两者都不能通过普通镜头编辑覆盖。

`scene`、`lighting`、`style`、`color_grade` 和 `outfit` 分开存储并逐句拼接。切场景时丢弃旧场景的光线，保留风格和调色。爱因斯坦默认深色背景取自现有肖像。

旧 worker 换场景时清空参考图，其他外观编辑切断续接时也可能丢失参考。现在有肖像的预设在外观编辑切镜时回到该角色的肖像，普通续接仍使用上一段的潜变量。[三轮参考图校验](appearance/reference-check.json)显示默认、换风格和换衣的引用文件哈希一致。

## 实测 H3 待机提示词

以下来自[同一会话的三轮记录](appearance/einstein.json)。提示词由真实导演的结构化输出和实际 H3 请求组装函数产生。验证脚本在 GPU 提交前停止，使用占位尾帧测试续接。这些记录可验证输入一致性，不能证明生成视频中的人脸相似度。

**默认**

> The same person. Albert Einstein, German-born theoretical physicist: elderly man with unruly grey-white hair, a thick white moustache, deep-set brown eyes and a deeply lined face. A plain dark background. Same framing. Quiet breathing, subtle shoulder movement, soft natural blinks, relaxed closed lips.

**切换到日剧风格，温暖室内**

> The same person. Albert Einstein, German-born theoretical physicist: elderly man with unruly grey-white hair, a thick white moustache, deep-set brown eyes and a deeply lined face. A cozy living room with a wooden table and a lamp. Soft warm light from a table lamp. Japanese drama cinematography. Warm, soft tones with low contrast. Same framing. Quiet breathing, subtle shoulder movement, soft natural blinks, relaxed closed lips.

## 验证范围

- StraTa 真实调用覆盖爱因斯坦和历史预设。另一次测试模拟主模型连接失败，调用[真实 DeepSeek](appearance/fallback.json)验证兜底。
- [五轮连续测试](appearance/continuity.json)依次单改风格、单换场景、推近相机同时说日语、唱日语短歌、保持沉默。五轮身份一致。
- [53 项回归](appearance/tests.txt)通过。[隔离重连](appearance/reconnect.txt)将测试进程超时设为 3 秒，验证同一会话恢复角色、语言、沉默、动作与历史。线上超时未改。
- [上线代码重放](appearance/replay.txt)读取以上原始导演输出。运行 `.venv/Scripts/python.exe -X utf8 scripts/verify_appearance.py --replay` 可复查。去掉 `--replay` 会重新请求模型并更新记录。
- [补丁正反向校验](appearance/roundtrip.txt)通过。回滚前可在 PowerShell 运行 `./scripts/deploy_identity.ps1 -Appearance -Rollback -CheckOnly` 检查当前版本和空闲状态。
