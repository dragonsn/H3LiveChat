# 18769 实测 · 同一台 Tela 跨请求接续

**推荐先试 latent，默认保持关闭。** 2026-12-14 在 RTX 4090 上用同一个自编译 Tela 0.5.19 进程完成 8 个短任务。旧服务的 HTTP 没有输出 latent 的能力，启用需要在维护时更换该进程使用的程序。测试已停止 18769，显存回到 1639 MiB。未启动 8870 或 8766，未改用户的 state、runtime 和线上程序。

### 哪套代码产生了数据

本节只对应 [私有 Tela 补丁 `context-18769-tela.patch`](../patches/README.md) 与 [Web 补丁](../patches/context-18769-web.patch)。本机有可检查的 `releases/context-18769/app` 和编好的 `releases/context-18769/bin/tela.exe`，SHA-256 为 `269cd26858ee98114489cbeecbf6a483afd5867d082c5caa85bf72f6f8a3148e`。这两个目录被 Git 忽略。不要叠加其他实验协议。GPU 样本用相同的编码与上传算法，实验后把 Web 端文件从实验目录平铺改成了私有目录加摘要，最终集成路径另用 CPU 测试验证。

- Web 进程 `H3_HANDOFF` 未设或 `off` 走原像素路径。设为 `video` 使用上一段原始 MP4 末 24 帧，FFmpeg 去声，H.264 CRF16 编成 1 秒，`data:video/mp4` 加 `<Video 1>`，删除首帧。此模式不依赖导出。设为 `latent` 用以下接口。不要给现有进程同时加载第二个模型。若由 Web 的 engine.py 在维护时启动 Tela，另设 `H3_HANDOFF_TELA` 为编好的 exe 绝对路径，并把原版 bin 放入 PATH 以解析 CUDA 依赖。Web 已启动时改父进程环境不会热切换。
- `native/apps/tela/serve/http.cpp::execute_render` 在 render_mu 内从 h3_render 的 out.latent 按通道复制最后 7 个时间步。POST /v1/videos 仅带 `X-H3-Tail: 7` 才导出。GET 同任务的 `/v1/videos/{id}/content?variant=h3-tail` 下载，原 content 仍为 MP4。ArtifactFile 持有尾码的生命周期，取消、失败与任务过期不会把某个全局最后结果交给别的请求。原输入编码缓存无此输出。原版 CLI 的 latent 写出是 render --request 分支，不能当作在跑的 HTTP 任务的导出器。
- Web 的 handoff.py 验证 F32、有限值、长度和键 video。320×512 对应 [24,7,32,20]，实测 430160 字节。时域 F=5+17n、T=2+5n，100→107→T32，124→T37。空间维为 H/16 和 W/16，宽高须为 32 的倍数。原版 `native/src/models/h3/pipeline/inpaint.cpp::read_latent_canvas` 要求完整画布，拒绝外部 mask。客户端把最后 **2** 个潜时间步放到目标画布开头，余位补零，上传 `data:application/x-safetensors`。服务端识别 metadata `h3_live_prefix_v1=2` 后生成同形状的掩码，前缀 0、后部 1，经 pack.cpp 的 clean_video 和 mask_video 进入采样。只给零填充画布且 denoise=1 会从纯噪声开始。仅试单窗，拒绝 226 等拼接长度。7 步可独立对应 22 帧网格，2 步对应 5 帧网格，时域感受野使其不能当作逐张 RGB。未剪掉前缀，可能有短暂重复或唇音错位，未验证使用全部 7 步的效果。
- native_worker.py、idle.py 按选中的父路径和版本接续。尾码放在 Web 根目录下的 handoff-cache，目录结构同 runtime。.handoff 标记保存类型和 SHA-256。新段在导演提交或待机缓存发布前保存。新镜头、reset 或首次遇到没有标记和文件的历史输入可初始化，旧链起步可用一张原图。已标记的父段缺文件、摘要不符或模式变化会失败，不回退 PNG。若文件与标记同时丢失，将被视为历史输入。换权重须新开镜头。未加磁盘回收，千段尾码约 430 MB。开关打开时跳过 idle_soften。PNG 仍用于导演路径和回滚，latent 续段请求无 refs、first_frame 和上段音频。

### 对照与可重复性

