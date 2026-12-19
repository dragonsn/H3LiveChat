# H3 跨轮三路实测与前缀补丁

2026-12-14 · **保持默认关闭，优先试验 latent canvas。** 两轮后，潜码链的末秒 R/G 比单帧更接近父段，首声代理平均快 249 ms，未观察到新增字幕。但接缝像素误差和人脸相似度均输给单帧，边缘也没有全面改善。视频 ref 在本例的接缝、首声和字幕上代价最大。

## 同源短链

在共享工作区发现并复核了独立实验 `D:/tmp/h3-handoff-18769` 已完成的输出。我没有启动、停止或向该实验提交任务。已将本组 [原始任务、时间记录、MP4、真实尾码及实验脚本](../evidence/latent-handoff/fork/) 留在本机，另有 [逐段指标和 SHA-256](h3-prefix-fork.json)、[抽帧图](../evidence/latent-handoff/fork/review.jpg) 和 [CPU 复算脚本](../scripts/audit_h3_prefix.py)。图从上至下为 root、p1、p2、l1、l2、v1、v2。媒体目录被 Git 忽略。

父段来自发布目录 `runtime/3d1cacbf389f/0001.tail.png` 和该段的请求描述，生成共同 root 后才分叉。每路第二轮只使用各自第一轮。第一轮顺序 p/l/v，第二轮 v/l/p。两轮 seed 分别为 20261222、20261223，同轮台词一致，主体引用随输入改为 Picture 1、The same person 或 Video 1。RTX 4090，FL2VA，320×512，24 fps，3 步，CFG 1，Euler ancestral，原生音频，关闭字幕修复。每次独立请求 100 帧，返回 107 帧，发布 100 帧。六次任务的 cache_hit 均为 false。另有 [124 帧无声待机](../evidence/latent-handoff/fork/idle.json) 接 l2，服务端耗时 4.407 秒。没有多轮待机对照。

| 分支 | R/G | E100 % | S/σ | 接缝 MAE | 人脸余弦 | 渲染 s | 就绪 s | 音轨起声 s | 首声代理 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| root | 1.1356 | 13.66 | .780 | — | .590 | 4.704 | 4.880 | .11 | 4.990 |
| 单帧 1 | 1.1425 | 11.92 | .713 | 8.07 | .624 | 3.980 | 4.142 | .00 | 4.142 |
| 单帧 2 | 1.1659 | 11.76 | .677 | 7.23 | .581 | 4.273 | 4.447 | .00 | 4.447 |
| 潜码 1 | 1.1138 | 12.92 | .750 | 8.88 | .562 | 3.843 | 4.017 | .06 | 4.077 |
| 潜码 2 | 1.1224 | 13.52 | .753 | 11.47 | .505 | 3.589 | 3.774 | .24 | 4.014 |
| 视频 1 | 1.1297 | 15.28 | .855 | 16.78 | .607 | 4.583 | 4.836 | .16 | 4.996 |
| 视频 2 | 1.1292 | 14.79 | .778 | 23.98 | .552 | 4.623 | 4.877 | .02 | 4.897 |

- 发布片逐帧求 mean(R)/mean(G)，8 位灰度上无缩放 3×3 Sobel 欧氏幅值 G，E100 为 G>100 的面积百分比，S/σ 为 mean(G)/std(Y)，再取段均值。末 24 帧 R/G 从父段 1.1376 到第二轮单帧 1.2020、潜码 1.1528、视频 1.1239。画面构图会影响比值。单帧这两段的边缘指标下降，没有重现长待机描边累积。
- 接缝比较父尾与子首的 BGR 平均绝对差，单位为 0–255 灰阶。YuNet 每 5 帧加末帧取最大脸，五点对齐，用 SFace 相对共同父段末帧求余弦中位数，每段 21/21 检出。服装、翅膀、背景可辨，潜码第二轮 .505 低于单帧 .581，无法承诺长期同脸。
- 底部区域 x=10..309、y=434..473，3×3 灰度形态学梯度大于 145 的像素超过 800 即标候选，结合抽帧核对。单帧和潜码各 0/200，视频 44/200，集中于 v1 零基帧 21–64。该规则针对本例校准，不能排除其它区域文字。
- 首声代理为实验脚本就绪用时加发布音轨首个 10 ms RMS 超过 max(0.008, 峰值×5%) 的偏移。两轮均值依次为 4.294、4.045、4.947 秒。潜码音轨本身晚 150 ms，但就绪快 399 ms。视频平均慢 652 ms。未计 LLM、网络播放缓冲或扬声器，样本量不足以预测线上分位数。

## 可选实现

