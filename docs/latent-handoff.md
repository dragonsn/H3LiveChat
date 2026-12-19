# H3 跨请求尾部潜码接续

**复现实测请使用 [context-18769-web.patch](../patches/context-18769-web.patch) 和 [私有 Tela 补丁 `context-18769-tela.patch`](../patches/README.md)。** [逐段证据和编译说明](context-18769.md) 对应实际 GPU 出片的协议。其余补丁是独立试验，不能混用。同批视频的两次人脸复核分别每 5 帧和每 10 帧取样，并采用不同的对齐实现，数值有差异，但两次均显示单帧相似度最高，latent 最低。

## 三路跨请求对照与建议

**先保留线上默认值，下一轮隔离验证优先用 latent canvas。** 这组有真实的跨请求潜码数据。以下针对共享工作区 [18769 实验](context-18769.md) 的同源六段续片独立复算，后文 keyframe-v1 属于另一个实验，不共享结果。完整的[方法、代码和每轮数据](h3-prefix.md)及[原始指标](h3-prefix-fork.json)可复核。

| 每路两段，各发布 100 帧 | 单帧 tail | latent canvas | 1 秒视频 ref |
|---|---:|---:|---:|
| 第二轮末秒 R/G 相对父段 1.1376 的变化 | +0.0644 | +0.0152 | −0.0137 |
| 两段平均 E100 | 11.84% | 13.22% | 15.03% |
| 两段平均 S/σ | .695 | .752 | .816 |
| 接缝平均 MAE，越低越好 | 7.65 | 10.17 | 20.38 |
| 第二轮相对共同父尾的人脸余弦中位数 | .581 | .505 | .552 |
| 字幕候选帧，已抽帧复核 | 0/200 | 0/200 | 44/200 |
| 平均渲染耗时 | 4.126 s | 3.716 s | 4.603 s |
| 平均就绪加音轨起声 | 4.294 s | 4.045 s | 4.947 s |