[指定原帖](https://www.reddit.com/r/StableDiffusion/comments/1wdn30w/i_managed_to_extend_videos_to_any_length_in/) 介绍了视觉上下文，未给出 Tela 参数。本次用纯视频参考检验这一思路，无法据此复现或否定作者节点的全部效果。

现有素材为 live/runtime/3d1cacbf389f/0001.tail.png 与对应请求中的银发仙女描述。统一生成 root，再分叉。顺序为 root、p1、l1、v1、v2、l2、p2，最后从 l2 单独生成无声 124 帧，任务 vid_00000424_978ce6a2 完成，服务端 4.407 秒。三条对白链共享 seed 20261222、20261223 和台词，均用 320×512、24 fps、3 步 Euler ancestral、CFG 1、w4a4、fold LoRA、dense、H3 原生音频。107 帧按线上发布流程变为 100 帧，关闭字幕修复。每路仅两个相邻样本。

| 发布尾帧 | R/G | E100 % | S/σ | 接缝 MAE | 渲染 s | 发布就绪 s | 音轨起声 s | 首声估算 s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| root |1.13647|14.909|0.8292|—|4.704|4.880|0.110|4.990|
| 单帧 p1 |1.15173|12.105|0.7083|8.07|3.980|4.141|0|4.141|
| 单帧 p2 |1.19760|12.253|0.6756|7.23|4.273|4.447|0|4.447|
| latent l1 |1.12353|13.480|0.7517|8.88|3.843|4.017|0.060|4.077|
| latent l2 |1.15026|15.530|0.8105|11.47|3.589|3.774|0.240|4.014|
| 视频 v1 |1.14691|15.073|0.7904|16.78|4.583|4.836|0.160|4.996|
| 视频 v2 |1.12153|14.196|0.7526|23.98|4.623|4.877|0.020|4.897|

R/G 为全图通道均值之比。灰度 8 位、3×3 Sobel 幅值超过 100 的比例为 E100，幅值均值除灰度标准差为 S/σ。MAE 是上段发布末帧对本段发布首帧的三通道平均绝对差，范围 0–255。接缝 R/G 平均变化分别为 +0.02021、+0.00528、−0.00214。像素链接缝最小，两跳后红偏最大。latent 的 S/σ 最接近起点，E100 升 0.62 个百分点。这组像素链边缘反而变软，不能证明长链锐化已解决。人物姿态、背景露出量也会改变全图均值。

首声估算为组装请求至发布就绪加发布音轨起声。沿用 native_asr.read_audio 的 10 ms RMS 门槛 max(0.008, 峰值×5%)。均值为 4.294、4.045、4.947 秒，latent 相对单帧 −249 ms，视频 +652 ms。latent 自身音轨平均晚 150 ms，渲染较快抵消了这部分。未计 LLM、GPU 排队、浏览器缓冲和扬声器，不能直接推算线上用户等待时间。独立 CPU ASR 对两句台词，latent 和视频各 2/2 字符匹配，像素 1/2。

[抽帧](context-18769-samples.jpg) 依次是 root、p1、p2、l1、l2、v1、v2。银发、花冠、粉裙和翅膀三路均保留。[字幕复核](context-18769-strips.jpg) 每段每 5 帧看底部 120 行，每段两行，按 p1、p2、l1、l2、v1、v2 排列。仅 v1 的第 25–65 帧采样点发现明显字幕，像素和 latent 各 0/40，视频 9/40。不能据两段推断总体概率。



**身份没有证明稳住。** 对每段第 0、10、…、90、99 帧，YuNet 检测最大人脸，OpenCV SFace 五点对齐，计算对 root 末帧的归一化特征余弦相似度。各段均检出 11/11。中位数单帧 0.617→0.594，latent 0.542→0.469，视频 0.592→0.545。latent 的人脸相似度最弱。这里只比较同一合成角色，脸小、角度、表情和压缩都会影响结果。若身份或接缝优先，继续用单帧。低红偏、首声优先时再试 latent。

### 复现与验收

以下命令在仓库根目录只做检查和 CPU 回放。真实产物在本机 [qa-records/context-18769](../qa-records/context-18769)，[机器可读分数及视频 SHA-256](context-18769-scores.json)。复算使用本机 tools/vision 的 YuNet 和 [OpenCV Zoo SFace 2021dec](https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface)，后者 SHA-256 为 0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79。

```powershell
git apply --check --directory=releases/director-20261213-live patches/context-18769-web.patch
$env:TELA_REPO = (Resolve-Path ../tela).Path  # 私有 h3livechat 分支，可改为实际路径
git -c core.autocrlf=false apply --check --no-index --directory=tools/tela-source/v0.5.19 "$env:TELA_REPO/patches/context-18769-tela.patch"
.venv/Scripts/python.exe -B scripts/test_h3_context.py -v
.venv/Scripts/python.exe -B scripts/score_h3_context.py qa-records/context-18769 --sface qa-records/context-18769/recog.onnx
```

[五项测试](../scripts/test_h3_context.py) 在临时目录应用补丁。关闭时比对原版与新版的模拟 HTTP 方法、路径、头和正文字节以及待机请求。另测真实 worker 两轮模拟交接、按 job 下载、网格切片、错误拒绝和视频 MIME。未验证跨 GPU 重跑的 MP4 逐字节确定性。Web 的待机调度、预取和取消尚未做在线端到端验收。

复建在独立的 Tela v0.5.19 源码副本根目录应用 [私有 Tela 补丁 `context-18769-tela.patch`](../patches/README.md)。在 VS 2022 x64 开发环境使用 MSVC 14.38、CUDA 12.8 和 Ninja。补丁含两处 NVCC 嵌套 lambda 编译兼容修改。执行 `cmake -G Ninja -S native -B build -DCMAKE_BUILD_TYPE=Release -DH3_TESTS=OFF -DCMAKE_CUDA_ARCHITECTURES=89`，再执行 `cmake --build build --target h3-cli -j 10`。Web 补丁基线是 director-20261213-live。部署到副本时去掉上述检查命令中的 --check 并改为对应副本路径。不要替换有任务的服务。

[短实验脚本](../scripts/bench_h3_context.py) 依赖已经独立启动的本地 18769 补丁版 serve，参数是新的输出目录。它不会启动或停止服务。权重沿用 live/app/engine.py 所列 checkpoint、text encoder 和 LoRA，18gb VRAM、64gb RAM、text=w4a8、VAE 编解码 int8、shift=6/3、preview off。实验后脚本改用临时副本与私有目录，未再跑 GPU。原始脚本、请求和服务日志另保存在上述 QA 目录。
