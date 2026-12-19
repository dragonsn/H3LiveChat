# 在隔离 ComfyUI 里复跑 SatoDive V1

实验在 Windows 上执行，所有命令从 H3LiveChat 根目录运行。需要同一份归档和机器上的权重，脚本不会下载模型。下面的运行命令会实际提交任务，已有成功回执的段会跳过。

## 获取作者节点

[Reddit 原帖](https://www.reddit.com/r/StableDiffusion/comments/1wdn30w/i_managed_to_extend_videos_to_any_length_in/) 发布于 9 月 11 日，预告了节点。[SatoDive 的 V1 教程](https://www.youtube.com/watch?v=KkugNjrpXAc)及[作者配套说明](https://www.patreon.com/SatoDive/posts/v1-i-built-nodes-169926145)给出仓库和工作流，短链接指向 [Workflows 目录](https://github.com/SatoDive/Minimax-H3-Latent-Continuation/tree/4142527f8f1660fe44d30f37ad24122e6b418f8e/Workflows)。本机使用 [4142527](https://github.com/SatoDive/Minimax-H3-Latent-Continuation/tree/4142527f8f1660fe44d30f37ad24122e6b418f8e)。可核查的材料为原帖、教程说明、两个 JSON 和 Python 源码，没有作者演示船只的原片、生成 latent、原始提示和种子。

1. 参考[作者初段图](author/Workflows/MiniMaxH3_Generation_Workflow.json)和[续段图](author/Workflows/MiniMaxH3_Continuation_Workflow.json)。作者的生成图用于自己生成第一段。本实验按要求直接拿 I1 原始 MP4 进入续段图。模型未收到手机录屏、网页 UI 或后续线上片段。
2. 本机 ComfyUI 位于 `C:/AI/ComfyUI_41/ComfyUI-Easy-Install/ComfyUI`，提交 `c75d8c966c29cb0392259af791f43373315b72db`，内置 Python 和原有 `D:/AI/models`。运行 [comfy_host.py](comfy_host.py) 把作者和本机 KJNodes、MiniMax H3 Turbo 复制到 `comfy_lab/custom_nodes`。独立 base、临时目录、内存数据库，监听 127.0.0.1:18775。无需在用户 ComfyUI 中安装或重启节点。没有经 Mie-Tela 代替原生 H3。
3. 用本机节点接口 [schema.json](schema.json) 将原图有效连线转换为 [API 图](sato/fix2.api.json)。离线加载同一 FL2VA INT8 ConvRot 基座、Qwen3VL 32B MiniMax H3 NVFP4 AWQ、INT8 视频 VAE、FP32 音频 VAE。#327 接的是 ref2va_model 插槽，#190 文件实际为 FL2VA，原图如此。无媒体时 [model_for 的回退](author/nodes.py)会使用唯一连接的模型。保留 #18 KJ Sage、#339 Ref2V Turbo 4step v0.1 权重 0.75、#293 simple 七步、#294 res_multistep。#204、250、197、145 在 JSON 为 bypass。没有强开额外的 sigma shift。
4. #264 LoadVideo → #265 GetVideoComponents → #375 Tail Slicer。#309 的连接值 8 秒覆盖滑块 2 秒，I1 实际只有 124 帧。输出同时传入 #328 的 seed_video 和 seed_ref_video。设 320×512 custom、24 fps、5 秒，按 [L3032](author/nodes.py#L3032) 落到 124 帧。原例是 480P、16:9、10 秒、随机种子、空白正文，本实验固定 seed 43、原提示，禁用提示优化。手动指定 Native Guide，context_length=22、strength=1、reserved_seconds=0、transition_seconds=0。原图使用位置数组和前端显示名，未假设不同前端恢复出的所有隐藏值一致。日志确认实际窗口为 22 帧。若设置保留秒数，窗口会向上取 5/22/39/56/73 之一，[L3060](author/nodes.py#L3060)、[L5556](author/nodes.py#L5556)。
5. 首次使用 MP4，按图中说明 #357 旁路 #356。原文件 #356 在保存时实际启用，指向作者本地文件。#343 采样同时送 #355 Save Latent、#330 Segment Decode，保存未拼接续段。第二次起 [Load Latent](sato/fix3.api.json) 载入上次自己的 37 步 AV 文件，继续加载上次拼接输出作 source。视频走默认 AV 路径，Tela 对照为 audio=none，音频不纳入评分。
6. #335 接旧片、#330、#328 的 context，auto 搜索 ±20 帧，窗口 8，mean + contrast，window_audio=from source。#336 采用源 fps。#373 和 #374 分别保留续段和拼接片。在 [comfy_lab/output](comfy_lab/output/) 下，`fixN_raw` 是节点导出的原始续段，`fixN_join` 是到该段为止的累计成片。中间 latent 见 [h3_latents](comfy_lab/output/h3_latents/)。[逐段回执](sato/)记录每次实际接线、任务 ID 和文件名。

## 兼容性与复跑

原样第三方 Turbo 节点预期键名不带 `diffusion_model.`，本机 ComfyUI 版 LoRA 已有该前缀。节点再拼一次前缀且计入 alpha 键，运行日志显示 [0 个适配器](comfy.log#L193)。保留 `v` 对照。主实验 `fix` 在隔离副本读入后去掉一次前缀，仅从含 `.lora_` 的键枚举模块，原始权重文件未修改。已核对 [158 个旁路、50 个合并及 is_injected=True](comfy.log#L349)。SatoDive 的 Python 节点保持原样。[生成器](sato.py)调用真实 ComfyUI HTTP 队列，逐任务检查 8766，并在连续任务间让出 12 秒，退出时关闭自己创建的进程。机器配置及会话依赖见 [bench.py](bench.py)。

```powershell
$py = '.venv/Scripts/python.exe'
& $py -B research/drift4/comfy_host.py inspect
& $py -B research/drift4/sato.py --run fix 2 10
& $py -B research/drift4/branch.py --run
& $py -B research/drift4/sato.py --run v 2 9
& $py -B research/drift4/sato.py --run ref 2 9 tag=true
```

其中 [branch.py](branch.py) 从 I6 生成 `same7`、`short7`、`dual7`，分别为 22 帧、5 帧、22 帧并引用视频。它同时生成 `ref2`，最后一条命令接着这段向下做。原样加载器组 `v`、兼容加载器组 `fix` 都用原文。`ref` 只在 `fix` 提示末尾追加 ` <Video 1>`，对应 [API 图](sato/ref3.api.json)。[切片器](author/video_utils/video_utils.py#L53)取累计片末 192 帧，不足则全取。[媒体登记](author/nodes.py#L5666)使用第二个视频输入，[参考编码](author/nodes.py#L4416)保留切片前 124 帧。B3 起视频参考的末帧比拼接父片末帧早 68 帧，独立的 22 帧时间引导仍对着上一段尾部。原图 #265 到 #375 只接图像，切片输出不带音频。

只需重算现有样本时用下列命令，均不提交生成请求。最后一项调用 ComfyUI 内置 Python，仅在 CPU 跑作者拼接节点。

```powershell
$py = '.venv/Scripts/python.exe'
& $py -B research/drift4/verify.py
& $py -B research/drift4/extra.py score
& $py -B research/drift4/audit_sato.py fix 2 10
& $py -B research/drift4/colour.py fix 2 10
foreach ($name in 'short', 'same', 'dual') {
    & $py -B research/drift4/audit_sato.py $name 7 7
    & $py -B research/drift4/colour.py $name 7 7
}
foreach ($name in 'v', 'ref') {
    & $py -B research/drift4/audit_sato.py $name 2 9
    & $py -B research/drift4/colour.py $name 2 9
}
& $py -B research/drift4/rejoin.py fix v
& $py -B research/drift4/compare.py
& $py -B research/drift4/charts.py
& $py -B research/drift4/preview.py
& $py -B research/drift4/preview.py branches
& $py -B research/drift4/check.py
ffmpeg -y -v error -ss 9 -i research/drift4/equal.mp4 -frames:v 1 -q:v 1 research/drift4/equal.jpg
& 'C:/AI/ComfyUI_41/ComfyUI-Easy-Install/python_embeded/python.exe' -B -s research/drift4/stitch_lab.py
```

需要重建 Tela 对照时，[bench.py](bench.py) 的 `--live` 覆盖 2/7 步与改词，[build.py](build.py) 在研究目录重链接两个编译单元，[lab.py](lab.py) 的 `--run` 启动并关闭 18774，[extra.py](extra.py) 的 `--live`、`--first`、`--lab` 为追加对照。应顺序运行。脚本会复用已存在的实验文件，若要独立重做应复制研究脚本到同级新目录，并保留 `drift3`、作者源码和部署归档只读可用。
