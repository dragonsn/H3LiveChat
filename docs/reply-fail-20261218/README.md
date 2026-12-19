# 持续动作没有回复 · 2026-12-18

## 当前版本 · 02:50:23 已上线 8870

按用户补充要求，模型输出先在本地修复，再按原有镜头契约检查。**12 份最初的失败样本中，10 份无需再请求模型。其余 2 份连动作正文都是中文，各重试一次翻译成功。12 份均保留了台词和持续动作。** 这次新增了服务端降级行为，前端、提示条和历史展示没有改动。

|复现输入|最初版本通过|当前版本重放旧首答|当前版本重新请求模型|
|---|---:|---|---|
|你持续放大招|0/8|8 份本地修复|8/8 首答成功|
|你和机器人持续战斗|0/4|2 份本地修复，2 份模型自纠|4/4 首答成功|

[现场事件](incident.json)只保留最终异常，没有原始 SSE。表中旧首答来自第一轮[同上下文复现](before.json)。[本轮注入和修复原文](flex/repair.json)中第一条调用为注入数据，只有出现第二条才实际请求模型。[本轮新请求原文](flex/after.json)来自同一 DeepSeek 模型。两组 24 轮均得到非空台词、`ongoing` 和英文 `active_action`，没有进入兜底。验收到 H3 请求构造、回复队列和后续待机动作。没有在用户会话发送指令或新生成视频。

### 具体容错策略

|问题|处理|
|---|---|
|动作名缺失、非英文或重复|保留可用英文动作，省略可选标签。明确的 once / ongoing 只有动作名时，用它作为动作正文继续校验。|
|keep 带动作，模式大小写、拼写或分隔符不规范|按明确动作恢复 once 或 ongoing，单镜头结合持续语义判断。只在模型已给动作时使用持续提示，不凭一句提及生成新动作。无动作的 keep 清除冲突标志。stop / silence 优先于多余动作字段。|
|单镜头持续动作被写成世界任务|把单个 ongoing 误标的 goal 归回世界内 keep，避免强制补出任务结局。真实入场和多镜头任务继续检查时长与世界信息。|
|JSON 外层代码围栏、大小写、额外键、单对象镜头、字符串布尔值和数字、时间格编号跳号|按字段契约归一化，时间格按数字排序并保留台词。缺少部分决策时沿用当前角色和语言，涉及实际变更仍需合法决策。|
|重复或未知编辑、排版标点、换行|同一字段取最后一个文本值，丢弃未定义字段，空值 null 不删除既有设置。统一视觉字段标点和空白，保留台词原文。|
|有动作或镜头指令但没有对白|允许该镜头无声演出，不设置持久静音。字幕可能为空，仍会正常排入表演队列。|
|正文无法直接修复、角色或语言矛盾、世界信息残缺、无效 JSON|先给模型一次带字段错误的修复机会。仍失败或修复请求超时，提取第一条能通过渲染校验的台词，以当前角色、语言和世界继续。放弃错误计划的改装、切人、切世界、重置等写入。|
|完全无可用台词|中文使用「嗯。」等短回应，其他语种按当前语言选择。无活动动作时加一次轻微点头，有活动动作则沿用。已有静音不补说。逐字模式不编造台词。|

对不能判断的错误，不保证恢复原动作语义。普通对白降级可能只保留多镜头中的第一条可用台词。请求刚开始即发生网络故障仍走既有供应商回退和错误处理。用户打断、版本变化、角色归属不匹配时不会排入过期回复。仍检查 H3 台词标签、分窗符、音画一致性、帧数、语言及持久状态。新增时间线 `director_normalized` 和 `director_degraded`，后者按 `dialogue` 或 `reaction` 区分降级。被拒的候选输出仍记入非静态目录。单看 `director_rejected` 不能再推断整轮失败。

### 复核、发布与回退

