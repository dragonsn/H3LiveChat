# 世界状态（world）设计 · 草稿 v1

目标：**通用、由导演 LLM 智能判断**的"世界/设定层"。用户说"进入某个游戏/某部电影"后，系统多记录一层持久状态（世界背景与规则），由它统一约束相机、物理、场景、角色、画风；不针对单个 IP 写死逻辑。《街霸》《马里奥》《GTA》只作为测试用例。

## 1. 状态（新增持久字段，存进会话 state、待机/续接/重连都保留）

| 字段 | 内容 | 示例 |
|---|---|---|
| `world` | 世界名 + 类型 | `Street Fighter II (2D arcade fighting game)` |
| `world_rules` | 背景 + 世界规则（物理、玩法、镜头语法） | `Side-view 2D tournament world; fighters stay on a flat plane; frame-based moves, hit sparks, no realistic gravity; fixed 2D fighting camera` |
| `camera_mode` | 该世界的相机类型（持久，逐段默认） | `2D fighting game camera: fixed side view, both fighters facing each other` |

其余沿用现有字段。**关键：进入世界保留当前角色的 `identity`/`visual` 不变**（是"我这个人穿越进去了"，不是换成游戏角色）；他只是成为该世界里可操控/在场的角色。`outfit` 可按世界默认换，`scene`（关卡/名场面）、`lighting`、`style`（该世界默认画风）、`color_grade` 随世界。

**优先级**：`world` 给默认值（相机、物理、场景、角色候选、画风）；玩家的显式指令可在世界内覆盖（至少 `style`——例如 2D 像素 → 3D 渲染——世界本身不变）；世界不因换角色、换装、换场景、换画风被清空。

**进入 / 离开**：
- 进入："进入街霸 / 进入《泰坦尼克号》 / 去马里奥世界 / 到洛圣都" → 写 `world` + `world_rules` + `camera_mode`，**`role` 保持当前角色（identity/visual 不变）**，换 `scene`、`style`、`lighting`、`color_grade` 及默认 `outfit`
- 世界内的目标："去打 Boss / 去某个神庙 / 去抢车" → 导演按世界知识编排一段**自动连播的过场**（见 §2）
- 离开："离开游戏 / 离开电影 / 回到现实" → 清 `world`、`world_rules`、`camera_mode`
- 换世界：直接说另一个游戏/电影，按"退出旧 + 进入新"处理

## 2. 自动过场（导演编排）

- 触发：世界内的一句目标，或进入世界后的第一条指令
- 长度：**导演决定段数，硬上限 30 秒**（现有 24fps、每段约 5 秒 → 最多 6 段）
- 分镜：导演一次给出整段分镜（每段 reply/动作/相机/台词），沿用现有长对白多段流式与续接，不新增管线
- 音轨：**导演决定**——有台词就让角色说（沿用对话声线）/ 喊招式；没台词就出环境音与游戏音效
  - 需注意：现有"静默段"是 `audio=none`（无声）。要"无台词但有环境音/音效"需要放开 silent 段的音频生成（只生成音效，不生成 `<d>` 台词）——这一处要确认 `latent.validate` 的约束改动范围
- 过场结束回到普通对话，世界状态保留

## 3. 导演规则（SYSTEM 层）

- 识别进入/离开/换世界/世界内目标，以及世界内画风覆盖
- `world` / `world_rules` / `camera_mode` 用 LLM 自身知识写（禁止 fictional/original 标签；准确、简洁，≤ 各自字数上限）
- 世界激活时，每段（含待机、续接）prompt 都带世界块：`world` + 规则句 + 相机句
- 世界内 `camera` 指令按该世界相机语法解释（例如游戏里"镜头拉近"= 特写/超必杀切入，不退化成通用电影运镜）
- 通用性：不写死任何 IP；任何游戏/电影名都走同一套推断

## 4. Prompt 组装（示例：街霸）

```
Setting: Street Fighter II, 2D arcade fighting game.
World rules: 2D side-view tournament; fighters on a flat plane; frame-based moves, hit sparks; fixed 2D fighting camera.
Ryu, Japanese martial artist (Street Fighter): muscular man, short spiky black hair, red headband, white karate gi...
Ryu's castle stage, wooden floor, night sky. <lighting> <style> <color grade>
```

## 5. 验证用例（导演 LLM 实测 + 生成）

| # | 输入 | 期望 |
|---|---|---|
| A | 进入街霸，去打 Boss | world=Street Fighter II；2D 格斗相机；2D 平面物理；关卡场景；**identity/visual 仍是当前角色（如爱因斯坦）**；过场 ≤30s、多段连播；画风 2D 街机 |
| B | 世界内：把这个游戏改成 3D 渲染 | 只有 `style` 变 3D，world/camera/physics/角色保留 |
| C | 进入马里奥世界，去城堡救公主 | 横版平台卷轴相机、平台跳跃物理、蘑菇王国场景；identity 仍是当前角色 |
| D | 进入 GTA，去抢车 | 第三人称开放世界相机、现代都市物理/载具、洛圣都；identity 仍是当前角色 |
| E | 进入《泰坦尼克号》 | 影片镜头语法、船上场景；identity 仍是当前角色 |
| F | 离开游戏 | world/rules/camera_mode 清空，回普通对话 |
| G | 换角色 / 待机 / 续接 / 重连 | world 保留 |
| H | 回归：角色/多语言/相机/沉默/唱歌/换装/Anchor | 全过，`state/current.json` 不变 |

## 6. 不碰的东西

分辨率、步数、Spark、VAE、LoRA 机制（本轮不做 LoRA 热切）、线上现有行为（无 world 时完全等同现在）。

## 7. 待确认

1. "无台词但有环境音/音效"的过场：是否允许改 silent 段的音频约束（只生成音效、不生成台词）？
2. 过场播放期间是否允许用户打断（说话即停）？——建议沿用现有"用户说话即打断"。
