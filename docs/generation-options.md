# 8870 生成选项和编码质量

2026-12-17 00:25 北京时间，独立 Web 进程 PID 82828 已上线。00:25:24 和 00:25:31 检查均为零会话、零连接、Tela 休眠。部署前后 state/current.json 与 runtime/engine.json 的 SHA-256 一致。[部署记录](generation-options/deployment.txt) · [线上页面与 API 核对](generation-options/postdeploy.txt) · [复测结束后的健康状态](generation-options/health.json) · [11 个文件的哈希](generation-options/files.json)

## 改动

- [面板截图](generation-options/panel.png)来自使用临时配置的 Chrome 测试。启动设置移除 steps、sampler、step_cache 和 ref_cache，生成选项保留这四项。清空覆盖时，使用运行中引擎的启动快照。线上已存的 6 步继续有效，清空后回到 4 步、euler、两项缓存 off。删除启动脚本中固定的 euler_ancestral。
- 生成选项保存到 engine.json 的 debug 字段。对白、沉默、待机和续接在组装请求时取一次参数。已提交或已预生成的段沿用原设置。恢复生成默认值只清空生成覆盖，保留 Anchor 和启动设置。原引擎重置仍会恢复整套默认值并重启。
- CRF 预设 27、23、20，自定义整数 0–51。Tela 原始段和 Web 发布段都使用本段 CRF。CRF 0 用 x264 无损模式，文件大，部分播放器可能不支持 High 4:4:4 Predictive。其他值保留原 480k 码率上限。
- 本机 tools/live-7-anchor/native/src/models/h3/options.cpp 将 swiglu-quant 标为 HTTP 允许项，src/plan/make.cpp 支持逐请求 on/off。已增加可见控件和校验。CFG 默认 1.0，prompt-neg 默认空，CFG 大于 1 时才使用负向提示词。本次测试使用线上 chain124 分段模式。
- 分辨率保持 384×640，Spark、VAE、LoRA 和 Anchor 配置未改动。没有修改原生程序、角色、提示词或会话状态逻辑。

## 实机验证

8870 只用于健康检查、读取设置和持有自己的预热会话。验证脚本把已部署 Web 复制到隔离目录，用其真实 /api/engine/config 路由保存临时偏好，后台工作线程向 8766 发起真实请求。只关闭脚本创建的会话。线上角色文件及偏好不参与测试写入。页面核对时 1 个活跃会话是脚本自己的预热会话，复测结束后为 0。[请求、原生日志和任务结果](generation-options/deployed/gpu.json) · [引擎重启记录](generation-options/deployed/gpu.txt) · [原始段和发布段的 x264 参数](generation-options/deployed/quality.json)

| 场景 | Tela 任务 | 步数 | 采样器 | step / ref 请求 | CRF | 原始字节 | 发布字节 |
|---|---|---:|---|---|---:|---:|---:|
| 清空覆盖 | vid_00000077_40294b45 | 4 | euler | off / off | 27 | 379,606 | 234,907 |
| 下一段覆盖 | vid_00000144_1266ffec | 5 | euler_ancestral | reuse / on | 23 | 781,037 | 254,115 |
| 连续待机 | vid_00000258_cb4d094e | 4 | euler | tea / on | 20 | 992,591 | 253,196 |
| 沉默，CFG 1.2 和负向提示词 | vid_00000381_ebbea301 | 4 | euler | off / off | 24 | 694,041 | 256,682 |
| 带参考图的待机 | vid_00000587_951cfbb5 | 5 | euler_ancestral | reuse / on | 23 | 741,839 | 320,709 |
| 重启后新会话 | vid_00000071_15726a16 | 5 | euler_ancestral | reuse / on | 23 | 672,567 | 257,603 |
| 再次清空 | vid_00000149_6fa8fed0 | 4 | euler | off / off | 27 | 479,036 | 247,918 |

Tela 的 schedule 与请求步数一致。切换 SwiGLU 后 perf 记录 OFF(user) 和 ON。带参考图的任务记录 ref_cache=ON，纯 latent 续接缺少可复用参考行，实际显示 OFF。沉默段提交了 cfg=1.2 和 prompt-neg，未单独评价其主观效果。

固定参考图、提示词、种子和 6 步，重复两次 euler 的原始尾部张量 SHA-256 前 12 位均为 bf238d1a4da8。只切换 euler_ancestral 后变为 dbe59e972d07。只开启 reuse 后为 a11f57a2530e，原生日志显示 reuse_cache。只开启 tea 时原生日志记录第 3 步 skip。Tela 默认日志没有打印采样器名称，采样器用提交记录和单变量对照核验。[对照请求和哈希](generation-options/ab.json) · [Tela 日志](generation-options/tela-ab.txt)

## 同源编码对照

取第一段 Tela 原片，以相同方式裁剪至 100 帧、384×640、4.167 秒。调用实际发布函数，关闭额外画面修复，以 CRF 0 的无损发布为参考。码率仅计视频，字节数包含音频及封装。PSNR 和 SSIM 衡量发布时的额外损失。

| CRF | 视频 kb/s | MP4 字节 | PSNR dB | SSIM |
|---:|---:|---:|---:|---:|
| 0 | 14907.9 | 7,793,897 | 参考 | 参考 |
| 27 | 396.0 | 236,407 | 36.093066 | 0.964065 |
| 23 | 443.1 | 260,935 | 36.469464 | 0.967109 |
| 20 | 437.5 | 258,004 | 36.378311 | 0.966576 |
| 51 | 30.8 | 46,179 | 24.933431 | 0.727911 |

本样本中 23 和 20 均优于 27。保留码率上限时质量与体积不一定随 CRF 单调变化。

## 复测方法

在项目根目录用 .venv 中的 Python 运行。以下脚本使用仓库内的正式 release 作为默认代码来源。

1. `scripts/test_generation_options.py` 在临时配置上运行 Chrome 和 API 测试。
2. `scripts/verify_generation_options.py` 要求 8870 无会话且 Tela 休眠。它会创建并关闭自己的两次预热会话，写入 docs/generation-options 下的 gpu.json。
3. `scripts/measure_generation_crf.py` 读取上一步的 gpu.json，对比原始和发布 MP4 的 x264 参数，再对同源画面计算指标。需要保留 runtime 下的实测目录。
4. `scripts/verify_generation_ab.py` 使用上一步生成的参考图和原始请求，另开一个预热会话做单变量对照。执行前检查空闲。

本次上线后复测的 gpu.json 和 quality.json 单独保存在 deployed 子目录，顶层保存上线前对照数据。

## 回归和回滚

[91 项离线回归](generation-options/regression.txt)覆盖角色、语言、相机、沉默、唱歌、换装、Anchor、并行发布及后处理。[超时重连](generation-options/reconnect.txt) · [设置页与 API 边界](generation-options/settings.txt) · [旧版配置及 Spark 状态](generation-options/ui.txt)。Chrome 测试在临时配置中替代了引擎启停操作，实机测试另行验证了 Tela 退出再启动、保存值恢复及清空回落。没有在生产环境触发全局重置。

[Web 补丁](../patches/generation-options.patch)适用于 releases/latent-20261214-live。回滚前运行 PowerShell 7 命令 `./scripts/deploy_generation_options.ps1 -Rollback -CheckOnly`，确认空闲和版本后去掉 `-CheckOnly` 执行。脚本复核进程归属、会话和哈希。