- [专项脚本](../../scripts/test_reply_fail.py)在[隔离副本](flex/targeted.txt)及[部署代码](flex/post-test.txt)均通过 12/12，覆盖过期回合、重试超时、既有静音、空动作和错误状态隔离。
- [单字段变体脚本](flex/check_variants.py)对一份可用计划的 24 个位置分别替换 16 种值，两次都返回同一个变体。[384 例](flex/variants.txt)中 34 例直接通过，77 例本地归一化后通过，247 例保留对白，26 例使用简短反应。没有整轮抛错。此项测容错路径，不代表 384 个动作语义正确或线上错误分布。
- [144/144](flex/reg144.txt)、[121/121](flex/reg121.txt)按原测试 ID 运行，两套有重叠。[世界回放 43 步](flex/world.txt)含 3 次恢复。[Chrome 世界播放](flex/world-browser.txt)流式与原生各 4 段。[v2](flex/v2.txt)、[Qwen3 听写](flex/v2-qwen.txt)、[SenseVoice 听写](flex/v2-sensevoice.txt)通过。
- [本轮增量补丁](flex/release.patch)基于 02:37 的第一版，只修改发布目录的 `app/conversation.py` 和 `app/director.py`。[指纹](flex/manifest.json)与实机一致。[部署记录](flex/deployment.txt)显示 02:50:03 和 02:50:10 两次零会话、Tela 休眠、占用连接为 0，02:50:23 新 Web 就绪，PID 23516。63 个受保护文件哈希一致。保留了当时用户会话的 `debug.steps=8`，引擎配置 SHA-256 为 `9284A75EDD2C0022056035FB053BDBD6949965F4D8CF02EC16D4BAD28905F35B`。
- 本次实际备份为 `runtime/reply-fail-20261218/deploy/82261c84f35b4a12ae3c5c4a80594281/backup/app`。已验证[反向预检](flex/rollback-check.txt)，未在线执行回退。以下第二条恢复到 02:37 版，仅在确认空闲后重启。若需完整撤销两次发布，先回退本轮，再用下文第一版的回退命令。

```powershell
pwsh -NoProfile -File scripts/deploy_reply_fail.ps1 -Flex -Rollback -CheckOnly
pwsh -NoProfile -File scripts/deploy_reply_fail.ps1 -Flex -Rollback
```

02:51 的一次健康探测中，上游模型列表返回了空错误信息，随后[连续三次复查](flex/health.json)均为 `llm.ok=true`。该探测请求的是 `/models`，不生成导演计划。

复现脚本沿用下文的 `reproduce.py`，本轮 `--src` 指向 `runtime/reply-flex-20261218/after`。离线专项可直接运行 `.venv\Scripts\python.exe -B -m unittest -v scripts.test_reply_fail`。变体检查需把 `H3_TEST_RELEASE` 指向该隔离副本后运行 `flex/check_variants.py`。

---

## 第一版排查记录 · 02:37

下文为首次修复当时的结果和建议。补充要求下的自动归一化及服务端降级以上文为准。

**8870 已于 02:37:56（上海时间）上线。** 在旧版隔离副本上，三个现场输入各重放 4 轮，12 轮均校验失败，重试逐字重复。新版 12 轮均在首答给出非空台词、`ongoing` 和英文动作。把旧版的 12 份失败首答逐条注入新版，再让真实模型自纠，12 轮也都通过，原台词全部保留。未修改 UI、补说台词或重播旧动作。

## 现场能确认什么

[原始事件与时间线摘录](incident.json)来自 `releases/latent-20261214-live/runtime/cde8f55959ca/events.jsonl` 和同一发布目录的 `runtime/pipeline_timeline.jsonl`。下表为上海时间，token 数按首答、重试排列。

|时间|rev|识别文字|输入 token|输出 token|
|---|---:|---|---:|---:|
|12-17 22:38:13|338|你和机器人持续战斗|6059 / 6263|185 / 185|
|12-18 02:23:59|367|你持续放大招|6040 / 6218|159 / 159|
|12-18 02:24:39|368|你持续放大招|6040 / 6214|155 / 155|

三轮的 `director_retry` 只记了异常类 `ValueError`。**第二次失败的详细原因保存在会话事件 `direction_or_reply_failed.reason`，三次均为 `ValueError('Visual instruction must be plain English')`。** 随后是 `error stage=reply` 和 `generation_done`，没有 `direction` 或 `reply_delta`。在后台进入渲染队列之前，导演计划就被拒绝了。随后 rev 339「你和机器人战斗」被接受为 `intent=scene`。

旧版 `_call_once` 在内存中拼接 SSE 的 `delta.content`，只给时间线写入调用元数据。现场没有找到这六份响应正文或 SSE 存档。不能用相同 token 数证明正文相同，也不能逐次断言历史上究竟是哪个字段。下文原文是**隔离复现**取得的模型输出。

## 定位到字段

[复现脚本](reproduce.py)按每次用户消息之前的事件重建镜头、角色、最近已发布的两轮对话、最新设置里的「默认」和已固定的中文语言状态。rev 338 取第 485 段，rev 367 和 368 取第 653 段。失败回合不进入已发布历史。使用旧发布版的 `prepare`、系统提示和 schema，调用同一个 `deepseek-chat`，JSON 模式、SSE、temperature=0、关闭思考。首答输入 token 分别为 6059、6040、6040，与线上记录一致。新版本每次输入增加 175 token。未调用线上会话接口或启动 GPU。

