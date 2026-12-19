# 世界状态与自动过场

2026-12-17 01:33（上海）已部署到 8870。[部署记录](world-state/tests/deploy.txt)中两次检查均为零会话、引擎休眠且无活动连接。独立 Web 进程启动后，从另一终端确认[服务健康、前端版本与七个文件哈希](world-state/tests/post-health.txt)。引擎和用户配置哈希一致。对安装后的版本复跑了 [121 项测试](world-state/tests/post-unit.txt)、[43 步世界回放](world-state/tests/post-43.txt)和 [28 个普通轮次](world-state/tests/post-baseline.txt)。验证没有创建线上通话。

[观看四段 Boss 过场](world-state/render/boss.mp4) · [查看 12 帧](world-state/render/boss.jpg) · [进入](world-state/render/enter-1.mp4) · [停下待机](world-state/render/idle.mp4) · [退出后的视频聊天](world-state/render/exit-1.mp4)

| [街霸 · 19.84 秒](world-state/render/boss.mp4) | [马里奥 · 15.10 秒](world-state/render/islands.mp4) | [GTA · 15.10 秒](world-state/render/city2.mp4) | [泰坦尼克号 · 14.88 秒](world-state/render/film.mp4) |
| --- | --- | --- | --- |
| [![侧视对战](world-state/render/boss.jpg)](world-state/render/boss.mp4) | [![浮岛跳跃](world-state/render/islands.jpg)](world-state/render/islands.mp4) | [![上车与跟拍](world-state/render/city2.jpg)](world-state/render/city2.mp4) | [![楼梯间找信](world-state/render/film.jpg)](world-state/render/film.mp4) |

[下载文件校验清单](world-state/tests/media-sha256.txt)列出 27 份原片、片段与预览的字节数和 SHA-256。所有 MP4 均已用 FFmpeg 完整解码检查。

## 在通话里试用

先确定当前角色，再说“你穿越到了《街霸2》的世界里”。入场后发“去打 Boss”，等分镜生成完毕即可自动连播。说“把这个游戏改成 3D 渲染”只改画风。可以继续换衣服、改场景、切换角色，或说“你又回到了正常的生活里面”回到普通通话。电影可以试“你跑进了《侏罗纪公园3》这个电影里面”。

导演按作品知识推断背景、镜头和动作。视频呈现规则的视觉效果，角色在剧情中占据玩家位置。没有逐帧的玩家输入或碰撞判定。

## 状态与播放

- 每次导演决策包含世界操作、角色、语言与分镜。旧录制和本地唱歌快捷指令缺省为保持。作品名只出现在测试和实测记录，没有按 IP 分发的代码。
- 入场和跨世界切换保留角色档案、身份和外形。会话的 `shot.json` 保存 `world`、`world_rules`、`camera_mode` 和第一次进入前的 `world_return`。返回快照只含场景、照明、画风、调色，排除角色、动作和机位。换角走原有的角色流程，衣着与布景继续沿用。切换画风时只接受这次风格编辑。
- 退出丢弃旧镜头、姿势和一次性动作，恢复进入前的布景和画风。首段切断游戏尾帧和 latent，要求平视正面、居中头肩取景。该机位仅指示退出这一段，后续可正常运镜。
- 一次规划 2 至 5 个镜头，每个镜头限一个 H3 窗口。按最坏每段 124 帧、24 fps，最多 620 帧，约 25.83 秒。6 段在全部重新起镜时会超出 30 秒。台词若需要额外分窗会要求导演修复，避免拆分后超预算。
- 无台词的过场用原生生成音轨和环境音、动作音效提示，不写对白标签。已开启的持续沉默仍优先，待机仍静音。状态按段在发布成功后提交。前端预取媒体，收齐本轮片段后按顺序播放。停止或切换轮次会丢弃未播队列。重连恢复最后已提交画面，不重播未完成的队列。

## 验收记录

| 用例 | 导演结果和证据 |
| --- | --- |
| [街霸](world-state/verified/fighter.json) | 岚保持青色短发、绿眼睛和橙夹克，固定侧视、同一平面、跳跃弧线和受击后退。四段过场后改 3D，字段差异仅有 style。随后重连、换装、换景、换角、离开。 |
| [马里奥](world-state/verified/platform.json) | 横版跟随，奔跑、跳坑、踩踏和收集。去城堡 3 段、再去神庙 4 段只验计划。另实拍[单人浮岛关卡](world-state/render/islands.mp4)，[抽帧](world-state/render/islands.jpg)。 |
| [GTA](world-state/verified/city.json) | 第三人称跟随、城市道路、车辆操控和碰撞。[进入并取车 3 段](world-state/render/city2.mp4)，[抽帧](world-state/render/city2.jpg)。 |
| [泰坦尼克号](world-state/verified/film.json) | 电影跟拍、船体运动、楼梯和人群。[去一等舱找信 3 段](world-state/render/film.mp4)，[抽帧](world-state/render/film.jpg)，[回到现实](world-state/render/film-exit-1.mp4)。 |
| [口语](world-state/verified/spoken.json) · [简短说法](world-state/verified/short.json) | 重复标题、带“了”的第二人称叙述、续集、跑进电影、退出世界、从游戏退出来和回到正常生活。 |
| [跨世界](world-state/verified/switch.json) · [普通对话](world-state/verified/ordinary.json) | 切换游戏后还原原始布景。提及和否定不触发穿越，普通语言、运镜和换衣仍能执行。 |

