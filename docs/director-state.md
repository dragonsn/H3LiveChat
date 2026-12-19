# 导演层持续动作

四轮 H3 出片验收通过。角色跳舞时回应了“你好”，接着改为原地跑，收到“停下”后站定。改动在[发布补丁](../patches/director-state.patch)和隔离副本 `releases/director-state/`，尚未上线。

## 应用与启动

目标是 `releases/director-20261213-live`。该目录含 Hermes 的 `director.plan()`、`state/current.json` 和“导演提示词”面板。仓库根目录的 `app/` 使用另一套协议。Git 忽略 `releases/`，所以用补丁交付八个源文件的差异。补丁不含状态、缓存、角色素材或服务配置。

由操作者在仓库根目录执行以下一次性部署。先预检再停止旧 Web。任何一步失败都应暂停，保留原状态。8766 保持运行。

```powershell
Set-Location D:\GITHUB\H3LiveChat
$web = 'releases/director-20261213-live'
git apply --check --directory=$web patches/director-state.patch
if ($LASTEXITCODE) { throw '补丁与当前版本不匹配，请检查差异' }
powershell -NoProfile -File "$web/Stop-Web.ps1" -Port 8870
if ($LASTEXITCODE) { throw 'Web 未安全停止' }
git apply --directory=$web patches/director-state.patch
if ($LASTEXITCODE) { throw '补丁未应用' }
powershell -NoProfile -File "$web/Start-Web.ps1" -Port 8870
```

