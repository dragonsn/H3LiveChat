# 8870 导演变身实测

2026-12-16，`latent-20261214-live`。长对白补丁第 29–30 行和多语言补丁第 26–27 行都保留了旧条款。[固定角色补丁](../../patches/einstein.patch#L93)删除了这段话。之后重新开放换人时，访客描述和渲染提示仍然预设为人类。

[本次补丁](../../patches/transform.patch)把导演、语言、演唱、运镜和时长规则收进同一份英文 SYSTEM。九种语言和口音共用，问候与时长提示通过本轮上下文传入。访客沿用现有 guest 协议，外形由 visual 描述。说话、唱歌、待机和续接均使用 character。保留字段长度、结构和视觉分隔符校验。换角色时丢弃旧画面，首段发布成功后提交新身份。

## 验证记录

- 真实 deepseek-chat 六轮均一次返回有效结果。[中文变猪](pig.json)、[中文变猫](cat.json)、[英文变猪](english.json)、[蓝色茶壶](object.json)、[否定句](negative.json)、[日语加红外套和拉远镜头](outfit.json)。用 `.venv/Scripts/python.exe scripts/verify_transform.py --live` 可复测。
- [部署记录](deploy.txt)显示连续两次零会话、零连接、引擎休眠。Web 独立启动，状态文件哈希未变。[收尾检查](health.json)确认启动器退出且测试会话已关闭。
- [8870 独立实测](live-pig.json)输入「我要你变成猪」，新会话保持默认英语。输出 320×512、H.264 和 AAC，时长 4.17 秒。[实测帧](live-pig.png)显示粉红猪。视频保存在本机同目录 live-pig.mp4。其他五例只检查导演输出和 H3 请求。
- [44 项测试](regression.txt)通过。可用 `.venv/Scripts/python.exe -m unittest scripts.test_transform scripts.test_multilang scripts.test_singing scripts.test_long_dialogue -v` 复测。

线上 releases 目录由 Git 忽略。[部署脚本](../../scripts/deploy_transform.ps1)配合[文件清单](files.json)使用。回滚预检用 `-Rollback -CheckOnly`，实际回滚用 `-Rollback`。已在隔离副本验证七个文件正向及反向应用的哈希。