[局域网导演记录](world-state/tests/verified.txt)使用隔离的测试角色与会话。两次 LAN 超时后由测试脚本重试成功。另一次[进入、过场、改画风、重连、退出、聊天](world-state/verified/journey.json)也已保存。[候选代码回放](world-state/tests/replay2.txt)核对 38 步的状态、机位与规则、每段和待机的外形提示。归档是开发期间分批采集的真实决策，最终版离线回放。

## 真实出片

用本机 RTX 4090，独立端口运行同一套 H3 引擎和发布 worker，读取现有引擎配置。原始请求、每段状态、角色档案、实测渲染时间和音频 RMS 见[渲染记录](world-state/render/render.json)。[媒体检查](world-state/render/ffprobe.json)显示 384×640、476 帧，视频约 19.84 秒，AAC 约 19.87 秒。四段均用上一段 latent，未降低分辨率、步数或调整 Spark、VAE、LoRA。另有[待机快照](world-state/render/idle.json)和[退出取景](world-state/render/exit.jpg)。

每段渲染约 7.05 至 7.61 秒，四段 GPU 工作合计约 28.78 秒，另需等待导演和媒体发布。播放时长上限不等于从发出指令到看到结尾的总耗时。[Chrome 流式](world-state/render/chrome-stream.json)和[普通 MP4](world-state/render/chrome-native.json)使用隔离服务的真实 SSE、已生成片段和实测节奏，先取消一个未完成的过场，再播放完整四段。[播放计时](world-state/tests/paced.txt)分别为 19.856 秒和 19.867 秒。

第二次实拍使用[五镜头计划](world-state/render/journey-5.json)，进入前没有水彩风格。改完画风后移除内存会话，再从磁盘[冷恢复](world-state/render/resume-5.json)。版本 8 保留侧视机位、规则、3D 画风和岚的完整外形。[版本 9](world-state/render/render-5.json)退出时重新起镜，恢复阁楼、橙色外套和平视近景，可看[退出视频](world-state/render/exit-realistic.mp4)或[抽帧](world-state/render/exit-realistic.jpg)。[实拍日志](world-state/tests/gpu5.txt)记录了整个顺序。

上线后从已安装的代码启动隔离 worker，用种子 43 单独验证改画风。[进入前后状态和实际提示](world-state/render/check-render.json)显示改画风时只有 `style` 不同，[冷恢复](world-state/render/check-resume.json)也一致。对照[街机入场](world-state/render/check-enter-1.jpg)、[改成 3D](world-state/render/check-style-1.jpg)和[退出](world-state/render/check-exit-1.jpg)可以看到两次侧视都正立，退出后正面近景。立体效果较弱，背景细节也有变化。

又在[海边露台](world-state/verified/materials.json)增加明确的材质指令，要求写实皮肤、织物、金属反射和立体光影。[状态记录](world-state/render/materials2-render.json)仍只有 `style` 变化，[重连](world-state/render/materials2-resume.json)保留 3D 设置。种子 1356 的[原始入场](world-state/render/materials2-enter-1.mp4)和[原始 3D](world-state/render/materials2-style-1.mp4)都横倒，种子 43 的[3D 原片](world-state/render/materials-style-1.mp4)也有这个问题。为方便检查，另附[并排对比图](world-state/render/materials-display.jpg)和[连续预览](world-state/render/materials-display.mp4)。仅预览文件使用 90 度显示旋转，视频、音频流直接复制，见[媒体信息](world-state/render/materials-display-ffprobe.json)。线上没有自动旋转。可见人物和盔甲转为更立体的材质，背景人物与记分牌没有严格保持。

### 上线后的三组补充实拍

- [电影](world-state/render/film.json)共 357 帧，14.88 秒。原创信使岚在轮船楼梯间穿过乘客、上楼、拿到信。[退出取景](world-state/render/film-exit-1.jpg)回到原先水彩风格的阁楼，保留在船上换的衣服。
- [城市](world-state/render/city2.json)共 362 帧，15.10 秒。跟随角色跑向红车、上车，切到车后跟拍。中间一段只有环境与动作音效指令，未写台词标签，实测音轨非空。Chrome 按生成速度[流式回放](world-state/render/city2-chrome-stream.json)，三段共 15.096 秒。种子 1356 这一版动作连贯。相同计划、种子 43 的[首版](world-state/render/city.mp4)在车辆驶离时角色又出现在车外，见[抽帧](world-state/render/city.jpg)。
- [浮岛计划](world-state/verified/islands.json)由正式版导演另生成，[实拍](world-state/render/islands.json)共 362 帧，15.10 秒。选用新设计的紫水晶平台、白色风车和蓝色星砂。青发橙衣主角随横向卷轴跑跳。模型画出了额外的水管和金币，最后能看到入口，无法确认到达神庙内部。

