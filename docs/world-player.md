# 世界过场中的玩家位置与身份

2026-12-17 · 8870 · latent-20261214-live

## 结果与范围

**已部署，画面验收部分通过。** 四个重点场景用同一张原创角色头像入场，在 120 个采样点中均能辨认前景主角，未见天空或远景中的第二张大脸。横版关卡仍混入参考图的房间。额外测试的孵化站片段出现过手部特写，不能保证每一帧都清楚看到主角。默认角色本人仅完成文本验证。

8 组 30 秒档均为 6 段、714 帧、29.75 秒。60 秒档为 12 段、1,428 帧、59.50 秒。部署前两次检查均为零会话、零连接。仅重启 Web，部署后 8870 健康，engine.json 和 state/current.json 的 SHA-256 与操作前一致。

本次把“本人穿越”拆成了两个要求。人物身份跟着当前角色走，人物比例和绘制方式跟着世界走。每一镜把身份绑到动作主体，场景只负责布景。玩家站位、镜头和世界反应由导演按类型生成，不按片名或人名分支。补镜、重新进入、换角及待机都从当前状态取人。退出继续沿用原有的视频聊天机位和身份恢复逻辑。

**实拍范围**　H3 隔离 worker 读取线上配置副本，未改分辨率、步数、Spark、VAE、LoRA 或 UI。角色为原创的岚和洛。岚的[聊天近照](world-player/portrait.png)取自仓库[既有视频](world-state/render/film-exit-1.mp4)首帧。带图组在测试副本中把它作为角色参考图，验证头像会不会占据背景。所有片段均为独立场景与原创表演。钟塔和 60 秒档使用文字外形，其余七组使用同一张近照。公众人物未实拍，默认角色用导演决策和 H3 文本组装验证。

## 逐段看画面

点击名称播放合片。抽帧表逐行对应各段，每行从左至右为第 5、31、60、90、115 帧。每片另附 worker 实际请求、状态、时长与 FFprobe 解码计帧。画面判断仅覆盖抽样点。时长按发布帧数除以 24，封装时间含音频取整。

| 场景与视频 | 段数 / 秒 | 画面观察 | 证据 |
| --- | ---: | --- | --- |
| [马里奥风格浮岛 · 岚](world-player/isles-portrait/cutscene.mp4) | 6 / 29.75 | 青发小人在平台上跑跳、收星砂。30 个采样点没有大脸或重复头像，但近照中的室内梁柱和吊灯混入了背景。 | [抽帧](world-player/isles-portrait/review.jpg) · [请求](world-player/isles-portrait/render.json) · [计帧](world-player/isles-portrait/measurement.json) |
| [街霸 2 · 岚](world-player/arcade-portrait/cutscene.mp4) | 6 / 29.75 | 青发角色在左侧，紫甲对手在右侧。跳跃和击中反应清晰，偶尔贴边。顶部仍有血条与计时器，未见重复头像。 | [抽帧](world-player/arcade-portrait/review.jpg) · [请求](world-player/arcade-portrait/render.json) · [计帧](world-player/arcade-portrait/measurement.json) |
| [GTA 海滨 · 岚](world-player/roads-portrait/cutscene.mp4) | 6 / 29.75 | 镜头紧跟青发橙衣的背影，第 4 段转到正面。车辆经过时仍居中。外套多了一个不同的卡通图案。 | [抽帧](world-player/roads-portrait/review.jpg) · [请求](world-player/roads-portrait/render.json) · [计帧](world-player/roads-portrait/measurement.json) |
| [泰坦尼克号温室 · 岚](world-player/liner-portrait/cutscene.mp4) | 6 / 29.75 | 先近景再背后跟拍，岚走入温室、指向兰花并拿起花盆。人和花同框，衣服上的字样有漂移。 | [抽帧](world-player/liner-portrait/review.jpg) · [请求](world-player/liner-portrait/render.json) · [计帧](world-player/liner-portrait/measurement.json) |
| [钟塔快递 · 洛](world-player/pixel/cutscene.mp4) | 6 / 29.75 | 洋红色高发、黑胡子可辨，主角跳过屋顶收信。中途画面放大，身体偶尔贴左边缘。 | [抽帧](world-player/pixel/review.jpg) · [请求](world-player/pixel/render.json) · [计帧](world-player/pixel/measurement.json) |
| [侏罗纪公园 3 孵化站 · 岚](world-player/park-portrait/cutscene.mp4) | 6 / 29.75 | 部分达标。岚发现幼龙并靠近它。第 5 段末至第 6 段初出现只见手部的特写，随后脸部重新入画。 | [抽帧](world-player/park-portrait/review.jpg) · [请求](world-player/park-portrait/render.json) · [计帧](world-player/park-portrait/measurement.json) |
| [雪原来信 · 岚](world-player/snow/cutscene.mp4) | 6 / 29.75 | 手绘背影沿雪地前进，脚印随步伐出现。第 4 段转头时脸部短暂错位。 | [抽帧](world-player/snow/review.jpg) · [请求](world-player/snow/render.json) · [计帧](world-player/snow/measurement.json) |
| [珊瑚海岸 · 岚](world-player/reef/cutscene.mp4) | 6 / 29.75 | 跟随橙衣背影涉水游动，拾贝时转为侧面。 | [抽帧](world-player/reef/review.jpg) · [请求](world-player/reef/render.json) · [计帧](world-player/reef/measurement.json) |
| [珊瑚海岸 60 秒 · 岚](world-player/max/cutscene.mp4) | 12 / 59.50 | 纯文字外形。12 段背后跟拍，水深和浪花会遮住下半身。 | [抽帧](world-player/max/review.jpg) [后半](world-player/max/review2.jpg) · [请求](world-player/max/render.json) · [计帧](world-player/max/measurement.json) |

