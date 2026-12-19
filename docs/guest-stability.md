# 8870 临时角色身份保持

2026-12-16 已部署到 `releases/latent-20261214-live/app/conversation.py`。可查看[变更补丁](../patches/guest-stability.patch)、[文件哈希](guest-stability/files.json)、[部署记录](guest-stability/deploy.txt)和[上线检查](guest-stability/postdeploy.json)。独立 Web 工作进程为 34212。分辨率为 384×640，后处理为 color-soft-v2，默认、短对白和续接步数依次为 4、3、4。引擎配置和 `state/current.json` 的 SHA-256 均与变更前一致。

## 行为

- SYSTEM 和 guest schema 将人名、已知国籍与职业放在 `identity`，将稳定体貌放在 `visual`。性格和说话方式放在 `persona`，场景、服装、风格、灯光和调色分别由镜头字段管理。动物和物体继续用物种或物体名称。
- 只改画面时模型应返回 `target=keep`。若模型在画面编辑中重新发出 guest，同一全名可跨显示名匹配，保留原有档案和续接信息。更换不同姓名的角色仍会切换。未要求调色时，guest 风格编辑沿用已有调色。
- 字段分离通过提示词和现有结构化状态实现。没有引入内容过滤或姓名表。未增加根据公众人物姓名复刻真人动画的功能。

## 实测范围

历史姓名路由测试从同一动物角色发起 8 次切换，在主服务和模拟主服务断连后的备用服务各跑一遍。16 次都替换了原角色。仅核对身份文字和预设或访客路由，未验证肖像。当前例子见[虚构访客](guest-visual.md)。

[StraTa](guest-stability/primary.json) 和 [DeepSeek](guest-stability/fallback.json) 各完成 7 轮。猪切换为原创画家林月岚后，日剧风格和温暖室内只新增 `style`、`scene`、`lighting`，蓝衬衫只新增 `outfit`。后续推近相机并说日语、日语唱歌、沉默，都保留同一段身份和体貌。按各自会话逐字比对，两个模型首次生成的用词有差异。首轮开发测试曾在换装时遇到台词校验失败，最终两条路径均通过。

[五个原创 guest 的完整 H3 请求](guest-stability/examples.json)覆盖同轮换人、场景和换装。五组身份和外形都与服装、场景分开。最后一组模型额外补写了未指定的花园背景和部分体貌，说明首次选角仍有模型推断。全部提示词测试都在提交 GPU 之前停止，续接使用占位尾帧，不能据此判断视频帧中的人脸一致性。

## 回归与复查

[54 项自动化测试](guest-stability/regression.txt)覆盖身份、语言、镜头、沉默、唱歌和变形。[超时重连](guest-stability/reconnect.txt)在隔离副本将超时临时设为 3 秒。[两份 guest 的重连结果](guest-stability/guest-reconnect.txt)确认角色档案、场景、服装、日语和沉默状态均恢复。

在仓库根目录执行以下命令可读取现有记录并[重放请求](guest-stability/replay.txt)。移除 `--replay` 会重新调用两条模型路径并更新对应记录。

```powershell
.venv/Scripts/python.exe -X utf8 scripts/verify_guest_stability.py --replay
```

需要回滚本次改动时，运行 `./scripts/deploy_identity.ps1 -GuestStability -Rollback`。脚本会检查空闲状态、文件哈希和 Web 进程归属。