### 已知限制

- H3 有时将横向场景画成侧转 90 度。主视频为正立样本。[3D 画风样本](world-state/render/style-1.mp4)的字段切换成功，但画面横倒，立体材质也不够明显。模型还会产生不准确的计分文字。世界状态相同不保证不同随机种子的构图和人物逐帧一致。
- [独立无台词样本](world-state/render/effects-only.mp4)来自另一轮过场，见[音效提示](world-state/render/effects-only.json)。有配乐、打击声，也有模型自发生成的战吼。[独立 ASR](world-state/render/asr.json)对主过场四句只精确匹配一句，不能保证逐字发音或声轨中只含音效。
- 局域网模型响应有波动。重测时也遇到连续 35 秒超时。保留已配置的线上备用模型及超时策略。未做手机实机验证。

## 回归与交付

[121 项测试](world-state/tests/unit-full.txt)覆盖世界、身份、语言、相机、唱歌、沉默、长对白、Anchor、取消、挂断、续接及生成选项。包括七种口语退出进入导演分支、入场或退出时渲染失败不提交状态。[28 个历史轮次](world-state/tests/no-world-sha256.json)的角色状态、窗口数、H3 头段 prompt、音频模式和待机 prompt 在变更前后[哈希一致](world-state/tests/no-world.txt)。这些回放固定了导演答案，不能保证新提示下每次模型回答都相同。另验了[换角与风格](world-state/tests/role-style.txt)、[超时重连](world-state/tests/reconnect.txt)、[多语 UI](world-state/tests/test_multilang_ui.txt)、[设置](world-state/tests/test_unified_settings.txt)和[保存与重置](world-state/tests/test_generation_options.txt)。

历史发布测试固定了旧 Anchor 源码的 SHA，无法直接套在当前版本。使用原归档重建对照后，对[当前媒体模块](world-state/tests/publication-current.txt)复跑时序、音频及回退用例，另单独运行[原归档三项测试](world-state/tests/publication-archive.txt)。

实际服务目录为 `releases/latent-20261214-live`。仓库忽略该目录，因此同时提供[可逆补丁](../patches/world-state.patch)、[哈希清单](world-state/files.json)和[独立部署脚本](../scripts/deploy_world_state.ps1)。部署脚本检查 Web 所有者、会话、套接字、引擎休眠、用户配置和状态文件。支持 `-CheckOnly` 和 `-Rollback`。回退旧版前要考虑仍携带世界字段的历史会话，旧版不识别这些字段。

在仓库根目录运行以下命令可复查已应用补丁的版本。也可用环境变量 `H3_TEST_RELEASE` 指定完整候选目录。回放不调用模型，实拍脚本只在服务空闲时运行，并在有用户通话时释放自己的引擎。

```powershell
.venv/Scripts/python.exe -m unittest -v scripts.test_world_state scripts.test_identity scripts.test_transform scripts.test_multilang scripts.test_camera scripts.test_singing scripts.test_anchor_toggle scripts.test_tela_postprocess scripts.test_perf_top5 scripts.test_long_dialogue scripts.test_continuity_stream scripts.test_hangup scripts.test_live_latent_7
.venv/Scripts/python.exe scripts/verify_world_baseline.py
.venv/Scripts/python.exe scripts/verify_world_state.py --replay docs/world-state/verified
.venv/Scripts/python.exe scripts/render_world_state.py --steps enter goal idle style exit
.venv/Scripts/python.exe scripts/test_world_playback.py runtime/world-render --paced
.venv/Scripts/python.exe scripts/render_world_state.py --plans docs/world-state/render/journey-5.json --steps enter goal idle style resume exit --out runtime/world-journey
.venv/Scripts/python.exe scripts/render_world_state.py --plans docs/world-state/verified/film.json --steps enter goal exit --seed 43 --out runtime/world-film
.venv/Scripts/python.exe scripts/render_world_state.py --plans docs/world-state/verified/city.json --steps enter_goal --seed 1356 --out runtime/world-city
.venv/Scripts/python.exe scripts/render_world_state.py --plans docs/world-state/verified/islands.json --steps enter_goal --seed 43 --out runtime/world-islands
.venv/Scripts/python.exe scripts/render_world_state.py --plans docs/world-state/verified/materials.json --steps enter style resume exit --seed 1356 --out runtime/world-materials
```