## 提示词发生了什么变化

原指令 `travels intact` 没有区分身份与摄影构图，`spectator cutscenes` 又允许后半程切到配角或环境。现在导演收到的[世界指令](../patches/world-player.patch)包括以下原文。

> Freely redraw the entire character in the native medium, even as a simplified pixel sprite, cartoon or animation. Preserve a few distinctive features such as hair silhouette, facial hair and face shape at player scale. Photographic likeness and reference framing are unnecessary.

[默认角色横版实拼文本](world-player/final-default/isles.json)节选，未送 GPU。

> 8-bit pixel art style, blocky sprites, flat colors. Camera: Side-scrolling view, player centered, full body visible, feet on ground plane.
>
> The foreground player and on-screen protagonist is Albert Einstein, German-born theoretical physicist: elderly man with unruly grey-white hair, a thick white moustache, deep-set brown eyes and a deeply lined face.

[岚的实拍请求](world-player/isles-portrait/render.json)节选。

> Show this lead exactly once as a clearly visible moving body in the same style as the world. Keep distinctive features readable at player scale, simplifying freely. Track this body throughout as the surroundings react to its movements. Clean full-bleed view without HUD or overlays. Scenery alone fills the background.
>
> The character in &lt;Picture 1&gt;. Use only their identity cues. Redraw them as the active lead at scene scale.

上面最后一句仅用于世界中的角色参考图。续镜仍按现有逻辑移除图片标记。对带运镜的过场，动作后再补一句 `Keep the moving lead clearly in the foreground throughout this camera move.`

## 复核记录

- [默认角色的短指令入场和退出各 4 次](world-player/tests/exit-check.txt)，保留原身份并回到聊天机位。[街机](world-player/final-default/arcade.json) · [横版](world-player/final-default/isles.json) · [第三人称](world-player/final-default/roads.json) · [电影](world-player/final-default/liner.json) · [8 组另加 60 秒的文本回放](world-player/tests/default.txt)
- [121 项原回归](world-player/tests/final-unit.txt) · [6 项时长专项](world-player/tests/final-duration.txt) · [2 项主角专项](world-player/tests/final-player.txt) · [43 步世界回放](world-player/tests/final-43.txt) · [5 组过场回放](world-player/tests/final-entries.txt) · [28 轮普通对话基线](world-player/tests/final-baseline.txt)
- [Chrome 6 段](world-player/tests/chrome-pixel.txt) · [Chrome 12 段](world-player/tests/chrome-max.txt) · [逐段重建核对](world-player/tests/captured.txt)。用 `scripts/check_world_player.py` 将保存的导演决策交给最终版本，逐段比较状态及 H3 提示词全文。分镜由不同轮次的导演产生，最终版额外强调电影主角与互动对象同框。
- [早期横版小头像](world-player/isles/frames.jpg)促使本轮加入无 HUD 构图。[早期孵化站](world-player/park/review.jpg)第 3 段一度只见肩膀。参考图条件和分镜也有变化，不能把差异归因于单个词。
- [三文件清单与哈希](world-player/files.json) · [可逆补丁](../patches/world-player.patch) · [部署脚本](../scripts/deploy_world_player.ps1) · [部署日志](world-player/tests/deploy.txt) · [健康与配置核对](world-player/tests/health.txt)。回退可在仓库根目录运行 `pwsh -File scripts/deploy_world_player.ps1 -Rollback`，仍需空闲并通过文件哈希检查。


[部署后 60 段请求比对](world-player/tests/post-captured.txt) · [部署后主角和时长专项](world-player/tests/post-player.txt) · [部署后 121 项](world-player/tests/post-unit.txt) · [部署后世界回放](world-player/tests/post-43.txt)

## 本地复核

在仓库根目录用下列命令检查 60 个窗口。第一条核对实际请求，第二条把相同的世界分镜交给默认角色做文本回放。它们都不发起视频生成。

```powershell
$cases = 'isles-portrait','arcade-portrait','roads-portrait','liner-portrait','pixel','park-portrait','snow','reef','max'
.venv/Scripts/python.exe scripts/check_world_player.py @cases
.venv/Scripts/python.exe scripts/check_world_player.py --text-only @cases
.venv/Scripts/python.exe -m unittest scripts.test_world_player scripts.test_world_duration
```

[原始分镜](world-player/plans)中的 requests 是导演测试阶段的预览。以表格中 render.json 的 prompt 为准，那里记录了 H3 实际使用的参考图提示和续镜指令。[60 秒分镜](world-player/long/reef.json)单独保存。