|输入|旧版两次均失败|新版首答通过|旧版首答注入新版，重试通过|
|---|---:|---:|---:|
|你持续放大招|8/8|8/8|8/8|
|你和机器人持续战斗|4/4|4/4|4/4|

12 份旧版首答有 8 种不同正文。全部选择 `world.op=keep`、`action_mode=ongoing`，有台词也有动作。**10 份首先触发 `english(shot['action_name'])`，另 2 份机器人指令的 `action` 和 `action_name` 都是中文，先在 `english(shot['action'])` 报错。** `apply_action` 按此顺序校验，要求可打印 ASCII 且没有尖括号和竖线。样本中 `conflicts_active=true` 对 `ongoing` 合法。旧重试已附原 JSON 和笼统的错误文本，未说明哪个字段要翻译，12 次返回均与各自首答逐字相同。

这两个上下文有稳定的触发倾向。生成内容有变化，错误仍重现。导演请求没有传 seed，客户端的 seed 只给视频渲染使用，更换它无法控制这一步。样本不足以证明所有带「持续」的指令都会失败。

### 复现原文

[旧版 24 次返回](before.json) · [新版 12 次首答](after.json) · [注入与真实自纠 12 对](repair.json)。每个 `calls[].raw` 都保留拼接后的原始模型响应字符串。`repair.json` 每组第一条是注入的旧版响应，第二条来自真实请求。

「你持续放大招」旧版样本，字段顺序和内容保留。

```json
{"world":{"op":"keep"},"role":{"target":"keep","use_default_language":false},"language":{"switch_language":false,"target":"zh","ui_language":"zh","pinned":true,"switch_only":false},"requested_seconds":0,"shots":[{"vocal":"speech","reply":"风雷不息，剑意长鸣。","action_mode":"ongoing","conflicts_active":true,"action_name":"持续释放元素爆发","action":"The player stands planted on the cliff, both hands gripping the long steel sword as she sweeps it in wide arcs; wind and lightning spiral around her body and surge outward toward the Hilichurl, her armored boots braced against the stone.","camera":"","reset":false,"changes":[]}]}
```

「你和机器人持续战斗」旧版样本，两处都要翻译。

```json
{"world":{"op":"keep"},"role":{"target":"keep","use_default_language":false},"language":{"switch_language":false,"target":"zh","ui_language":"zh","pinned":true,"switch_only":false},"requested_seconds":0,"shots":[{"vocal":"speech","reply":["它又站起来了，别停火！","我绕到车后，引它过来！","趁现在，打它的关节！"],"action_mode":"ongoing","conflicts_active":true,"action_name":"持续与终结者交火","action":"玩家在湿滑街道上边后退边举枪射击，侧身绕向废弃警车作掩体，枪口始终对准前方逼近的金属机器人，脚下溅起雨水。","camera":"","reset":false,"changes":[]}]}
```

## 修复范围

8870 从 `releases/latent-20261214-live` 加载代码。仓库根目录的旧 `app` 不参与本次服务。发布目录由 Git 忽略，保留[可逆补丁](release.patch)、[文件指纹](manifest.json)和[部署脚本](../../scripts/deploy_reply_fail.ps1)。

- `app/conversation.py` 在提示词和 JSON Schema 字段说明中区分台词与视觉字段。无终点的持续动作使用 `ongoing`，世界内保持当前世界。动作名称和动作描述均需英文，台词保持用户所选语言。没有按用户关键词分流。
- `app/director.py` 给视觉校验标上具体字段。新版重试例如 `shots[0]: action_name must be printable ASCII English without < > |. Translate all visual fields, including action_name. Keep reply in the requested language.` Schema 异常也附 JSON 路径。重试仍只有一次，完整重新校验。没有去掉非法字符、丢弃字段或接受空动作。
- 时间线在首次失败和最终拒绝时分别记 `director_retry`、`director_rejected` 和 `attempt/reason/detail`。仅被拒的模型正文异步写入发布目录下 `diagnostics/director/<会话ID>.jsonl`，含 revision。该目录位于 `/media` 挂载范围外。原始响应可能含台词，未将其放进浏览器可见的性能记录。现有日志没有自动到期清理。

## 验收与边界

