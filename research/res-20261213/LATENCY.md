# 320×512 单段延迟实测

2026-12-13 · RTX 4090 24 GiB · Windows WDDM · Tela v0.5.19 · [分辨率基线](REPORT.md) · [CLI 参数](CLI.md) · [逐次数据](latency/trials.csv) · [两次汇总](latency/pairs.csv) · [候选放大对照](latency/fastest-4.png)

**换台词两档都测到达标配置。最快组合 3 步 3.174 秒、4 步 3.647 秒**，分别比题给基线省 0.570 和 0.660 秒。两档各测两条，均低于 3.300 和 3.900 秒。这组使用 INT4 解码、Spark 4096 行门槛、topk 0.1、warmup 0、ref-cache on 和 step-cache reuse。它是高风险实验组，见 [3 步记录](latency/vstack0-3/rows.json) 和 [4 步记录](latency/vstack0-4/rows.json)。**即使取最快结果，也补不回 384×640 的 1.1 秒**。

优先验证的速度候选 vk10 只改 INT4 解码和 Spark，保留首步 dense，关闭步缓存与参考缓存。下表对比两轮独立启动后的同图换词，时间均为秒。每轮各 2 条，合计取 4 条原始值的中位数。

| 档位 | 题给基线 | 本次默认 n=6 | vk10 首轮 | vk10 复测 | 两轮合计 p50 | 较题给每段节省 | 达标条数 |
|---|---|---|---|---|---|---|---|
| 3 | 3.744 | 3.777 | 3.285 | 3.305 | **3.299** | 0.445 | 2/4 |
| 4 | 4.307 | 4.307 | 3.775 | 3.775 | **3.775** | 0.532 | 4/4 |

**3 步仅压线，4 步的时间更可重复。** vk10 两档的作业峰值均为进程专用 13208 MiB、整卡 15205 MiB。3 步第二轮两条都略超目标。4 步复测 B 的离线转写多一个“想”。因此先保留线上默认，速度候选需扩充台词、种子和连续换锚样本后再上线。

## 线上启动建议

**保留 INT8 编解码、常驻权重、预加载和编码缓存**。后三者是本机 `serve` 已有的行为，显式写出方便复现。仅针对本机独占 GPU、18 GiB 显存预算、64 GiB 主存预算。新进程先用同尺寸、同输入类型做一次预热。首次生成与换词在指标上分列。以下为 PowerShell 启动模板，沿用[原服务路径和端口](serve_process.json)，本次未执行此命令。保留部署端现有鉴权环境。

```powershell
$env:TELA_MODELS = 'D:\GITHUB\H3LiveChat\runtime\models'
$env:COMFYUI_MODELS = 'D:\AI\models'
& 'C:\AI\ComfyUI_41\ComfyUI-Easy-Install\ComfyUI\custom_nodes\ComfyUI-Mie-Tela\.runtime\tela-v0.5.19\bin\tela.exe' serve `
  --listen 127.0.0.1:8766 `
  --checkpoint 'D:\AI\models\diffusion_models\minimax_h3_fl2va_pruned_int8_convrot.safetensors' `
  --text-encoder 'D:\GITHUB\H3LiveChat\runtime\models\qwen32-int4.safetensors' `
  --lora 'D:\AI\models\loras\h3\minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors:1:fold' `
  --quant dit=w4a4 --quant text=w4a8 --quant vae-video-dec=int8 --quant vae-video-enc=int8 `
  --steps 4 --cfg 1 --sampler euler --shift 6/3 `
  --spark off --cuda-graph off --step-cache off --encode-cache on --ref-cache off `
  --residency keep --preload-codecs on --vram-budget 18gb --ram-budget 64gb --preview off
```