本组与 keyframe-v1 是互斥实验。使用 [Web 补丁](../patches/h3-prefix-web.patch) 配 [私有 Tela 补丁 `tela-0.5.19-handoff.patch`](../patches/README.md)，分别针对 `releases/director-20261213-live` 和 `tools/tela-source/v0.5.19` 的干净副本。不要叠加另一组补丁。此次未部署或重启服务。维护窗口中需要重编含 H3 pipeline 的 Tela 并用它替换同一个 serve。旧二进制没有热加载接口，不能从既有 MP4 还原最终 latent。

1. Web 变量 `H3_HANDOFF` 未设或 `off` 走原链。对白按导演决策可能仅 refs，普通接续和待机可同时有 first_frame。关闭时保留原请求及 tail-v4 待机缓存键。
2. `latent` 先查 `GET /health?handoff=1` 的 `X-H3-Handoff: tail-v1`，缺失则零提交。创建任务附 `X-H3-Tail: 7`，按同一个 job ID 获取 MP4 与 `/content?variant=h3-tail`。原版模型在 `native/src/models/h3/pipeline.cpp:537–549` 已持有最终 DiT 张量，`serve/http.cpp::execute_render` 在渲染锁内通过输出 ABI 复制每通道最后 7 步，随任务清理。encode cache 保存输入特征。CLI 的潜码输出在 `render.cpp:511–522` 的预打包 request 分支。
3. 实测尾码文件 430,160 字节，F32 的 video 为 [24,7,32,20]。空间宽高须为 32 倍数，压缩 16 倍。原生 F=5+17n、T=2+5n。取末 2 步置入下一段 T=32 或 37 的前缀，其余补零。通过 application/x-safetensors 上传整段 canvas，元数据 `h3_live_prefix_v1=2` 让 reader 构造前缀 0、其余 1 的内部 mask，见 `pipeline/inpaint.cpp::read_latent_canvas` 和 `pack.cpp:568–569`。原版禁止外加 mask，直接传短尾会长度不符。2 步独立网格对应 5 帧，不能保证恰好复制最后 5 张 RGB。没有裁掉前缀，存在重复动作风险。只支持单窗 100/124，不跨联合分窗。
4. `video` 用 FFmpeg 从原片尾部取 24 帧，去掉音轨，以 video/mp4 传 refs。原版支持此路径。H3 的 `geometry.cpp::clip_frames` 将 24 帧 guide 对齐至 22，不能假定最后一张恰好被锁住。[SatoDive 原帖](https://www.reddit.com/r/StableDiffusion/s/wiQq6YRBJd) 描述了上一段视觉上下文的效果，未给出与 Tela 等价的参数。本次只验证这一种 1 秒实现。
5. 两种续写都移除上一张 PNG 引用及首帧，PNG 仍作预览和父项定位。按已选父项在私有 `cache/prefix-v1` 原子保存，提交前重验摘要。首个无父镜头或显式重置、身份、年龄、场景切换才允许新起点。旧父项没有对应文件时拒绝续写，待机返回 204。切换模式要从新镜头开始。本机旁文件需与会话一同清理。

## 验证边界

18769 的独立实验实现了相同的 7 步导出、2 步前缀遮罩和 1 秒视频输入。我复核了对应数据和日志。交付补丁另有能力检查、私有缓存与校验，未在 GPU 上重跑最终补丁。两份补丁均通过 git apply --check。MSVC /Zs 通过；[原生 CPU 测试](../scripts/test_h3_prefix.cpp) 对 T=32、37 验证分通道导出和完整掩码，输出见 [cpu.log](../evidence/latent-handoff/cpu.log)。[Web 测试](../scripts/test_h3_prefix.py) 在临时副本应用补丁，验证关闭和未设时的请求正文逐字节相同、旧服务拒绝、真实尾码往返、缺失损坏、视频无声和待机。没有验证跨 GPU 运行的 MP4 位级确定性。

```powershell
git apply --check --directory=releases/director-20261213-live patches/h3-prefix-web.patch
$env:TELA_REPO = (Resolve-Path ../tela).Path  # 私有 h3livechat 分支，可改为实际路径
git -c core.autocrlf=false apply --check --no-index --directory=tools/tela-source/v0.5.19 "$env:TELA_REPO/patches/tela-0.5.19-handoff.patch"
.venv\Scripts\python.exe scripts/test_h3_prefix.py
.venv\Scripts\python.exe scripts/audit_h3_prefix.py evidence/latent-handoff/fork --sface D:/GITHUB/VideoForFather/Saved/FaceIdentity/models/face_recognition_sface_2021dec.onnx
```
