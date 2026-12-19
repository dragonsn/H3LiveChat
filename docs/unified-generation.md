# 8870 生成步数、Spark 和 guest 外貌验证

2026-12-16 20:54（北京时间），Web 已独立启动，PID 14256。20:53:55 和 20:54:02 两次检查均为零活跃会话、零占用连接、Tela 休眠。更换前后 engine.json 和 state/current.json 的 SHA-256 一致。详见[部署记录](unified-generation/deployment.txt)和[文件清单](unified-generation/files.json)。

## 生效值

- 对白、静默、首次待机和各类续接都优先使用会话的 debug.steps，空缺时取引擎启动时的 steps。启动默认值仍为 4，本次会话实际为 8。Tela 启动时会打印一次 4 步的默认调度，见横幅之前的记录。横幅之后每个实际请求单独打印调度。
- 旧版[逐步记录](unified-generation/previous-attention.txt)中一条 8 步任务的 Spark 关闭，另一条 4 步任务的 Spark 开启。新版只用引擎启动快照。实测为 on，min-rows 4096，topk 0.2，warmup 0.2。旧 debug.spark=off 保留在磁盘供回滚使用，已从生效参数中排除。见[运行中接口](unified-generation/engine-status.json)。
- 生成选项只读显示 Spark 来源和数值。启动页保存后，运行中会标注更改待重启。引擎休眠时显示下次启动值。重新加载旧网页即可看到新界面。
- 引擎配置完整保留，包括 384×640、两条 LoRA、量化、采样和 Anchor。后处理沿用 color-soft-v2。

## 8870 端到端验证

通过 8870 新建独立会话，切换到原创蓝色小鸟，再说一句话，随后调用两次连续待机接口。两条消息均故意携带过时的 spark=off、spark_topk=0.1，实传均为启动设置的 on、0.2。四个任务均为 8 步，原生记录均在第 3–8 步启用稀疏计算。[各任务请求和原生记录](unified-generation/web-requests.json) · [Tela 日志](unified-generation/web-tela.txt) · [接口检查结果](unified-generation/web-check.txt)

| 任务 | Tela 作业 | 原生帧数 | 请求 / Tela 步数 | 耗时 |
|---|---|---:|---|---:|
| 换角色并说话 | vid_00000072_46129e64 | 100 | 8 / 8 | 6.7 s |
| 续接对白 | vid_00000234_c07878ef | 141 | 8 / 8 | 8.9 s |
| 对白后待机 | vid_00000472_ac88b238 | 90 | 8 / 8 | 5.6 s |
| 连续待机 | vid_00000673_755c2306 | 107 | 8 / 8 | 6.0 s |

两段待机分别发布 68 和 85 帧，按 16 fps 可播放 4.25 和 5.31 秒。此轮生成耗时超过可播放时长，连续播放可能等待。未测浏览器实际停顿时长。

## 五条渲染路径

使用独立测试会话唤醒 8870 管理的实际 Tela。测试进程使用哈希核对后的发布代码副本、同一份生成配置和原创成年植物学家。初始待机使用该测试角色自己的尾帧作为起始图片。记录见[请求、实传参数和每步派发](unified-generation/gpu.json)及[Tela 原始日志摘录](unified-generation/tela.txt)。

| 路径 | Tela 作业 | 请求步数 | Tela 步数 | 原生稀疏步 | 渲染耗时 |
|---|---|---:|---:|---|---:|
| 对白 | vid_00000074_6408388c | 8 | 8 | 3–8 | 6.7 s |
| 对白续接 | vid_00000226_9a238b30 | 8 | 8 | 3–8 | 7.8 s |
| 待机续接 | vid_00000432_62626ae2 | 8 | 8 | 3–8 | 6.6 s |
| 沉默 | vid_00000648_e6af84da | 8 | 8 | 3–8 | 8.7 s |
| 首次待机 | vid_00000873_f9da6cb7 | 8 | 8 | 3–8 | 9.0 s |

横幅为 `attention  Spark fidelity | top-k 20 % | 1 dense steps`。横幅按启动默认值计算。五次任务各有 8 个 native_block0 样本，前两步稠密，后六步稀疏。每项只测了一次，8 步待机可能跟不上播放速度，未降低画质或步数。

## v3 文本实测

发布的 conversation.py 和 identity.py 与原 guest-visual 补丁的目标 SHA-256 一致。上线后用发布目录代码和真实 StraTa 模型在独立会话中测试，停在 GPU 提交前。旧样例中的人名及体貌摘录已省略。三组历史用例均依次变成猪、切换人物、切换日剧风格和温暖室内、换蓝衬衫。后两轮角色保持不变。当前复测使用[虚构访客和爱因斯坦](guest-visual.md)。

## 回归与回滚

[77 项单元和工作流回归](unified-generation/regression.txt)、[11 项后处理测试](unified-generation/postprocess.txt)、[超时重连](unified-generation/reconnect.txt)、[设置页](unified-generation/ui.txt)及[多语言切换](unified-generation/multilang-ui.txt)均通过。设置页在隔离配置上验证了开关、待重启、旧字段保留、四种界面语言以及 375 和 1280 像素宽度。

[组合补丁](../patches/unified-generation.patch)覆盖 11 个文件，正反应用均已在副本中校验。需要回滚时，在仓库根目录用 PowerShell 7 运行 `./scripts/deploy_unified_generation.ps1 -Rollback -CheckOnly` 预检，去掉 `-CheckOnly` 执行。脚本会复核空闲、进程归属和文件哈希。
