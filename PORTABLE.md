# H3LiveChat 0.6.0 Windows 便携版

## 第一次使用

1. **解压并配置 API。** 下载 Release 中的 `H3LiveChat-portable-0.6.0.zip`，完整解压到可写的 NTFS 目录。只需一个 zip。打开内层含 `start.cmd` 的目录，复制 `.env.example` 并把副本命名为 `.env`。用记事本按 UTF-8 保存。请在资源管理器中开启“文件扩展名”，避免多出 `.txt`。
2. **下载模型。** 双击 `download_models.cmd` 使用 INT8。在小显存机器上，可从该目录打开终端运行 `.\download_models.cmd --variant int4`。等待所有文件校验通过。断网后再次执行同一命令即可续传。
3. **启动。** 双击 `start.cmd`，保留控制台窗口。浏览器会打开 [v2 页面](http://127.0.0.1:8870/v2/)，首次建会话会加载引擎。可以打字或授权麦克风。挂断会话可以释放显存，双击 `stop.cmd` 关闭本目录启动的服务。

### API 示例

默认配置使用 [DeepSeek](https://api-docs.deepseek.com/quick_start/pricing/)。在 `start.cmd` 旁新建 `api.key`，只写一行自己的密钥。也可去掉文件配置，直接设置环境变量 `H3_LLM_KEY`。环境变量优先于 `.env`，直接密钥优先于文件。

```dotenv
H3_LLM_URL=https://api.deepseek.com
H3_LLM_MODEL=deepseek-flash
H3_LLM_KEY_FILE=api.key
```

使用其他兼容服务时，填该服务的基础 URL 和账号可用的模型名。应用会追加 `/chat/completions`，服务需支持流式回复与结构化 JSON。LLM 会收到对话和场景请求，按所选服务计费。请勿分享配置好的目录，里面可能有密钥、对话和生成文件。

## 运行条件

- Windows 10/11 x64、Chrome 或 Edge、NVIDIA RTX 30/40/50 系桌面显卡，使用支持 CUDA 12.8 的新驱动及随附的 `nvidia-smi`。已含 Python 3.11、Python 依赖、CUDA 运行库、SenseVoice CPU 识别和 Silero VAD。无需安装 Python、CUDA Toolkit 或 ComfyUI。暂不支持 Linux。
- 建议至少 16 GB 显存、32 GB 系统内存，优先 64 GB 内存，启动前给 GPU 0 留出至少 10 GiB 空闲显存。预算默认设为 12 GB 显存、24 GB 内存。能否运行和速度还取决于显卡、系统占用及分辨率，低显存机型没有整机实测保证。建议先用默认 320×512 和四步生成。
- 建议 SSD 预留 60 GB 以上，额外空间用于生成结果和缓存。单个文件超过 4 GB，FAT32 无法存放。首次安装需要访问 Hugging Face、GitHub 和 PyPI 的下载域名。下载器还会校验并安装 FFmpeg、应用本地的 VC++ 运行库及下述 fork。不会修改系统 PATH。
- 预览使用公开仓库的[肖像](characters/SOURCES.md)静帧。首段生成前只有静态待机画面。详细操作见 [用户手册](docs/user-manual.md)。

## 模型与路径

下载器固定上游版本，先写入 `.part`，核对字节数和 SHA-256 后改名。遇到不匹配的已有成品，请先移开该文件。损坏的已下载分片会保留为 `.bad-*`，可检查后移除。指定 `--dest` 时只更换生成模型根目录，工具、语音识别及运行记录仍在包内。相对路径以包根为准。完整安装后 `runtime/portable-models.json` 记录模型位置与所选变体。使用外部盘时，移动目录后可重新指定 `--dest`。显式设置 `H3_MODELS_DIR` 或 `H3_VARIANT` 会覆盖启动时的记录。

| 文件 | 默认位置（相对 runtime/models） | 大小约 GB |
|---|---|---:|
| INT8 主模型 | `diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors` | 20.97 |
| INT4 主模型，二选一 | `diffusion_models/minimax-h3-fl2va-int4.safetensors` | 11.77 |
| Qwen3-VL 32B INT4 编码器 | `qwen32-int4.safetensors` | 14.73 |
| 视频 VAE，含编码器 | `vae/minimax_h3_video_vae_int8_convrot.safetensors` | 2.81 |
| 音频 VAE | `vae/minimax_h3_audio_vae_fp32.safetensors` | 0.61 |
| 四步 Turbo LoRA | `loras/h3/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors` | 1.96 |
| 可选独立 FP16 编码器 | `vae/minimax_h3_video_vae_fp16.safetensors` | 5.21 |

INT8 合计约 41.07 GB，INT4 合计约 31.87 GB，均不含可选 FP16。默认运行精度为 `w4a8`，模型文件的 INT8/INT4 表示磁盘上的权重版本。下载 `--fp16-vae` 后可在 `.env` 中设置 `H3_VAE_ENCODER=fp16`。下载代理可在 `.env` 内设置 `H3_DOWNLOAD_PROXY=http://127.0.0.1:8080`，与聊天代理 `H3_LLM_PROXY` 分开。

```powershell
.\download_models.cmd --variant int4 --dest "E:\H3 Models"
.\download_models.cmd --variant int8 --dry-run
.\download_models.cmd --variant int8 --fp16-vae
```

`--dry-run` 只打印文件、地址、大小和哈希。仅安装工具与 fork 可用 `--runtime-only`。只用 stock 时可加 `--skip-fork`，跳过约 266 MB 的下载。PowerShell 用户也可以运行同名的 `.ps1` 脚本。

## 引擎与排错

- 默认 `H3_HANDOFF=off`，使用 [Tela 0.5.19 CUDA 12.8](https://github.com/sfumato-ai/tela/releases/tag/v0.5.19) 的 `bin/stock/tela.exe`，内含 SM 86、89、120 代码。分词器与量化校准表在 `bin/assets/`。启动器使用相对位置寻找模型、LoRA 和工具。
- [H3LiveChat fork](https://github.com/dragonsn/tela/releases/tag/tela-v0.5.19-h3livechat-20261219) 的编译目标为 SM 89，原件带有上游构建路径。安装脚本在用户机器上下载原件到 `bin/`，按 `bin/SHA256SUMS` 中的固定值校验，包括 `tela.exe`、`tela-live7.exe`、`tela-live7-anchor.exe`、`tela-live7-split.exe` 和 `h3.dll`。如需测试 latent 续接，设 `H3_HANDOFF=latent`，默认用 anchor，另设 `H3_SPLIT_HISTORY=1` 切换 split。切勿假定这些实验版能在所有显卡上运行。
- DWD 需另备[匹配构建](https://github.com/dragonsn/tela/tree/5f2537b24029106d8d88251af713064555450095)及 [pi-H3 适配器](https://huggingface.co/Lakonik/pi-H3)。设 `H3_DWD=1`、`H3_TELA_EXE=bin/tela-dwd.exe`、`H3_DWD_ADAPTER=runtime/models/diffusion_models/pi_h3_1_5_2step_dwd_adapter_int8_convrot.safetensors` 和 `H3_DIT_QUANT=w4a8`。该实验使用端口 8767、单遍两步，无 latent 续接。
- 网页默认只监听本机 8870，普通 Tela 用 8766。端口冲突时可用 `.\start.cmd --port 18892 --tela-port 18893`。关闭自动打开浏览器可加 `--no-browser`。网页自检可加 `--web-only`，该模式禁止启动本地 Tela。停止仅对当前目录的实例发信号。
- [健康检查](http://127.0.0.1:8870/api/health) 中 `asr_error` 应为 null。空闲时 `tela.sleeping=true` 属正常情况。若模型加载失败，请检查 `runtime/tela-current.log`、显卡驱动、可用内存和模型路径。若 `llm.ok` 异常，请检查密钥、服务地址和服务商是否支持 `/models`。切换配置请先运行 `stop.cmd` 再启动。
- 若系统报告缺少 MSVCP 或 VCRUNTIME，重新运行下载脚本，或安装 [Microsoft VC++ x64 运行库](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)。遇到 Windows 文件名过长时，将整个文件夹移动到磁盘根目录附近。

## 许可与来源

应用代码使用 [Apache 2.0](LICENSE)。**Tela 另受 Business Source License 1.1 约束**，请阅读 [stock 许可](bin/stock/LICENSE)、[fork 许可](bin/LICENSE)、[第三方声明](bin/stock/THIRD_PARTY_NOTICES.txt)和 [NVIDIA CUDA 条款](bin/NVIDIA-EULA.html)。模型权重保留各自条款，详见 [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3) 与 [sfumato-ai/MiniMax-H3-INT4](https://huggingface.co/sfumato-ai/MiniMax-H3-INT4)。

语音组件来自 Alibaba Group / FunASR 的 [SenseVoiceSmall ONNX 导出](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17)、[FunASR 模型许可](runtime/asr/MODEL_LICENSE)及 [Silero VAD](https://huggingface.co/istupakov/silero-vad-onnx)（[MIT](app/data/LICENSE.txt)）。下载器从 [imageio-ffmpeg](https://pypi.org/project/imageio-ffmpeg/0.6.0/) 提取 FFmpeg 7.1，并从 [msvc-runtime](https://pypi.org/project/msvc-runtime/14.44.35112/) 获取本地运行库。Python 及依赖保留各自许可，详见 `python/` 与 [wheel 来源和校验值](docs/python-wheels.json)。
