# SANA-Video 2.5（Phase 1）

启动 Web 进程前设置 `H3_ENGINE=sana25`。不设置或设成 `h3` 时仍使用 Tela；切换需要重启 Web。
这里使用外部管理的本地 ComfyUI，Web 不负责启动、停止或重启它。不要用会管理 Tela 的启动脚本来运行此模式。

## 本机启动（PowerShell）

ComfyUI 需要 `ComfyUI-SANA-Video-2.5` 和 `comfyui-videohelpersuite`，以及下列本地文件：

| 用途 | 路径（相对 ComfyUI 安装根，或绝对路径） |
| --- | --- |
| Few-step 模型 | `ComfyUI/models/diffusion_models/sana_video_2.5_fewstep_yebisu_nvfp4_fp8mix.safetensors` |
| 段时长 | `H3_SANA_DURATION`（5/10/15，默认 15 秒 = 360 帧；SANA 只支持 5/10/15 秒档）。15 秒档在 5070 Ti 512×320 上实测 render ≈21.5 s（1.43× 实时），10 秒档 ≈16.8 s（1.69×），5 秒档 ≈11 s（2.18×） |
| 文本编码器 | `ComfyUI/models/text_encoders/qwen3_vl_4b_sana25_yebisu_fp8_e4m3fn.safetensors` |
| 视频 VAE | `C:/UE/sana25_assets/ltx` |
| 音频 VAE | `C:/UE/sana25_assets/minimax` |

终端 1：如果已有可用的 8188 实例，就跳过这一步。否则在安装根目录运行：

```powershell
Set-Location D:/AI/ComfyUI-Easy-Install
./python_embeded/python.exe -I -W ignore::FutureWarning ComfyUI/main.py --windows-standalone-build --port 8188
```

终端 2：在本工作树启动 Web。示例使用不同于主服务的 Web 端口，并假定已有兼容的对话模型服务。
按实际情况在当前进程设置 `H3_LLM_URL`、`H3_LLM_MODEL` 和可选的 `H3_LLM_KEY`，无需编辑 `.env`。

```powershell
Set-Location D:/GITHUB/H3LiveChat-sana
$env:H3_ENGINE = 'sana25'
$env:H3_EXTERNAL_LLM = '1'
$env:H3_LLM_URL = 'http://127.0.0.1:8871/v1'
& D:/GITHUB/H3LiveChat/.venv/Scripts/python.exe -B -m uvicorn app.server:app --host 127.0.0.1 --port 8872
```

打开 `http://127.0.0.1:8872/`。`GET /api/health` 返回 `engine`、`ready`、`sana25` 和独立的 `llm` 状态；
`GET /api/engine` 的 `health` 包含队列长度和显存。就绪表示 ComfyUI 的 `/system_stats`、`/queue` 可访问，
不表示模型已经预热或节点已安装。`POST /api/engine/restart` 返回 409，不会触碰其他进程。
自定义端口可设置 `H3_COMFY_URL`（默认 `http://127.0.0.1:8188`）；若使用了 `--output-directory`，
把 `H3_COMFY_OUTPUT` 设为同一目录，默认 `D:/AI/ComfyUI-Easy-Install/ComfyUI/output`。Web 必须能直接读取该目录。

## 生成与发布

- 仅文生视频。角色、动作、场景和镜头来自文字；不传参考图、首帧或 latent，不做 refresh 或跨段身份锁定。
  待机不提交任务，初始使用角色静态图，之后保留最近画面。对话文本仍显示，但不生成对白语音、演唱或唇同步。
- 删除 `<d>…</d>`；`overall_soundscape` 来自镜头 `sound`，缺省为环境与动作声；`non_diegetic_music` 固定 `N/A`。
- 固定 24 fps、4 步、GPU 常驻、分块 VAE，直接发布 VHS 的 H.264 / yuv420p / CRF 19 + AAC（32 kHz）MP4。
  宽、高均须在 256–1280 内且为 32 的倍数。Web 使用启动时的引擎尺寸，默认 320×512；smoke 指定 512×320。
- 只支持 5、10、15 秒。请求 1–120 帧 → 120；121–240 → 240；241–360 → 360。
  **特例：H3 的 124 帧窗口代表一个标准镜头，交付 120 帧（5 秒）**。聊天按镜头单遍生成，每段独立，不按 H3 短头或过场预算再裁剪。
- 首次推理包含模型加载，可能需要约一分钟，默认渲染超时 120 秒（含排队）。相同输入可能命中节点缓存；换 seed 可重采样，换提示词可重算文本编码。
  取消时按 `prompt_id` 从队列删除并定向中断，已在执行的 GPU 工作可能稍后才停止。ComfyUI 的原始输出不会自动删除。

## 测试

从工作树根目录执行。第一条全程离线；第二条需要 `ffprobe`、空闲端口和约 14 GB 空闲显存，不要并行跑重任务。

```powershell
& D:/GITHUB/H3LiveChat/.venv/Scripts/python.exe -B scripts/test_sana_engine.py -v
& D:/GITHUB/H3LiveChat/.venv/Scripts/python.exe -B scripts/sana_smoke.py
```

smoke 自行启动 ComfyUI，仅加载所需的两个自定义节点包，使用内存数据库、独立缓存和输出目录。
默认端口 8188 已占用时直接退出；可显式加 `--port 8189`。脚本校验分辨率、解码帧数、帧率和音轨，
打印耗时与路径，在 `finally` 中只关闭自己启动的子进程。成片与日志位于 `runtime/sana-smoke-*/sana.mp4`、`comfy.log`。