以后可从仓库根目录执行 `powershell -NoProfile -File .\releases\director-20261213-live\Start-Web.ps1 -Port 8870`。打开 [本机页面](http://127.0.0.1:8870)，展开“导演提示词”。不要把测试目录的 `state/` 或 `runtime/` 复制到线上。

## 状态规则

模型读取当前快照及用户指令，每个 shot 必须给出 `action_mode` 和布尔值 `conflicts_active`。首段比较 `current.active_action`，同一回复的后续段比较上一段计划后的状态。持续性、停止意图和兼容性都由模型判断。代码只按结构化字段执行，不扫描用户用词、台词或动作描述。

| 模型决定 | 当段 H3 画面 | 提交后保留 |
| --- | --- | --- |
| `keep` | 继承原动作，可同时聊天、运镜或更新外观 | 原动作不变 |
| `once` 且兼容 | 原动作和新增动作同时出现 | 只保留原动作 |
| `once` 且冲突 | 先移除旧动作，只做一次新动作 | 无持续动作，旧动作不再恢复 |
| `ongoing` | 使用新动作的英文名称和描述 | 新值覆盖唯一的 `fields.active_action`，即使模型标为兼容也不追加第二份 |
| `silence` | 保持闭口，无台词标签，`audio=none` | 同一个动作槽保存沉默描述，附加 `fields.active_action_silent=true` 控制无声输出 |
| `stop` | 放松、呼吸、眨眼，可口头回应。若台词为空，只有本段无声 | 删除动作及沉默标记，续接段回到自然呼吸 |

- **非冲突补充**。兼容的附加静态姿势用原有 `changes.pose` 单独保存。新持续运动取代旧姿势。如果模型把两个兼容动作合写为一个新的持续动作，则整体替换。停止只清动作槽和沉默标记，独立的外观、场景、姿势等字段仍按原规则更新。
- **跨段与兼容**。原有 `active_action` 字符串可直接继承，无迁移或过期时间。`version`、`preset`、`fields`、`tail`、重置、换身份及换预设的语义不变。模型不能通过 `changes` 写内部动作字段。无效结构沿用一次纠错，仍失败则不提交。每段发布成功后才按版本原子提交，取消或过期的请求不能覆盖新状态。
- **沉默**。继承沉默时，即使模型又给了台词，代码也会去掉台词并跳过音频存在性检查及语音识别，保留画面质检。停止、冲突清除或替换该动作后删除沉默标记。正常有声段仍检查音轨。
- **面板来源**。首段和同轮续段按播放段号读发布时的提示词与快照，H3 续接和待机段随视频返回相同信息，缓存命中也带来源。面板显示本段写入、继承快照或无动作，以及一次性、冲突和停止决定。旧片段缺少来源时标为未记录。浏览器本地尾帧过渡没有新 H3 请求，沿用上一段信息。

## 四段连续实测

2026-12-14 00:14（上海时间），局域网 `qwen3.8-flash-next-iq3_s` 和已运行的 8766。隔离会话 `e189e0b207cd` 从空快照开始，使用虚构成年角色小岚。首段文生视频，其余三段沿用前段尾帧。四次模型调用都一次通过。所有原片均为 320×512、有音轨。第二段按现有短段配置请求 100 帧，H3 输出 107 帧，发布为 100 帧，其他原片各 124 帧。

| 段与输入 | 模型判断 | 落盘状态 | 抽帧观察 | 原始证据 |
| --- | --- | --- | --- | --- |
| 1 持续开始跳舞 | `ongoing`，无冲突 | v1 写入 Dancing | 手臂大幅摆动，脚步随节奏移动 | [原片](../evidence/director-state-20261214-001427/runtime/e189e0b207cd/0001.attempt0.h3.mp4) · [提示词和快照](director-state/01.json) |
| 2 你好 | `keep`，无冲突 | v2 与 v1 的动作逐字一致 | 问好时继续摆臂和侧移 | [原片](../evidence/director-state-20261214-001427/runtime/e189e0b207cd/0002.attempt0.h3.mp4) · [提示词和快照](director-state/02.json) |
| 3 开始跑步 | `ongoing`，冲突 | v3 仅剩 Running | 改为交替抬膝、前后摆臂 | [原片](../evidence/director-state-20261214-001427/runtime/e189e0b207cd/0003.attempt0.h3.mp4) · [提示词和快照](director-state/03.json) |
| 4 停下 | `stop` | v4 `fields={}` | 开头承接抬膝，随后落脚站定 | [原片](../evidence/director-state-20261214-001427/runtime/e189e0b207cd/0004.attempt0.h3.mp4) · [提示词和快照](director-state/04.json) |

每份 JSON 的 `responses` 是模型原文，`before` 和 `snapshot` 是提交前后完整快照，`panel.prompt` 与 H3 实际提交文本逐字比对一致。`source` 相对于[实测目录](../evidence/director-state-20261214-001427/)，附任务 ID 和原片 SHA-256。`successor_prompt` 是按该段快照调用正式待机函数得到的下一段提示词。前两次带舞蹈，第三次带跑步，第四次为安静呼吸。这四个额外待机请求只组装和校验提示词，未另行出片。

[补测记录](director-state/supplement.json)使用同一局域网模型，仅验证语义和请求组装。“一直坐着”返回 `ongoing`，“点一下头”返回兼容的 `once`，坐姿保留。“从现在开始保持沉默”返回 `silence`，随后“你好”返回 `keep`，两次均生成 `audio=none` 请求。“可以说话了”返回 `stop`，恢复有声。

四段原片生成后，候选版补充了沉默上下文、无台词停止、入参校验、静默段画面质检和面板切段刷新。用最终代码在隔离环境重放了四段模型输出，并核对原片哈希。提示词、状态和来源与记录一致。面板还用模拟播放器验证了切段、旧请求迟到和尾帧过渡，未连接线上浏览器。

## 复核

前两条只用 CPU，在临时目录验证补丁。第一条的 12 项测试覆盖结构校验、一次性叠加与冲突、连续分段、姿势、沉默、重置、缓存和面板来源。第二条逐段重放模型原文，核对原片哈希、提交提示词、面板、快照及后继提示词。第三条仅供需要重新出片时使用，会调用局域网模型和 H3，写入新的隔离证据目录。

```powershell
.\.venv\Scripts\python.exe -B scripts/test_director_state.py -v
.\.venv\Scripts\python.exe -B scripts/verify_director_state.py evidence/director-state-20261214-001427
# 仅在需要重新出片时执行
.\.venv\Scripts\python.exe -B scripts/accept_director_state.py --render
```
