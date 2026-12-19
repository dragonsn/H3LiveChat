# 8870 换角保留状态与风格切换

2026-12-16 已部署到 `releases/latent-20261214-live`。两次空闲检查均为 0 会话、0 连接、引擎休眠。独立 Web 工作进程 PID 70208，384×640，color-soft-v2。部署前后 `state/current.json` 和 `runtime/engine.json` 的 SHA-256 一致。见[补丁](../patches/role-style.patch)、[文件哈希](role-style/files.json)、[部署日志](role-style/deploy.txt)与[上线检查](role-style/postdeploy.json)。

## 换角前后

[旧版 StraTa 记录](role-style/before-carry.json)中，爱因斯坦已有八个画面字段，切换临时角色后只剩 `{"identity": "Archived guest"}`。原因是服务端每次换角都调用 `initial_fields`。新版只在创建会话时设置默认值。换角从原快照复制八项，用新角色提供身份和体貌，清空旧动作、沉默、姿势和尾帧，再按顺序应用本轮明确编辑。已删除字段不会被下一位角色的默认值补回。旧版已经清掉的内容不会自动恢复。

[新版 StraTa 记录](role-style/carry.json)中的换角前快照，已要求保持沉默。

```json
{
  "scene": "A library with tall wooden bookshelves.",
  "identity": "Albert Einstein, German-born theoretical physicist: elderly man with unruly grey-white hair, a thick white moustache, deep-set brown eyes and a deeply lined face",
  "lighting": "Warm light coming from the left side.",
  "style": "Watercolor painting style.",
  "color_grade": "Low saturation color grading.",
  "outfit": "Wearing a blue suit.",
  "accessories": "Wearing a silver necklace.",
  "eyewear": "Wearing round glasses.",
  "hat": "Wearing a black top hat.",
  "active_action": "Remain silent with relaxed closed lips.",
  "active_action_silent": true
}
```

“切换成临时角色”后，8 项原值逐字保留，沉默解除。

```json
{
  "eyewear": "Wearing round glasses.",
  "hat": "Wearing a black top hat.",
  "outfit": "Wearing a blue suit.",
  "accessories": "Wearing a silver necklace.",
  "scene": "A library with tall wooden bookshelves.",
  "lighting": "Warm light coming from the left side.",
  "style": "Watercolor painting style.",
  "color_grade": "Low saturation color grading.",
  "identity": "Archived guest"
}
```

同一会话切到动漫、切回写实，再说“变成一条蛇”。`a snake` 是物种名，外形在 guest.visual 里。身份字段之外的 8 项仍在。

```json
{
  "eyewear": "Wearing round glasses.",
  "hat": "Wearing a black top hat.",
  "outfit": "Wearing a blue suit.",
  "accessories": "Wearing a silver necklace.",
  "scene": "A library with tall wooden bookshelves.",
  "lighting": "Warm light coming from the left side.",
  "style": "Photorealistic live-action style.",
  "color_grade": "Low saturation color grading.",
  "identity": "a snake"
}
```

## 风格切换复测

预设使用爱因斯坦，临时角色使用原创画家林月岚。切成日式卡通风格再换回写实，角色和体貌应逐字保持。组合输入先切换到虚构演员沈云栖并改为动漫风格，再换回爱因斯坦并改为水彩。比较每轮首段请求和待机状态。

以下是旧版本的验证范围，前文已将旧角色姓名替换为匿名标记。新版用例需要重新录制才能重放。

## 验证与范围

- [16 轮 StraTa 实测](role-style/verification.txt)使用 qwen3.8-flash-next-iq3_s。取原生 worker 的 H3 请求并在生成前停止，使用占位尾帧和肖像路径。确认文本和状态，未核验实际视频、参考图对风格的影响或面部相似度。
- [上线目录重放](role-style/replay.txt)与实测摘要逐字一致。[57 项自动化测试](role-style/regression.txt)覆盖换角、语言、相机、沉默、唱歌、换装和会话恢复。另有[两条历史导演记录重放](role-style/guest-regression.txt)、[换装重放](role-style/wardrobe-replay.txt)和[隔离超时重连](role-style/reconnect.txt)。测试超时仅在隔离进程设为 3 秒。
- 重放命令为 `.venv/Scripts/python.exe -X utf8 scripts/verify_role_style.py --replay`。回滚可用 `./scripts/deploy_identity.ps1 -RoleStyle -Rollback`，脚本会检查文件版本、监听进程归属、会话和引擎状态。