潜码首声代理快约 249 ms，视频 ref 慢约 652 ms，未测浏览器端到端播放。潜码缩小了末秒色偏，未见字幕增加，但身份分数、接缝和边缘均未胜过单帧。单角色两轮不足以证明长期稳定。[指定原帖](https://www.reddit.com/r/StableDiffusion/s/wiQq6YRBJd) 的视觉上下文值得对照，本组视频 ref 未达到文中所述接缝效果。

**补丁只能成对使用，不能叠加。** 本次独立交付的[前缀 Web 补丁](../patches/h3-prefix-web.patch)与前缀 [私有 Tela 补丁 `tela-0.5.19-handoff.patch`](../patches/README.md)使用 `H3_HANDOFF=off|latent|video`，默认 off。保存最后 7 个潜时间步，取末 2 步填入完整 canvas，内部前缀遮罩锁定。按实际选中的父段索引，不传旧 PNG，缺码拒绝。GPU 样本来自 18769 同算法实现，前缀补丁另加 `tail-v1` 能力握手，已单独过 CPU 和模拟 HTTP 验证，未替换线上程序。旧 8766 无法热启用。详见[前缀开关、尺寸、复算与部署边界](h3-prefix.md)。

## 18769 实验记录与单张尾帧指标

下表使用同一批视频，色偏与边缘仅看最后一帧。上表的末秒均值和整段均值用于减小单帧动作的影响。以下保留独立实验的配套代码与测量口径。

**这组真实出片对应 [context-18769 Web](../patches/context-18769-web.patch) 和 context-18769 Tela（[私有 Tela 补丁 `context-18769-tela.patch`](../patches/README.md)），两者配套，默认关闭，未上线。** [完整做法、逐段结果、风险和复现步骤](context-18769.md) · [原始测量](context-18769-scores.json) · [画面对照](context-18769-samples.jpg) · [字幕抽查](context-18769-strips.jpg)。同一进程在 h3_render 后按任务保留最后 7 个潜时间步，下一请求用其中末 2 步锁定 canvas 前缀。已验证 100→107 和 124 帧。Web 环境变量 `H3_HANDOFF=off|latent|video`，latent 需要在计划维护时用补丁版替换原版 serve，视频模式用上一段末 1 秒无声参考。没有改线上启动配置。

按 [SatoDive 原帖](https://www.reddit.com/r/StableDiffusion/comments/1wdn30w/i_managed_to_extend_videos_to_any_length_in/) 的视觉上下文思路并列测试。320×512，银发仙女，同一父片，每路两次续接。色偏和边缘取第二段发布尾帧相对共同起点的变化，其余时间与接缝取两次均值。

| 路线 | ΔR/G | ΔE100 百分点 | ΔS/σ | 接缝 MAE | 渲染 s | 就绪加音轨起声 s | 见字幕段 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 单帧 | +0.06113 | −2.656 | −0.1535 | 7.65 | 4.126 | 4.294 | 0/2 |
| latent canvas | +0.01379 | +0.621 | −0.0186 | 10.17 | 3.716 | 4.045 | 0/2 |
| 视频 ref | −0.01494 | −0.714 | −0.0766 | 20.38 | 4.603 | 4.947 | 1/2 |

建议先小范围验证 latent。三路角色主要特征都在，但第二段对共同起点的 SFace 余弦中位数为单帧 0.594、latent 0.469、视频 0.545。latent 人脸相似度最低，未证明长链身份稳定。latent 红偏较小，接缝比单帧差，未观察到字幕变多。视频参考出现字幕且接缝最大。首声估算相对单帧分别 −249 ms 和 +652 ms，不含浏览器、排队和 LLM。本例像素链边缘变软，无法证明已解决逐轮锐化。实验进程已关闭。

## 独立的 keyframe-v1 方案与归档复算

以下内容来自工作区内另一个独立实验，开关、上传协议和证据范围不同。不要叠加补丁或把上面的 GPU 数字用于该方案。

**2026-12-14，实验补丁，默认关闭，未上线。** 当前 0.5.19 的 HTTP 接口无法取回上一任务的输出潜码。这里改同一个 serve 的输出与输入，不起第二个推理进程。原二进制不会自动获得新功能。本轮没有重启、注入、替换进程、提交线上任务或写入用户的 `state/current.json`。该方案本身没有跨请求出片，不能直接沿用前缀掩码实验的结论。

## 交付和开关

- [Web 补丁](../patches/latent-handoff-web.patch) 针对 `releases/director-20261213-live`，与 `runtime/web-8870.owner.json` 中的启动目录一致。仓库根目录 `app/` 采用另一套参考图和导演协议。
- [私有 Tela 补丁 `latent-handoff-tela.patch`](../patches/README.md) 针对 `tools/tela-source/v0.5.19`。两个目标都被 Git 忽略，故提交形式为独立补丁。本机修改副本在 `releases/latent-handoff/app` 和 `releases/latent-handoff/tela/native`，仅供核查，未复制运行状态。
- Web 进程环境变量 `H3_LATENT_HANDOFF=1` 才启用，未设或其他值关闭。服务端仅对带 `X-H3-Handoff: keyframe-v1` 的创建请求导出。普通请求不追加参数、文件或下载。开关关闭保留原始对白像素链、待机 `tail-v4` 键、原有软化开关及媒体发布流程。
- 需要计划维护窗口将两个补丁分别应用到对应源码副本，按原 0.5.19 构建配置重编含 H3 pipeline 的引擎及 serve，一起部署。先验证 `GET /health?handoff=1` 有上述响应头，再在隔离会话开启 Web 开关。不要在有会话的机器并行加载另一份模型。未打补丁的服务会在新路径 POST 前被拒绝。回滚只需在下次 Web 启动时关闭开关，原像素预览仍可用。
- 切换时旧会话没有潜码，必须从新镜头开始。缺文件、错误尺寸、校验失败、旧服务均不会用父段 PNG 补救。对白报错，后台待机放弃该候选。首次无父段可用角色原图或初始待机素材。显式 reset、身份、年龄或场景编辑切断旧链，沿用新镜头的参考策略。

以下在仓库根目录执行，仅检查补丁和离线测试。原生测试使用 VS x64 Developer Shell，`CUDA_PATH` 指向本机 Toolkit 根目录。无需打开任一端口。

```powershell
git apply --check --directory=releases/director-20261213-live patches/latent-handoff-web.patch
$env:TELA_REPO = (Resolve-Path ../tela).Path  # 私有 h3livechat 分支，可改为实际路径
git -c core.autocrlf=false apply --check --no-index --directory=tools/tela-source/v0.5.19 "$env:TELA_REPO/patches/latent-handoff-tela.patch"
.venv/Scripts/python -X utf8 scripts/test_latent_handoff.py
.venv/Scripts/python -X utf8 scripts/test_latent_native.py
```

## 为什么不能直接读缓存

启动命令为 `tela.exe serve --listen 127.0.0.1:8766`，含 `--encode-cache on --ref-cache off`。启动时只读健康检查返回 0.5.19。此版本 `native/apps/tela/render.cpp:500–522` 的 latent 写出属于 `--request` 分支。`serve/routes.cpp:578–579,715–724` 固定生成 MP4，仅接受视频 variant。`serve/jobs.cpp:272–280` 保存 MP4，结束后清掉上传临时文件。`models/h3/pipeline/encode.cpp` 中 `cache.refresh` 缓存输入条件，没有按任务保存采样输出。

真正可取的位置在 `native/include/h3/engine.h:85–100`、`native/src/models/h3/pipeline.cpp:538–549` 和 `native/src/engine/engine.cpp:290–291,713–721`。最终 `dit_result.video` 在同次解码后仍留在主机，C API 返回 `out.latent` 与 `h3_output_spec`。`last_result` 随后会被其他请求覆盖或清空，不能在 HTTP 下载时再查全局最后结果。

## 实际路径和边界

1. `serve/http.cpp::execute_render` 在 `render_mu` 内、同一次 `h3_render` 之后调用 `serve/latent_tail.h::write_tail`。按通道取 `video[:, -2:, :, :]`，保存 F32 safetensors，键 `video`，元数据 `h3_handoff=keyframe-v1`。直接截文件尾字节会只取到末尾通道。每个任务独立命名，`jobs.cpp` 在完成时登记，同 MP4 计入工作目录配额，复用 ArtifactFile 清理和下载生命周期。`GET /v1/videos/{id}/content?variant=latent-tail` 按任务取回，普通 content 仍是 MP4。
2. `app/media.py::_render` 校验服务能力，下载后检查格式、数值和尺寸，再原子写入 Web 私有 `cache/keyframe-v1/<相对于 runtime 的路径>/*.tail.safetensors`。`runtime` 被挂载为 `/media`，因此不在里面存潜码。`app/handoff.py::bind/prepare` 从选定父段定位文件，核对两次读取间的 SHA-256，使用 `data:application/x-safetensors;base64,...` 上传 `canvas`。续段去掉 `refs` 和 `first_frame`，不保留悬空的 `<Picture 1>`。`render_spec.cpp:39,245–265,712–721` 支持此 MIME。
3. `app/native_worker.py::worker` 使用已提交的导演版本及该版本选中的待机父段，同轮后续片用刚提交的片段。`app/idle.py::generate` 复用同一套协议，缓存键包含版本、来源和潜码摘要，不做像素软化。发布和版本检查保留，预取未采用的子段不会变成全局“最新潜码”。仍为浏览器预览、导演状态指针和回滚写 PNG。不会把这个 PNG 的内容送回模型。
4. H3 输入宽高须是 32 的倍数，空间下采样 16。320×512 竖屏得到 `[24,2,32,20]`，数据 122,880 字节，实测含头 123,008 字节。`geometry.cpp::round_up_frames/latent_frames` 给出视频网格 `F=5+17n, T=2+5n`。100 帧请求向上取整到 107 帧、T=32，124 帧为 T=37。保存最后两个潜时间步，单独解码的网格长度为 5 帧，时域感受野和边界填充使它不等同于最后 5 张独立 RGB。取原生采样尾部，发布时 107→100 的抽帧仍保留末帧。
5. 原版 `pipeline/inpaint.cpp::read_latent_canvas` 强制整段长度一致，禁止 latent 与 mask/facefix 同用。补丁只对带协议标记的短张量放行。`pipeline/encode.cpp::pack_request` 在输入缓存之后把它作为 `engine::Keyframe{0,...,2,h,w}` 加到本次条件副本，关掉条件噪声混入（`visual_aug=1`），把 320 个额外条件 token 计入显存估算。`pack.cpp:275–283,418–421,676,722–745` 按时间和空间 patch 化后进入 `cond_video`。它是软条件，无旧帧拼接、无硬锁、无补零画布、无音频回输，也不裁首音。仅接单窗 100/124，拒绝显式多窗及自动拆窗。带元数据的文件不能丢弃元数据后重新保存。
6. Web 侧尚无独立过期回收策略，约每千段 123 MB，取消或发布失败也可能遗留未引用文件。存储隔离沿用原有全局导演版本及父路径语义。换 checkpoint 或 VAE 必须另开链，当前张量未绑定权重指纹。

## 现有素材 A/B 复算

**本表只评估既有像素链与同请求窗内潜码链。新补丁的跨请求 A/B 尚未出片。** 来源为 `evidence/latent-ab/controlled-fixed-camera/` 中的 `pixel.mp4`、`pixel-1.mp4`、`latent.mp4`、`ab.json`、`*.request.json` 和 `latent.log`。用首轮两片，未挑 retry。复算两次，结果文件 SHA-256 一致。见[逐项结果、视频哈希和人脸抽样](latent-handoff-ab.json)及[复算脚本](../scripts/measure_latent_handoff.py)。

两组同三句台词、参考图、seed 43、512×320、24 fps、4 步、Euler ancestral，四次请求均无 encode cache 命中。像素组 3×124 帧，固定原图 refs，首帧为原图或上一段尾 PNG，22 帧交叉淡化后 328 帧。潜码组一次 328 帧，日志 `W=37, S=30, O=7, warmup:2:22`，前两步顺序传 7 个时间步，后两步联合采样。相较线上竖屏双 PNG、3 步对白及新补丁的两个潜时间步条件，构图、参考方式、窗口及转码均有差异，不能把差值归因于单个变量。

| 指标 | 像素链 | 窗内潜码链 |
|---|---:|---:|
| R/G 首秒 → 末秒 | 0.96544 → 0.97952 | 0.96609 → 0.96836 |
| R/G 增量 | +0.01408 | +0.00226 |
| E100 首秒 → 末秒 | 8.860% → 9.293% | 8.855% → 9.120% |
| E100 增量 | +0.433 个百分点 | +0.265 个百分点 |
| S/σ 首秒 → 末秒 | 0.80698 → 0.81456 | 0.82473 → 0.83570 |
| S/σ 增量 | +0.00758 | +0.01097 |
| SFace 相对各自首帧，中位数 / 最低 / 末帧 | 0.514 / 0.263 / 0.584 | 0.546 / 0.234 / 0.234 |
| 字幕疑似帧 / 总帧，峰值分 | 0/328，352 | 0/328，443 |
| 完整耗时（含像素组合成 0.279 s） | 15.398 s | 13.370 s |
| 首个 HTTP 成片耗时 | 5.038 s | 13.370 s |
| 首个成片内音频起点 | 0.120 s | 0.370 s |
| 首个 HTTP 成片耗时 + 音频起点 | 5.158 s | 13.740 s |

- **颜色与边缘**。全帧逐帧算 mean(R)/mean(G)，8 位 OpenCV 灰度上用无缩放 3×3 Sobel 欧氏幅值 G，E100 为 G>100 的面积百分比，S/σ 为 mean(G)/std(Y)。首末各 24 帧取均值。此样本红绿比及强边面积变化更小，但归一化梯度增幅更大，不能说已经解决边缘强化。
- **身份**。YuNet 取最大脸，五点对齐后用 SFace INT8 算余弦。每 12 帧及最后一帧各测一次，两组各 29/29 检出，统计中位数排除首帧自身。窗内组尾部三次为 0.346、0.280、0.234，末端稳定性存疑。没有跨请求身份保证，也不能凭低分断定换人。
- **字幕**。按发布版 `app/adaptive.py::score` 在原生 I420 亮度平面固定下方区域逐帧检测，阈值 500。未观察到增加。该指标会漏检其他位置、字色或尺寸，不是 OCR。档案两组 ASR 严格匹配均失败，不能据此声称台词完全保真。
- **时延**。历史整段快 2.029 s。按分段先播假设，用 `app/native_asr.py::read_audio` 的 10 ms RMS 窗取首个活跃块。相对像素首段，窗内组片内晚 250 ms，计入等待首个 HTTP 文件则晚 **8.582 s**。这是服务侧估算，未含导演、发布、网络播放缓冲。新方案仍逐段提交，新增下载计入 `timing.latent_tail_s`，新首声差值未测，不能套用 8.582 s。

复算使用本机 YuNet 和 [OpenCV Zoo SFace INT8](https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_recognition_sface/face_recognition_sface_2021dec_int8.onnx)，权重 SHA-256 见 JSON。离线执行 `.venv/Scripts/python scripts/measure_latent_handoff.py --sface releases/latent-handoff/sface-int8.onnx`。省略权重仅得到灰度相关性，不可与表中的人脸分数混用。

## 验证范围

- 两份补丁 `git apply --check` 通过。MSVC C++20 `/Zs` 对 http、jobs、routes、inpaint、encode 五个编译单元通过。
- [原生 CPU 测试](../scripts/test_latent_native.py) 在临时副本应用补丁，取出实际网格函数和 reader 原文，链接 Tela safetensors 读写与 [C++ 用例](../scripts/test_latent_native.cpp)。合成递增 F32 张量的 T=32/37 各接 107/124，四组逐元素核对 30,720 个值通过，错误宽度和非有限值拒绝。未链接完整推理服务，未运行 DiT。
- [Web 测试](../scripts/test_latent_handoff.py) 7 项通过。在临时目录与模拟 HTTP 传输上验证两轮 worker、对白到待机再到待机、父项选择、缺失与损坏、取消、旧服务零 POST、关闭时原版 HTTP 方法/URL/头/正文逐字节相同及原待机键相同。未验证不同 GPU 运行之间的 MP4 字节确定性。
- 本次开始时 8766 为 Tela PID 98408，8870 的 Web 启动及子进程为 88456、54764。18:07 左右只读复查连接失败，三个 PID 和两端口监听均已消失，原因未确认。18:10:48 再查仍无监听。没有发出任何停止或恢复命令。维护窗口后仍需在非生产环境用相同竖屏素材、seed、台词和步数进行两条独立请求链的短测，核对父码摘要、实际解码、接缝、身份、字幕及首声，之前保持关闭。
