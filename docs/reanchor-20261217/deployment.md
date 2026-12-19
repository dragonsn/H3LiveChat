# 接入范围、补丁与回退

> 2026-12-17 15:09 已部署至 8870。[线上实测、按钮用法和一键回滚](live/README.md) 记录实际发布版本。下文保留实验原型的接入说明。

[主报告](README.md) · [实验复现](reproduce.md) · [Python 补丁](portrait.patch) · [私有 Tela 补丁 `split-history-native.patch`](../../patches/README.md) · [回放测试](test_patch.py)

## 建议的最小试用

先限于固定机位、单人、384×640、7 格、4 或 8 步、整段全噪声、明确有干净开场的镜头。沿用现有 LoRA、噪声计划、静音前缀、发布帧数、Anchor 和人物设定。不给自由镜头或世界场景自动套用。保留原有导演切镜规则，切镜后的首段自己成为新根。过场、运动指令、持续动作与 world 路径绕开。丢失谱系或根损坏时，规划阶段跳过，不回退到全局“最后一段”。为避免误拉旧造型，绕过一次后缺少映射的分支保持原链，直到新 bootstrap。根质量由用户或现有流程选定，原型没有自动挑首段人脸。

在每段排队之前调用 [refresh.plan](refresh.py)，父节点来自已选 sidecar 或已验证的预取字节。触发后普通 video 仍携带真实历史，附加具名 F32 张量 h3_read_v1，形状 [24,7,40,24]，约 630 KiB。原生在 run_dit 前临时替换条件，之后恢复生成结果的冻结区，再走原有 Anchor 和 VAE。只保留本镜头的根路径、SHA-256 和年龄，不把所有原片放进内存。每个会话最多 512 条谱系索引。下一段预取从尚未发布的父候选接力，只有正常发布后才写会话索引。原始父摘要继续校验，私有路径不进入摘要日志。

| 文件 | 用途 |
|---|---|
| [portrait.patch](portrait.patch) | 针对 releases/latent-20261214-live 的 app 子树。包含 refresh.py、新增 handoff.prepare 的显式条件、预取与提交处理、idle 的规划 |
| [私有 Tela 补丁 `split-history-native.patch`](../../patches/README.md) | 针对 fork 根目录，只改 native/src/models/h3/pipeline.cpp。显式第二张量，验证形状、有限性、mask 和全噪声。现有二进制不实现这个行为 |
| [lens.patch](lens.patch) | 仅作逐步归因。复用自由区携带实验数据，依赖当前 mask 和初始 sigma。不能与 split 叠加，不作为发布方案 |
| [adapter.py](adapter.py) | 隔离运行器加载已打补丁的 handoff 与 refresh，保留实验根目录。未启动线上 Web |
| [bridge.py](bridge.py) / [cutreel.py](cutreel.py) | 发布后显示过渡参考代码，不在上述补丁内 |
| [band.py](band.py) | 显示后端的低对比区域实验，不在上述补丁内 |

## 在匹配的副本上启用

使用 LF 换行的干净副本。应用层根目录包含 app/handoff.py，原生根目录包含 native/src/models/h3/pipeline.cpp。分别执行 git apply --check 后 git apply 对应的绝对 patch 路径。若复制的是 Windows CRLF 文件，先在实验副本规范为 LF。[prototype.py](prototype.py) 自动在独立目录做这一步，并执行正向应用和逆向检查。原生的本机构建方法见 [复现](reproduce.md)。

- 基线环境下两个开关均未设置。只启用 Python 补丁可选 H3_PREFIX_REFRESH=1（R/S/W）或 taper（T）。其中 1 表示轻量方案，不是推荐的双历史。
- 双历史要求应用进程 H3_PREFIX_REFRESH=pulse、应用和原生进程都有 H3_SPLIT_HISTORY=1，且引擎确实是重链的 split 版本。子进程若不是同一环境需分别传递。将实验副本的 H3_HANDOFF_TELA 指向新二进制，核对 split_in、split_out 成对出现。原版可能忽略未知张量，所以只查 HTTP 成功不足以确认生效。未来应加入能力握手和每个 job 的确认字段。
- 逐步版只供 run.py 的 matrix 与匹配实验，由脚本管理 H3_LAB_LENS。普通运行应保持未设置。
- 原型没有前端开关、自动部署或线上更改。建议另加一次性“立即重绘”，强制下一段走双历史，并从这段重新计龄。实验的 DA/DH 演示其效果，未把按钮接到线上。用户真正换角色、造型、背景时仍按导演切镜重建根。
- 先在隔离环境检查原生能力、确认动作/过场退出、预取取消和回滚，做多人物、多姿态、不同光照与真实变台词盲评，再考虑小流量。重复动作、发音对齐、字幕和切点的人眼容忍度仍需专测。

## 回退

本轮没有任何线上补丁要撤销。试用副本中先撤销 H3_PREFIX_REFRESH、H3_SPLIT_HISTORY 和任何 H3_LAB_LENS 设置，恢复原有可执行文件路径并重启副本进程。要清理代码，在对应副本分别用 git apply --check -R 和 git apply -R 撤销相应补丁，或弃用该副本。不会改写旧根、LoRA 和已发布父文件。已经生成的后继会沿用重锚的影响，若需精确回到旧链，从干预前的父节点另起分支。无需改线上 state。若以后回收实验盘，先核对产物，再按需归档 C:/H3lab048/recover1217。只保留 docs 中的文件无法直接重新评分所有原片。

## 增量预算

[bench.py](bench.py) 在 P、U、X 的 16 个实际触发父节点，用同一份文件和相同的二进制 canvas，轮换关闭、仅检查、确实触发三种条件。预热三轮，再保留三轮，每档 48 次。仅检查用相同坏历史、冷却期内的年龄，含高通和距离计算。[bench.csv](bench.csv) 中还单列 J 的内存建包，不包含静默路径转 Base64 的代价。

| 阶段 | CPU 中位 ms | p95 ms |
|---|---:|---:|
| 关闭，读取父和建包 | 2.10 | 2.44 |
| 检查，按原样继续 | 4.82 | 5.37 |
| 触发，附加条件 | 7.25 | 8.63 |

额外负载 645,208 字节左右，其中 645,120 是张量。原生 [split-cost.csv](split-cost.csv) 记录读取、预切换、采样后的恢复，合计 54 次中位 1.58 ms，p95 2.41 ms。预留监控约 3 ms、触发约 7 ms 的本机计算预算，另需传输、排队与环境误差。实际建议先预留 10–20 ms 的调度余量并量线上 p95。触发时仍只发一次请求。尚未计入播放器的可选过渡和重建。没有证据表明单靠这个改动就能使每段低于 4.96 秒。