- [专项测试](../../scripts/test_reply_fail.py)在[隔离副本](targeted.txt)和[部署代码](post-test.txt)均 5/5。通过 `server._reply` 检查队列、分段 H3 提示和待机动作连续性。非法模式、空动作、非英文、分隔符、冲突的 keep 等仍被拒绝。连续失败没有入队或写入镜头状态，两次诊断都可查。
- 原回归按测试 ID 运行，[144/144](reg144.txt) 和 [121/121](reg121.txt)，两套有重叠。[世界状态回放](world.txt) 43 步，含 3 次恢复。[世界浏览器回放](world-browser.txt) 使用已有 4 段视频，流式和原生路径均按序完成。
- 验收期间另一项世界播放发布更新了静态文件。首次 v2 构建时工作区的 `client.patch` 已领先于当时线上 `app.js`，因上下文不符未能应用。在隔离副本匹配旧版构建补丁后，[旧版 v2](v2.txt)、[听写](v2-qwen.txt)和[自动回退](v2-dictation.txt)通过。再用与本次部署时线上指纹一致的新版静态文件和原测试，验证了 [v2 浏览器](v2-world.txt)、[Qwen3 听写](v2-world-qwen.txt)和 [SenseVoice 听写](v2-world-sensevoice.txt)。本次部署未覆盖前端。
- 两条新指令验证至导演输出、实际回复队列及 H3 请求构造。未在真实用户会话发消息或生成新视频。模型有时仍为机器人战斗写多行对白，动作持续性通过 `active_action` 维持。这里未评估新视频的美术效果。

在仓库根目录可离线运行 `.venv\Scripts\python.exe -B -m unittest -v scripts.test_reply_fail`。要重新请求模型，使用下列命令。需保留源会话日志、项目配置的 DeepSeek 密钥及本机的隔离副本，输出会随上游变化。

```powershell
$lab = 'runtime/reply-fail-20261218'
$probe = 'docs/reply-fail-20261218/reproduce.py'
& .venv\Scripts\python.exe $probe --src "$lab/before" --repeat 4 --out "$lab/old-check.json"
& .venv\Scripts\python.exe $probe --src "$lab/after" --repeat 4 --out "$lab/new-check.json"
& .venv\Scripts\python.exe $probe --src "$lab/after" --inject docs/reply-fail-20261218/before.json --out "$lab/repair-check.json"
```

## 8870 发布与回退

[部署记录](deployment.txt)显示 02:37:33 和 02:37:41 两次 `active_sessions=0`、Tela 休眠、活动连接数 0。只重启 Web，PID 20172 → 81272。02:37:56 服务就绪，384×384，DeepSeek 健康。首页、v2 和主 JS 的 HTTP 响应哈希与磁盘一致。除两个补丁文件外，本次切换前后核对的 63 个文件哈希一致，包括全部 state、静态文件、其他应用 Python 文件、启动入口和原生二进制。

**发布后另有一次设置变化。** [02:40:58 只读复查](followup.json)确认 02:38:01 反向预检时全部 63 项仍一致，验收脚本在 02:38:40 结束。原会话 02:39:21 恢复，02:39:46 `runtime/engine.json` 的 `debug.steps` 从 4 变成 8，另 62 项仍一致。只在内存中把该值换回 4 即得到部署原哈希。日志未标明操作者，保留了当时在线会话的设置，未写回。下表记录发布时刻。

|文件|切换前后 SHA-256|
|---|---|
|runtime/engine.json|9BD2768B020ABE6F2B1BAD1597ECE662B0AE7B645B23B7F62F06F2768E93B986|
|state/current.json|C039A9E0ADB9B62C8AF7D2906058C9BAEE01FA30FCBE0F7C283E96DA2815CBD4|
|bin/tela-live7-split.exe|0B40E14719FB676A8E0CB92F91FDAED09CBBF333E21B1044B1D081921EBEDA29|

实际备份在 `runtime/reply-fail-20261218/deploy/5c5e8d6b43a74f4c90f7d7cd9dba4303/backup/app`。已经在临时目录验证正反向补丁逐字节还原，线上[反向预检](rollback-check.txt)通过，未执行实际回退。需要回退时在仓库根目录用 PowerShell 7 运行，第二条会在两次确认空闲后重启 Web。文件版本不匹配会停止。

```powershell
pwsh -NoProfile -File scripts/deploy_reply_fail.ps1 -Rollback -CheckOnly
pwsh -NoProfile -File scripts/deploy_reply_fail.ps1 -Rollback
```

## 静默空白回合的建议

只在最终失败且该回合仍有效时，在聊天记录的识别文字旁显示轻量的「未演出 · 重试」。不弹窗，不打断待机，不写入角色对白。用户主动重试时按当前世界重新生成，已经取消或被新指令替代的回合不显示。自动复用上一段可能重复已结束的动作，「我试试」也可能打破静音或暗示指令已执行。这次没有改动该行为。