沿用 4 步 Euler 服务默认值。视频作业继续发送 `size=320x512`、`frames=100`、`audio=generate`。3 步作业同时指定 `steps=3` 和 `sampler=euler_ancestral`。[发布版请求构造](../../releases/director-20261213-live/app/latent.py#L94) 还可显式发送 4 步 euler_ancestral，它会覆盖启动默认值，本次的 4 步数字仅适用于题给 Euler 对照。没有添加未经验证的 fps 参数，原片轨道实测 24 fps。测试进程为隔离两档还分别设置了同值启动参数。

- **可直接保留**。`keep` 和 `preload-codecs on` 在本机能承担常驻成本。`encode-cache on` 对相同输入有效，换句仍有文本成本。多用户共享或显存不足时须重测驻留与驱逐。
- **暂不开启**。Graph 有回放但没有可靠加速。`tea`、`taylor` 短步数没跳步。`park` 或关预加载大幅拖慢续段。解码注意力 BF16 更慢，编码 FP16 没看到稳定画质增益。
- **谨慎试用**。INT4 解码、低门槛 Spark、`reuse`、强制参考 KV 复用及组合会改变计算或复用结果。先复核字幕、口型、首尾衔接和长时间稳定性。不能用两条换词样本批准全量切换。

**双档候选只用于灰度验证**。从上面整条命令把 `--quant vae-video-dec=int8` 改成 `--quant vae-video-dec=int4`，把 `--spark off` 改成 `--spark on --spark-min-rows 4096 --spark-topk 0.1 --spark-warmup 0.2`，其他开关不变。实测计划见 [vk10-3](latency/vk10-3/plan.json) 和 [vk10-4](latency/vk10-4/plan.json)。线上保守命令本身不承诺达标。

<details>
<summary>展开 vk10 的完整灰度命令（未在业务端口运行）</summary>

```powershell
$env:TELA_MODELS = 'D:\GITHUB\H3LiveChat\runtime\models'
$env:COMFYUI_MODELS = 'D:\AI\models'
& 'C:\AI\ComfyUI_41\ComfyUI-Easy-Install\ComfyUI\custom_nodes\ComfyUI-Mie-Tela\.runtime\tela-v0.5.19\bin\tela.exe' serve `
  --listen 127.0.0.1:8766 `
  --checkpoint 'D:\AI\models\diffusion_models\minimax_h3_fl2va_pruned_int8_convrot.safetensors' `
  --text-encoder 'D:\GITHUB\H3LiveChat\runtime\models\qwen32-int4.safetensors' `
  --lora 'D:\AI\models\loras\h3\minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors:1:fold' `
  --quant dit=w4a4 --quant text=w4a8 --quant vae-video-dec=int4 --quant vae-video-enc=int8 `
  --steps 4 --cfg 1 --sampler euler --shift 6/3 `
  --spark on --spark-min-rows 4096 --spark-topk 0.1 --spark-warmup 0.2 `
  --cuda-graph off --step-cache off --encode-cache on --ref-cache off `
  --residency keep --preload-codecs on --vram-budget 18gb --ram-budget 64gb --preview off
```

</details>

## 测量口径

- 只跑本机 `127.0.0.1:18767`，计时组按配置和步数单独启动，私有缓存只预置同一 W4A4 权重副本。LoRA、参考图片、首帧、提示词、seed 与此前的 [3 步](run-20261213-083755/plan.json) 和 [4 步](run-20261213-083450/plan.json) 320 档一致。共 76 个完成计时的进程，所有计时作业均为 `streamed_blocks=0/50`。每组先独立预热 W，再依次测 A、B。两次 p50 取两值均值，未剔除慢样本。**同一列跨配置同 seed、同台词**，A 和 B 之间按原基线换词换 seed。原句复用另用 B 同 seed 重跑。
- W 为“今天我们一起聊聊春天的风景。”（20261213），A 为“公园里的花开了，咱们去走走吧。”（20261214），B 为“窗外的阳光真好，今天想去哪里？”（20261215）。[完整输入和命令](latency/base-3/plan.json)中 `refs` 和 `first_frame` 使用同一张 PNG，换图对照另列。
- **墙钟**取每份响应中 `job.tela.wall_ms / 1000`，见[例子 L18–25](latency/base-3/01-change.json#L18)。不把日志 `total`、HTTP 或各阶段之和当墙钟。请求 100 帧，原生引擎按 `17k+5` 对齐为 107 帧，逐片校验 320×512、107、24 fps 和音轨。未调用发布链路，也未变更发布尺寸。
- **峰值**均按 MiB 列为“进程 Dedicated / 整卡 NVML”，取所列作业采样最大值，进程数四舍五入。作业提交到取回 MP4 期间每约 50 ms 轮询，实测最大间隔 151.7 ms，可能漏掉更短的尖峰。整卡含桌面。启动加载不在采样窗，`peak_mib` 只是规划值。原始 `.pdh.csv` 与 `.csv` 时间戳逐行匹配。
- **Δ** 为本行 p50 减题给 3.744 / 4.307 秒，负数更快。下文首续段表另用当次对照。部分慢样本在已列四个阶段外多约 0.33 秒。例如首次 3 步对照 A/B 的 DiT 都约 1.660 秒，墙钟却差 0.331 秒。见 [residual_ms](latency/trials.csv)。不归因给某个开关。两次样本不能估计尾延迟。
- **参数差异**。本机解析器[第 13、49、66 行](latency/probes.json#L13)分别记录 `step-cache=on` 被拒、`ref-cache=on` 被接受、`vae-video-dec=bf16` 被拒。前后两个无可报告的合法耗时。分别测可用模式与 `int8:bf16`，后者只有解码注意力改用 BF16。

## 单变量结果

表中 `base` 的 Spark、Graph、step-cache、ref-cache 关闭，encode-cache 开，驻留 keep，预加载开，双向 INT8。其他行各改一项。Spark 链以 `spark on` → `low`（min-rows 4096）为起点，`k10`、`k40`、`w0` 各自只改 low 的 topk 或 warmup，`all10` 只改 w0 的 topk。默认 topk 和 warmup 均为 0.2。`nofp` 与 `uncached` 对照，`rotatefp` 与 `rotate` 对照。每个单变量日志链接 L 后数字依次为 A 和 B 的 perf 行，向上数行可见时间表、文本和解码路径。

### 3 步 · euler_ancestral

| 配置（继承见正文） | A · B 秒 | p50 秒 | Δ 秒 | 编码·DiT·解码 ms | 峰值 MiB | 抽帧观察 | 日志 |
|---|---|---|---|---|---|---|---|
| 对照①，显式默认 | 3.754 · 4.084 | **3.919** | +0.175 | 526 · 1660 · 1109 | 14402/16403 | 眼线清楚，格纹偏软 | [base-3 L65/84](latency/base-3/server.log#L65) |
| 对照②，重启 | 3.790 · 3.775 | **3.782** | +0.038 | 525 · 1666 · 1122 | 14402/16402 | 姿态有变化 | [again-3 L65/84](latency/again-3/server.log#L65) |
| 对照③，末轮 | 3.780 · 3.737 | **3.758** | +0.014 | 524 · 1665 · 1119 | 14402/16399 | 重启后姿态变化 | [end-3 L65/84](latency/end-3/server.log#L65) |
| Spark on，12288 | 3.763 · 3.770 | **3.766** | +0.022 | 525 · 1666 · 1117 | 14404/16405 | 五官清楚 | [spark-3 L65/84](latency/spark-3/server.log#L65) |
| ↳ min-rows 4096 | 3.649 · 3.994 | **3.822** | +0.078 | 526 · 1539 · 1117 | 14406/16407 | 嘴型有变，脸可辨 | [low-3 L65/84](latency/low-3/server.log#L65) |
| ↳ 4096，topk 0.1 | 3.614 · 3.638 | **3.626** | -0.118 | 525 · 1521 · 1119 | 14406/16409 | 牙齿细节偏软 | [k10-3 L65/84](latency/k10-3/server.log#L65) |
| ↳ 4096，topk 0.4 | 4.028 · 3.682 | **3.855** | +0.111 | 523 · 1577 · 1120 | 14406/16403 | 眼线清楚，表情变化，识别 1/2 | [k40-3 L65/84](latency/k40-3/server.log#L65) |
| ↳ 4096，warmup 0 | 3.601 · 3.935 | **3.768** | +0.024 | 526 · 1496 · 1121 | 14406/16409 | 姿态改变 | [w0-3 L65/84](latency/w0-3/server.log#L65) |
| ↳ w0 再改 topk 0.1 | 3.579 · 3.567 | **3.573** | -0.171 | 527 · 1468 · 1110 | 14406/16403 | 头部角度改变，识别 1/2 | [all10-3 L65/84](latency/all10-3/server.log#L65) |
| CUDA Graph auto | 3.761 · 3.766 | **3.763** | +0.019 | 527 · 1663 · 1117 | 14408/16411 | 眼线、衣领可辨 | [auto-3 L65/84](latency/auto-3/server.log#L65) |
| CUDA Graph on | 4.095 · 3.751 | **3.923** | +0.179 | 526 · 1663 · 1110 | 14408/16411 | 转头幅度有变 | [graph-3 L65/84](latency/graph-3/server.log#L65) |
| step-cache reuse | 3.749 · 3.758 | **3.754** | +0.010 | 529 · 1638 · 1111 | 14402/16405 | 脸型稳定，口型有变 | [reuse-3 L65/84](latency/reuse-3/server.log#L65) |
| step-cache tea | 3.742 · 3.766 | **3.754** | +0.010 | 524 · 1666 · 1118 | 14402/16399 | 眼线、衣领可辨 | [tea-3 L67/87](latency/tea-3/server.log#L67) |
| step-cache taylor | 4.085 · 3.769 | **3.927** | +0.183 | 523 · 1667 · 1122 | 14402/16399 | 眼线、衣领可辨 | [taylor-3 L67/87](latency/taylor-3/server.log#L67) |
| ref-cache on | 3.712 · 3.716 | **3.714** | -0.030 | 526 · 1609 · 1110 | 14402/16405 | 可见字幕 A | [ref-3 L65/84](latency/ref-3/server.log#L65) |
| encode-cache off | 3.842 · 3.840 | **3.841** | +0.097 | 604 · 1667 · 1117 | 14402/16405 | 衣领仍偏软 | [uncached-3 L66/86](latency/uncached-3/server.log#L66) |
| 解码 int8:bf16 | 3.909 · 3.907 | **3.908** | +0.164 | 525 · 1667 · 1267 | 14404/16404 | 未见明显增益 | [bf-3 L65/84](latency/bf-3/server.log#L65) |
| 编码 fp16，复用图 | 3.752 · 3.749 | **3.751** | +0.007 | 526 · 1666 · 1115 | 14402/16402 | 与对照相近 | [fp-3 L65/84](latency/fp-3/server.log#L65) |
| 编码 fp16，缓存关 | 3.848 · 3.858 | **3.853** | +0.109 | 616 · 1667 · 1119 | 14402/16402 | 未见明显增益 | [nofp-3 L66/86](latency/nofp-3/server.log#L66) |
| 换图，编码 int8 | 3.869 · 3.864 | **3.867** | +0.123 | 635 · 1667 · 1110 | 14402/16399 | 换图，姿态变化 | [rotate-3 L65/84](latency/rotate-3/server.log#L65) |
| 换图，编码 fp16 | 3.878 · 4.227 | **4.053** | +0.309 | 649 · 1666 · 1111 | 14402/16399 | 与换图对照近似 | [rotatefp-3 L65/84](latency/rotatefp-3/server.log#L65) |
| 补测解码 int4 | 3.422 · 3.400 | **3.411** | -0.333 | 520 · 1666 · 787 | 13204/15201 | 可见字幕 A | [dec4-3 L65/84](latency/dec4-3/server.log#L65) |

### 4 步 · euler

| 配置（继承见正文） | A · B 秒 | p50 秒 | Δ 秒 | 编码·DiT·解码 ms | 峰值 MiB | 抽帧观察 | 日志 |
|---|---|---|---|---|---|---|---|
| 对照①，显式默认 | 4.304 · 4.652 | **4.478** | +0.171 | 526 · 2216 · 1113 | 14402/16403 | 眼线清楚，格纹偏软 | [base-4 L65/84](latency/base-4/server.log#L65) |
| 对照②，重启 | 4.304 · 4.316 | **4.310** | +0.003 | 524 · 2221 · 1110 | 14402/16402 | 姿态有变化 | [again-4 L65/84](latency/again-4/server.log#L65) |
| 对照③，末轮 | 4.309 · 4.298 | **4.304** | -0.003 | 525 · 2221 · 1119 | 14402/16399 | 可见字幕 A | [end-4 L65/84](latency/end-4/server.log#L65) |
| Spark on，12288 | 4.326 · 4.623 | **4.475** | +0.168 | 530 · 2222 · 1111 | 14404/16405 | 五官清楚 | [spark-4 L65/84](latency/spark-4/server.log#L65) |
| ↳ min-rows 4096 | 4.128 · 4.139 | **4.133** | -0.174 | 529 · 2050 · 1108 | 14406/16409 | 嘴型有变，脸可辨 | [low-4 L65/84](latency/low-4/server.log#L65) |
| ↳ 4096，topk 0.1 | 4.110 · 4.103 | **4.107** | -0.200 | 527 · 2023 · 1108 | 14406/16409 | 牙齿细节偏软 | [k10-4 L65/84](latency/k10-4/server.log#L65) |
| ↳ 4096，topk 0.4 | 4.214 · 4.207 | **4.210** | -0.097 | 523 · 2105 · 1120 | 14406/16403 | 眼线清楚，表情变化 | [k40-4 L65/84](latency/k40-4/server.log#L65) |
| ↳ 4096，warmup 0 | 4.382 · 4.034 | **4.208** | -0.099 | 525 · 1967 · 1107 | 14406/16409 | 可见字幕 A | [w0-4 L65/84](latency/w0-4/server.log#L65) |
| ↳ w0 再改 topk 0.1 | 4.050 · 4.041 | **4.046** | -0.261 | 525 · 1932 · 1128 | 14406/16403 | 头部角度改变 | [all10-4 L65/84](latency/all10-4/server.log#L65) |
| CUDA Graph auto | 4.312 · 4.643 | **4.477** | +0.170 | 525 · 2219 · 1112 | 14408/16411 | 眼线、衣领可辨 | [auto-4 L65/84](latency/auto-4/server.log#L65) |
| CUDA Graph on | 4.293 · 4.287 | **4.290** | -0.017 | 526 · 2221 · 1113 | 14408/16411 | 转头幅度有变 | [graph-4 L65/84](latency/graph-4/server.log#L65) |
| step-cache reuse | 4.602 · 4.261 | **4.431** | +0.124 | 525 · 2174 · 1109 | 14402/16405 | 脸型稳定，口型有变 | [reuse-4 L65/84](latency/reuse-4/server.log#L65) |
| step-cache tea | 4.314 · 4.284 | **4.299** | -0.008 | 523 · 2221 · 1110 | 14402/16399 | 眼线、衣领可辨 | [tea-4 L69/90](latency/tea-4/server.log#L69) |
| step-cache taylor | 4.311 · 4.304 | **4.308** | +0.001 | 524 · 2221 · 1112 | 14402/16399 | 眼线、衣领可辨 | [taylor-4 L69/90](latency/taylor-4/server.log#L69) |
| ref-cache on | 4.231 · 4.557 | **4.394** | +0.087 | 525 · 2137 · 1111 | 14402/16405 | 眼线清楚 | [ref-4 L65/84](latency/ref-4/server.log#L65) |
| encode-cache off | 4.382 · 4.380 | **4.381** | +0.074 | 603 · 2222 · 1112 | 14402/16402 | 衣领仍偏软 | [uncached-4 L66/86](latency/uncached-4/server.log#L66) |
| 解码 int8:bf16 | 4.793 · 4.444 | **4.618** | +0.311 | 524 · 2221 · 1268 | 14404/16404 | 未见明显增益 | [bf-4 L65/84](latency/bf-4/server.log#L65) |
| 编码 fp16，复用图 | 4.301 · 4.312 | **4.307** | 0.000 | 526 · 2222 · 1125 | 14402/16402 | 与对照相近 | [fp-4 L65/84](latency/fp-4/server.log#L65) |
| 编码 fp16，缓存关 | 4.737 · 4.377 | **4.557** | +0.250 | 616 · 2221 · 1111 | 14402/16402 | 未见明显增益 | [nofp-4 L66/86](latency/nofp-4/server.log#L66) |
| 换图，编码 int8 | 4.489 · 4.424 | **4.457** | +0.150 | 636 · 2221 · 1126 | 14402/16399 | 换图，姿态变化 | [rotate-4 L65/84](latency/rotate-4/server.log#L65) |
| 换图，编码 fp16 | 4.446 · 4.426 | **4.436** | +0.129 | 647 · 2221 · 1109 | 14402/16399 | 与换图对照近似 | [rotatefp-4 L65/84](latency/rotatefp-4/server.log#L65) |
| 补测解码 int4 | 3.999 · 3.962 | **3.981** | -0.326 | 521 · 2220 · 792 | 13204/15201 | 牙齿、格纹略软 | [dec4-4 L65/84](latency/dec4-4/server.log#L65) |

### 验证 Spark 与步缓存

引擎横幅只说明设置。另起私有实例用 CUPTI 记录 CUDA Driver API 的内核启动返回值。使用同一 A、同一锚点、同尺寸与同采样器，逐请求覆盖参数，见[诊断计划](latency/cupti/check-3/plan.json)。文本可命中，因此诊断时间一律排除。内核跟踪覆盖独立 Spark 参数组和步缓存组，没有给后续每种组合逐一挂分析器。以下为成功启动且作业完成的内核证据，不是按理论行数推测。

| Spark 条件 | 3 步路径 | 4 步路径 | sparse 启动次数 3 / 4 | [逐组原始行号](latency/cupti/paths.tsv) |
|---|---|---|---|---|
| off 与 on 默认 12288 | DDD | DDDD | 0 / 0 | L2–3、9–10 |
| 4096，warmup 0.2，topk 0.1 / 0.2 / 0.4 | DSS | DSSS | 100 / 150 | L4–5、7、11–12、14 |
| 4096，warmup 0，topk 0.1 / 0.2 | SSS | SSSS | 150 / 200 | L6、8、13、15 |

[launch.tsv](latency/cupti/check-3/launch.tsv#L16451) 每行依次为 correlation ID、CUDA 返回码、符号。D 为 50 次 `attend_dense`，S 为 50 次 `exact_sparse_fp8_kernel`。先扣每段共同的 2 次前置 dense，用 `step_linear_kernel` 分步。L16451–16454 可见 `score_keys → select_keys → exact_dense_fp8_kernel → exact_sparse_fp8_kernel`，均返回 0。Spark 内部同时出现 exact_dense 与 exact_sparse 属于同一步。没有把前者再算成完整 dense 步。`reuse/tea/taylor` 见 L16–21，3 / 4 步均保留 150 / 200 次主注意力，不能把 `reuse blocks 0-29` 理解成直接跳过 30 层或跳过整步。

### CUDA Graph、驻留与预加载

各有两个独立启动，ready 是启动至首次就绪轮询的时间。首段为每个进程第一条 W，n=2。续段合并两个进程的 A、B，n=4。Δ 相对同表同档 keep + preload on。首段已包含首次形状、编解码器和前缀冷启动等代价。加载会受系统文件缓存和轮询粒度影响。

| 步 | 配置 | ready 秒 | 首段 秒 | Δ 首 | 续段 秒 | Δ 续 | 首段峰值 | 续段峰值 | 样片 | 首段日志 |
|---|---|---|---|---|---|---|---|---|---|---|
| 3 | keep + preload on | 19.172 | 4.313 | +0.000 | 3.782 | +0.000 | 14402/16403 | 14402/16403 | 未见明显劣化 | [base-3 L46](latency/base-3/server.log#L46) [again-3 L46](latency/again-3/server.log#L46) |
| 3 | park | 22.375 | 8.001 | +3.688 | 7.415 | +3.633 | 14402/16402 | 14402/16402 | 未见明显劣化 | [p1-3 L46](latency/p1-3/server.log#L46) [p2-3 L46](latency/p2-3/server.log#L46) |
| 3 | preload off | 10.047 | 10.022 | +5.709 | 7.482 | +3.700 | 14375/16402 | 14375/16402 | 未见明显劣化 | [l1-3 L47](latency/l1-3/server.log#L47) [l2-3 L47](latency/l2-3/server.log#L47) |
| 3 | Graph auto | 14.773 | 4.421 | +0.108 | 3.767 | -0.015 | 14408/16411 | 14408/16411 | 未见明显劣化 | [auto-3 L46](latency/auto-3/server.log#L46) [auto2-3 L46](latency/auto2-3/server.log#L46) |
| 3 | Graph on | 17.734 | 4.660 | +0.347 | 3.927 | +0.144 | 14408/16411 | 14408/16411 | 未见明显劣化 | [graph-3 L46](latency/graph-3/server.log#L46) [graph2-3 L46](latency/graph2-3/server.log#L46) |
| 4 | keep + preload on | 17.664 | 5.118 | +0.000 | 4.310 | +0.000 | 14402/16403 | 14402/16403 | 未见明显劣化 | [base-4 L46](latency/base-4/server.log#L46) [again-4 L46](latency/again-4/server.log#L46) |
| 4 | park | 22.882 | 7.651 | +2.533 | 7.939 | +3.629 | 14402/16402 | 14402/16402 | 未见明显劣化 | [p1-4 L46](latency/p1-4/server.log#L46) [p2-4 L46](latency/p2-4/server.log#L46) |
| 4 | preload off | 5.078 | 9.552 | +4.434 | 8.018 | +3.708 | 14375/16402 | 14375/16402 | 未见明显劣化 | [l1-4 L47](latency/l1-4/server.log#L47) [l2-4 L47](latency/l2-4/server.log#L47) |
| 4 | Graph auto | 16.344 | 5.082 | -0.036 | 4.314 | +0.004 | 14408/16411 | 14408/16411 | 未见明显劣化 | [auto-4 L46](latency/auto-4/server.log#L46) [auto2-4 L46](latency/auto2-4/server.log#L46) |
| 4 | Graph on | 17.914 | 5.432 | +0.313 | 4.301 | -0.009 | 14408/16411 | 14408/16411 | 未见明显劣化 | [graph-4 L46](latency/graph-4/server.log#L46) [graph2-4 L46](latency/graph2-4/server.log#L46) |

| 步 | Graph | 首次 DiT ms | 续段 DiT ms | 首减续 ms | 回放次数每段 | 第二轮续段日志 |
|---|---|---|---|---|---|---|
| 3 | off | 1665.7 | 1663.0 | +2.8 | OFF(disabled) | [again-3 L65/84](latency/again-3/server.log#L65) |
| 3 | auto | 1675.9 | 1663.6 | +12.2 | ON(replays=2) | [auto2-3 L65/84](latency/auto2-3/server.log#L65) |
| 3 | on | 1677.1 | 1664.0 | +13.1 | ON(replays=2) | [graph2-3 L65/84](latency/graph2-3/server.log#L65) |
| 4 | off | 2219.4 | 2220.6 | -1.2 | OFF(disabled) | [again-4 L65/84](latency/again-4/server.log#L65) |
| 4 | auto | 2227.4 | 2219.0 | +8.4 | ON(replays=3) | [auto2-4 L65/84](latency/auto2-4/server.log#L65) |
| 4 | on | 2233.8 | 2219.3 | +14.5 | ON(replays=3) | [graph2-4 L65/84](latency/graph2-4/server.log#L65) |

纯 dense 下，auto 和 on 两档总计 24 个作业均有回放，没有 `partial` 或 `OFF`。首形状的第一段也只有 2 / 3 次回放。首减续的 DiT 差值约 8–15 ms，包含预热和捕获等影响，不能单独精确归因给捕获。另以 low 加 `--cuda-graph on` 复核，3 / 4 步各三条记录均是 [OFF(spark_reblock)](latency/gcheck-4/server.log#L65)，没有任何回放。

[tea 的 L65–66、86–87](latency/tea-4/server.log#L65) 及 [taylor 同位置](latency/taylor-4/server.log#L65) 均为 `action=compute`，默认阈值 0.22。参考缓存 [ref-3 L65、84](latency/ref-3/server.log#L65) 为 `ref_cache=ON(steps=0,ref=3%)`，缓存点是步 0，可复用参考行仅 3%。它与图像、提示词编码复用独立。

- `park` [横幅 L22](latency/p1-3/server.log#L22) 显示 11.9 GB parked。空闲空余显存可看[作业前后 health](latency/p1-3/02-change.json)。作业峰值仍接近 keep，不能仅凭 `heap_parks=0` 否认主动停放。
- `preload-codecs off` 在[就绪状态](latency/l1-3/ready.json)显示 `preload_disabled`、`aux_tier=disk`，后续 [L93–94](latency/l1-3/server.log#L93) 每段 `text_evictions=1`。即便 prefix hit，编码仍超过 4 秒。早期测试脚本要求常驻与无降级，拦下的 `park-*`、`lazy-*` 启动没有作业，未计入。放宽这两项专用检查后保留原始状态，用 p1/p2、l1/l2 重测。

### 文本与视频编码复用

| 步 | 路径 | 样本 | 墙钟 p50 秒 | Δ 秒 | 编码 ms | 峰值 MiB | 样片 | 日志 |
|---|---|---|---|---|---|---|---|---|
| 3 | 同图换词，prefix hit | 6 | 3.777 | +0.033 | 525.3 | 14402/16403 | 未见明显劣化 | [base-3 L65/84](latency/base-3/server.log#L65) [again-3 L65/84](latency/again-3/server.log#L65) [end-3 L65/84](latency/end-3/server.log#L65) |
| 3 | 原句 B，内存命中 | 4 | 3.162 | -0.582 | 2.2 | 14402/16403 | 未见明显劣化 | [base-3 L102/120](latency/base-3/server.log#L102) [end-3 L102/120](latency/end-3/server.log#L102) |
| 3 | 回到 A，磁盘命中 | 2 | 3.249 | -0.495 | 17.5 | 14402/16403 | 未见明显劣化 | [base-3 L139](latency/base-3/server.log#L139) [end-3 L139](latency/end-3/server.log#L139) |
| 3 | 换图换词，prefix miss | 2 | 3.867 | +0.123 | 634.6 | 14402/16399 | 未见明显劣化 | [rotate-3 L65/84](latency/rotate-3/server.log#L65) |
| 3 | 关缓存，换词 | 2 | 3.841 | +0.097 | 603.6 | 14402/16405 | 未见明显劣化 | [uncached-3 L66/86](latency/uncached-3/server.log#L66) |
| 3 | 关缓存，重复 B | 2 | 3.829 | +0.085 | 603.5 | 14402/16405 | 未见明显劣化，识别 1/2 | [uncached-3 L106/126](latency/uncached-3/server.log#L106) |
| 4 | 同图换词，prefix hit | 6 | 4.307 | 0.000 | 525.2 | 14402/16403 | 可见字幕 A | [base-4 L65/84](latency/base-4/server.log#L65) [again-4 L65/84](latency/again-4/server.log#L65) [end-4 L65/84](latency/end-4/server.log#L65) |
| 4 | 原句 B，内存命中 | 4 | 3.728 | -0.579 | 2.1 | 14402/16403 | 未见明显劣化 | [base-4 L102/120](latency/base-4/server.log#L102) [end-4 L102/120](latency/end-4/server.log#L102) |
| 4 | 回到 A，磁盘命中 | 2 | 3.797 | -0.510 | 19.9 | 14402/16403 | 可见字幕 A | [base-4 L139](latency/base-4/server.log#L139) [end-4 L139](latency/end-4/server.log#L139) |
| 4 | 换图换词，prefix miss | 2 | 4.457 | +0.150 | 636.2 | 14402/16399 | 未见明显劣化 | [rotate-4 L65/84](latency/rotate-4/server.log#L65) |
| 4 | 关缓存，换词 | 2 | 4.381 | +0.074 | 603.1 | 14402/16402 | 未见明显劣化 | [uncached-4 L66/86](latency/uncached-4/server.log#L66) |
| 4 | 关缓存，重复 B | 2 | 4.414 | +0.107 | 603.3 | 14402/16402 | 未见明显劣化 | [uncached-4 L106/126](latency/uncached-4/server.log#L106) |

同图换句时 [L61–62、80–81](latency/base-3/server.log#L61) 是 `prefix=hit`、`prompt=miss`，视觉前缀可用，仍需文本编码。原句 B 连续重跑 [L99、117](latency/base-3/server.log#L99) 为 `cache prompt=hit`。再切回 A，[L135–136](latency/base-3/server.log#L135) 出现 `prompt_cache=hit` 和 `prompt=miss`，磁盘读回复用。后两种均没有再次执行完整文本推理。关缓存对照仍用同一 B 重跑。A→B→B 的差值还会受墙钟波动影响。

[换图组](latency/rotate-3/plan.json)按 A、B 分别取此前 320×512 的两张不同原片尾帧，替换参考图和首帧，INT8 与 FP16 的图像哈希逐一相同。实测 [L61–62、80–81](latency/rotate-3/server.log#L61) 均为 `prefix=miss`、`sheet=miss`、`keyframes=miss`、`overlap=on`。这里测到整个编码阶段，包含图片编码与重叠执行，不宜把阶段差全算给文本。换图时编码 INT8 为 635 / 636 ms，FP16 为 649 / 647 ms。固定图关编码缓存时，INT8 为 604 / 603 ms，FP16 为 616 / 616 ms。固定图且开缓存的 fp 组仅首段需要编码图片。编码精度以 [CLI 配置](latency/rotatefp-3/plan.json) 为准，引擎没有逐作业打印编码算术精度。

解码侧日志直接打印 [ViT3DDecoder int8:bf16](latency/bf-3/server.log#L63)。换词解码约 1.267 / 1.268 秒，常规 INT8 约 1.11 秒，慢约 0.15 秒。两档的眼线、发际和衣领格纹都未见稳定改善。

## 组合、跳步与时间预算

配置链每次只调整一个变量，复测则保持原配置。gcheck 是 low 加 Graph on。kref 是 k10 加 ref-cache on。stack 在 kref 上加 step-cache reuse。stack0 再将 warmup 改为 0。vk10、vkref、vstack0 在相应的 INT8 解码配置上只更改 `vae-video-dec=int4`，vcheck 独立复测 vkref，vconfirm 独立复测 vk10。另从默认 tea 单独调整 step-cache-thresh。这里按请求步数分档，实际跳步的结果不可视作等量模型计算。

### 3 步

| 配置（继承见正文） | A · B 秒 | p50 秒 | Δ 秒 | 编码·DiT·解码 ms | 峰值 MiB | 抽帧观察 | 日志 |
|---|---|---|---|---|---|---|---|
| low + Graph on | 3.659 · 3.663 | **3.661** | -0.083 | 523 · 1540 · 1117 | 14406/16403 | 未见明显破损 | [gcheck-3 L65/84](latency/gcheck-3/server.log#L65) |
| k10 + ref on | 3.570 · 3.573 | **3.571** | -0.173 | 522 · 1470 · 1110 | 14406/16403 | 眼线仍清楚 | [kref-3 L65/84](latency/kref-3/server.log#L65) |
| kref + reuse | 3.590 · 3.595 | **3.593** | -0.151 | 524 · 1469 · 1117 | 14406/16403 | 脸型可辨，嘴型变化 | [stack-3 L65/84](latency/stack-3/server.log#L65) |
| stack 改 warmup 0 | 3.547 · 3.577 | **3.562** | -0.182 | 529 · 1416 · 1118 | 14406/16403 | 视线变化，衣领偏软 | [stack0-3 L65/84](latency/stack0-3/server.log#L65) |
| k10 + 解码 int4 | 3.296 · 3.274 | **3.285** | -0.459 | 522 · 1522 · 787 | 13208/15205 | 眨眼时眼缘偏软 | [vk10-3 L65/84](latency/vk10-3/server.log#L65) |
| vk10 独立复测 | 3.307 · 3.303 | **3.305** | -0.439 | 519 · 1522 · 789 | 13208/15205 | 眼线可辨 | [vconfirm-3 L65/84](latency/vconfirm-3/server.log#L65) |
| kref + 解码 int4 | 3.305 · 3.622 | **3.464** | -0.280 | 520 · 1469 · 812 | 13208/15205 | 眼线、衣领可辨 | [vkref-3 L65/84](latency/vkref-3/server.log#L65) |
| vkref 独立复测 | 3.257 · 3.232 | **3.245** | -0.499 | 520 · 1469 · 784 | 13208/15205 | 发际与眼线可辨 | [vcheck-3 L65/84](latency/vcheck-3/server.log#L65) |
| stack0 + 解码 int4 | 3.184 · 3.164 | **3.174** | -0.570 | 523 · 1415 · 789 | 13208/15205 | 眼缘偏软，姿态有变 | [vstack0-3 L65/84](latency/vstack0-3/server.log#L65) |
| tea 阈值 1.4 | 3.777 · 3.755 | **3.766** | +0.022 | 529 · 1666 · 1113 | 14402/16397 | 五官清楚，未跳步 | [skip-3 L67/87](latency/skip-3/server.log#L67) |

### 4 步

| 配置（继承见正文） | A · B 秒 | p50 秒 | Δ 秒 | 编码·DiT·解码 ms | 峰值 MiB | 抽帧观察 | 日志 |
|---|---|---|---|---|---|---|---|
| low + Graph on | 4.142 · 4.164 | **4.153** | -0.154 | 530 · 2051 · 1117 | 14406/16403 | 未见明显破损 | [gcheck-4 L65/84](latency/gcheck-4/server.log#L65) |
| k10 + ref on | 4.099 · 4.047 | **4.073** | -0.234 | 524 · 1944 · 1116 | 14406/16403 | 眼线仍清楚 | [kref-4 L65/84](latency/kref-4/server.log#L65) |
| kref + reuse | 4.046 · 4.078 | **4.062** | -0.245 | 523 · 1945 · 1122 | 14406/16403 | 脸型可辨，嘴型变化 | [stack-4 L65/84](latency/stack-4/server.log#L65) |
| stack 改 warmup 0 | 3.952 · 3.945 | **3.948** | -0.359 | 523 · 1851 · 1114 | 14406/16403 | 视线变化，衣领偏软 | [stack0-4 L65/84](latency/stack0-4/server.log#L65) |
| k10 + 解码 int4 | 3.777 · 3.772 | **3.775** | -0.532 | 521 · 2023 · 790 | 13208/15203 | 眨眼时眼缘偏软 | [vk10-4 L65/84](latency/vk10-4/server.log#L65) |
| vk10 独立复测 | 3.783 · 3.766 | **3.775** | -0.532 | 518 · 2023 · 789 | 13208/15205 | 眼线可辨，识别 1/2 | [vconfirm-4 L65/84](latency/vconfirm-4/server.log#L65) |
| kref + 解码 int4 | 3.729 · 3.722 | **3.726** | -0.581 | 522 · 1944 · 789 | 13208/15205 | 眼线、衣领可辨 | [vkref-4 L65/84](latency/vkref-4/server.log#L65) |
| vkref 独立复测 | 3.716 · 3.739 | **3.727** | -0.580 | 521 · 1944 · 786 | 13208/15205 | 发际与眼线可辨 | [vcheck-4 L65/84](latency/vcheck-4/server.log#L65) |
| stack0 + 解码 int4 | 3.660 · 3.635 | **3.647** | -0.660 | 521 · 1850 · 794 | 13208/15205 | 眼缘偏软，姿态有变 | [vstack0-4 L65/84](latency/vstack0-4/server.log#L65) |
| tea 阈值 1.4 | 4.313 · 4.308 | **4.310** | +0.003 | 527 · 2222 · 1110 | 14402/16399 | 五官清楚，未跳步 | [skip-4 L69/90](latency/skip-4/server.log#L69) |

- **解码更值得先试**。解码单独换 INT4，3 / 4 步为 3.411 / 3.981 秒，较题给省 0.333 / 0.326 秒。日志 [L19、63、82](latency/dec4-3/server.log#L19) 仍读 INT8 文件，但执行精度为 `w4a4`。解码本身只用约 0.79 秒，作业 Dedicated 峰值从 14402 降为 13204 MiB。
- **保留首步 dense**。固定 INT8 解码时 k10 的换词 p50 为 3.626 / 4.107 秒，较题给省 0.118 / 0.200 秒。改为全稀疏 all10 只再省 0.053 / 0.061 秒，且三步 B 句转写不全。kref 上多开 reuse，DiT 仅相差约 1 ms，日志并未证明两种缓存同时有效。提高 tea 阈值到 1.4 也未触发跳步，见 [3 步 L64、84](latency/skip-3/server.log#L64) 和 [4 步 L65–66、86–87](latency/skip-4/server.log#L65)。
- **vkref 的离散性**。保留首步 dense、INT4 解码、开启参考缓存，合并两轮 n=4 的 p50 为 3.281 / 3.726 秒，节省 0.463 / 0.581 秒。但 3 步第一次启动为 3.464 秒，第二次为 3.245 秒，只有 2/4 条达标。[第一轮 B 句](latency/vkref-3/02-change.json#L18) 的 I/O 达 530 ms。4 步为 4/4 条达标。2 次或 4 次的小样本不足以断言稳定达标。
- **重复输入**。内存完整命中相对题给省 0.582 / 0.579 秒，磁盘完整命中省 0.495 / 0.510 秒。不能把这部分叠加到换台词收益上。
- **最快组 vstack0** 在 INT4 解码下用 Spark on、min-rows 4096、topk 0.1、warmup 0、ref-cache on、step-cache reuse，Graph off。两档进程专用 / 整卡峰值均为 13208 / 15205 MiB。实际参考缓存为 ON，reuse 的额外贡献未证实。4 条换词转写匹配。该组设置为全稀疏，单独的 all10 路径已核实，组合本身未再挂分析器。不能据此确定长期稳定。
- **未来升档预算**。以 +1.100 秒只作预算，最快组仍缺 0.530 / 0.440 秒。若节省额原样延续，算术估算约 4.274 / 4.747 秒。此前 [REPORT](REPORT.md) 实测升档代价分别约 +1.125 和 +1.256 秒。没有在新分辨率上验证这些开关，不能线性外推为实测值。

## 样片与复核

按同一行的配置、同一列的台词和帧号对比。主拼图抽原片第 18、52、90 帧（从 0 起），覆盖嘴型、眼线、发丝和衣领。W 为首段，A、B 为两条计时台词。拼图缩略仅供查阅，原始 MP4 保留在对应目录。不能用抽帧证明没有短时闪烁或音画完全同步。

| 对照 | 3 步 | 4 步 |
|---|---|---|
| Spark 门槛、topk、warmup | [主图](latency/spark-3.png) · [补充](latency/topk-3.png) | [主图](latency/spark-4.png) · [补充](latency/topk-4.png) |
| 图回放、参考及步缓存 | [Graph](latency/graphs-3.png) · [缓存](latency/cache-3.png) · [步缓存](latency/steps-3.png) | [Graph](latency/graphs-4.png) · [缓存](latency/cache-4.png) · [步缓存](latency/steps-4.png) |
| VAE 和换图 | [精度](latency/vae-3.png) · [换图](latency/rotate-3.png) · [INT4](latency/dec4-3.png) | [精度](latency/vae-4.png) · [换图](latency/rotate-4.png) · [INT4](latency/dec4-4.png) |
| 启动与复用 | [驻留](latency/residency-3.png) · [复测](latency/recheck-3.png) · [复用](latency/text-3.png) | [驻留](latency/residency-4.png) · [复测](latency/recheck-4.png) · [复用](latency/text-4.png) |
| 速度候选 | [组合](latency/combos-3.png) · [INT4 组合与跳步](latency/speed-3.png) | [组合](latency/combos-4.png) · [INT4 组合与跳步](latency/speed-4.png) |

**具体风险**。实看 [w0-4 的 A 句](latency/subtitles-4.png) 在第 36、52、68、90 帧出现未要求的字幕。ref-3、dec4-3 及最后一轮默认对照 end-4 的 A 句也有，[底部局部](latency/flags.png)可核对。固定 seed 和输入后，重启对照本身也有转头、露齿和眼神差异，不能把每处变化都归因于开关。尤其不能把生成的文字直接归因于 VAE 解码精度。

[qa.csv](latency/qa.csv) 保存解码后的逐帧差异统计、音视频包哈希和离线 SenseVoice 转写。跨进程像素差受姿态影响，不拿它当主观质量分数。表内“识别”只标出未全数匹配的行，按去标点后的中文比较。比如 [all10-3 的 B 句](latency/all10-3/02-change.mp4) 只识别到“窗外的阳光真好今”。识别差异提示漏词风险，也可能含识别误差。

[3 步细节](latency/fastest-3.png)和[4 步细节](latency/fastest-4.png)对比 base、vk10、vstack0 的第 26 和 73 帧。最快组未见明显身份崩坏，4 步 B 的[第 70–76 帧](latency/motion-4.png)在转头、眨眼时眼缘变软。vk10 的 3 步 A 第 73 帧也有类似现象。两组眼神、表情和基线不完全一致。vconfirm 是 vk10 复测，vcheck 是 vkref 复测，skip 只是阈值实验名称，日志实为 compute。

### 数据完整性与复跑

[measure.py](latency/measure.py) 复用原 [bench.py](bench.py) 的作业与媒体校验，[extra.py](latency/extra.py) 补充换图、组合与阈值，[trial.py](latency/trial.py) 保留关闭预加载时的状态原因。[summarize.py](latency/summarize.py) 复核响应、前后渲染计数、日志与两套显存采样。[qa.py](latency/qa.py) 和 [screen.py](latency/screen.py) 只处理原片。复跑应在新的空白研究输出目录里执行，保留到上一级原始脚本和模型路径的相对关系。程序只停止自己创建的 PID，进程记录中的 `exit 1` 是 Windows 主动终止子服务后的退出值，成功与否另核对每个作业的 `status=completed`。

两次 Nsight Systems 诊断在 FFmpeg 读取 PNG 时[提前中断](latency/traceA/failure.txt)。改用 [CUPTI 回调](latency/kernels.cpp)，仅为独立诊断进程设置 CUDA 分析器。使用 NVIDIA 12.8 的本地临时构建依赖，无需改应用或驱动。Activity 缓冲没有返回有效计时记录，`cupti.log` 中的 `0 GPU records` 指该缓冲。路径证据来自 [Driver API 启动日志](latency/cupti/check-3/launch.tsv) 的成功返回码与内核符号。[paths.py](latency/paths.py) 按作业顺序、启动序号间隔和采样器调用分组。每项都有对应完成的作业响应，未使用诊断作业作延迟或显存比较。

共 246 份非分析器作业记录，另列诊断。测试结束后[现场核验](latency/cleanup.txt)确认无 Tela 进程，8870、8766、18767 均无监听。未改线上代码、发布尺寸或提交 Git。分析工具的构建文件留在研究目录，不参与服务启动。
