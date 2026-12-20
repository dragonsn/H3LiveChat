# H3LiveChat

**Windows x64 portable edition** — Download the [Windows ZIP](https://github.com/dragonsn/H3LiveChat/releases/tag/v0.6.1-portable-20261220)
and follow [PORTABLE.md](PORTABLE.md). Use the ZIP's own configuration template and root launchers.
The default is **384 × 640 portrait, four steps**. Change resolution under Engine and steps under Generation in Settings. The checkout instructions below assume a development installation.

## Demo

A recorded live session driven by voice — RTX 4090, 384 × 640 portrait, four steps, 100-frame replies with native speech and sound. Shown at 1280 × 720, 34 s:

![Demo poster](docs/demo/demo-poster.jpg)

https://github.com/dragonsn/H3LiveChat/raw/master/docs/demo/demo-landscape.mp4

Full portrait walkthrough (113 s, 720 × 1280): [docs/demo/demo-portrait.mp4](docs/demo/demo-portrait.mp4)

## Build and publish the portable ZIP

From a clean Git checkout on Windows x64, use 64-bit Python 3.11 with pip and Git. Run `py -3.11 scripts/build_portable.py --version 0.6.1 --output dist`. The [builder](scripts/build_portable.py) reads committed files at HEAD and verifies pinned runtime downloads. It writes a ZIP, a per-file SHA-256 inventory and English release notes. It never downloads H3 generation weights or publishes automatically. See [build, test and release instructions](PORTABLE.md#自行构建与发布) for cache reuse, isolated checks and the GitHub CLI commands.

Type a message or speak into your microphone to talk to a video avatar. An LLM writes the dialogue and scene directions. MiniMax H3 generates video and speech locally through Tela.

This [research project](PROJECT_PURPOSE.md) explores real-time video avatars through fictional, AI-generated performances.

To get started, [install dependencies](#install-dependencies), [place the models](#models-and-assets), [choose one LLM](#configure-the-llm), then [start and verify](#start-and-verify).
The checkout includes both the original interface at `/` and the [v2 interface](docs/ui-v2/README.md) at `/v2/`. Historical experiment reports also link to local recordings, build trees and deployment files excluded from Git.

## Requirements

- Windows x64, PowerShell, 64-bit Python 3.11, and a browser such as Chrome.
- An NVIDIA GPU with a compatible driver. Put `nvidia-smi`, `curl.exe` and FFmpeg with `libx264` and AAC on `PATH`.
- Before starting Tela, the [VRAM check](scripts/vram-guard.ps1) requires 10,240 MiB free on GPU 0. Actual usage depends on the models.
  The launcher's default budgets are `-VramBudget 18gb` and `-RamBudget 64gb`. Local llama.cpp needs additional memory.
  For an [RTX 5070 Ti with 16 GB](docs/rtx-5070-ti.md), start with `12gb` VRAM, `24gb` RAM, `w4a8` DiT and a locally built `sm_120` anchor for latent handoff. Keep every clip at 512×320 landscape or 320×512 portrait or larger, with exactly four steps. Evaluate Spark, quantization, caches and Anchor against the same quality and playback checks.
- Default CPU affinity requires eight physical cores and a Tela process registered by the launcher.
  Set `H3_CPU_PARTITION=0` in `.env` to disable affinity on smaller systems or with independently started Tela.

## Install dependencies

Run PowerShell from `<repo-root>`. The launcher uses `.venv/Scripts/python.exe` directly.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
New-Item -ItemType Directory -Force runtime/models | Out-Null
.\.venv\Scripts\python.exe scripts/setup_independent_asr.py
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

The [ASR installer](scripts/setup_independent_asr.py) fetches a pinned SenseVoice model and vocabulary and verifies the model's SHA-256.

## Models and assets

`<models-dir>` is your ComfyUI models directory. Reuse matching local files or download them from the linked repositories.
All three chat providers need the Tela encoder. Only the local provider needs a GGUF file.

| Component | File or directory | Destination | Source |
| --- | --- | --- | --- |
| Tela CLI | `bin/tela.exe` and its runtime files | `<ComfyUI>/custom_nodes/ComfyUI-Mie-Tela/.runtime/tela-v0.5.19/` | Extract the [Tela 0.5.19 Windows release](https://github.com/sfumato-ai/tela/releases/tag/v0.5.19) or reuse the plugin runtime. |
| H3 diffusion | `minimax_h3_fl2va_pruned_int8_convrot.safetensors` | `<models-dir>/diffusion_models/` | [Comfy-Org/MiniMax-H3](https://huggingface.co/Comfy-Org/MiniMax-H3/tree/main/diffusion_models) |
| Four-step LoRA | `minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors` | `<models-dir>/loras/h3/` | [Comfy-Org/MiniMax-H3 LoRA](https://huggingface.co/Comfy-Org/MiniMax-H3/blob/main/loras/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors) |
| Video and audio VAEs | `minimax_h3_video_vae_int8_convrot.safetensors`, `minimax_h3_audio_vae_fp32.safetensors` | `<models-dir>/vae/` | [Comfy-Org/MiniMax-H3 VAEs](https://huggingface.co/Comfy-Org/MiniMax-H3/tree/main/vae) also offers the optional `minimax_h3_video_vae_fp16.safetensors` encoder. |
| Tela text and vision encoder | `text_encoders/qwen3vl_32b_minimax_h3_int4.safetensors` | Save as `runtime/models/qwen32-int4.safetensors` | [sfumato-ai/MiniMax-H3-INT4](https://huggingface.co/sfumato-ai/MiniMax-H3-INT4/tree/main/text_encoders) or an existing Tela W4A8 export. |
| Reference images | PNGs named by `image` in [characters.json](characters/characters.json) | `characters/images/` | Use the repository portraits or supply matching images. See [image credits](characters/SOURCES.md). |
| SenseVoice CPU ASR | `model.int8.onnx`, `tokens.txt` | `runtime/asr/` | The installer above uses [csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17](https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17). |
| Microphone voice detection | `silero_vad.onnx` | `app/data/` | Download [Silero VAD](https://huggingface.co/istupakov/silero-vad-onnx/blob/main/silero_vad.onnx). [The input module](app/audio_input.py) checks its SHA-256. |
| Optional Qwen3 microphone ASR | `conv_frontend.onnx`, `encoder.int8.onnx`, `decoder.int8.onnx`, `tokenizer/` | `runtime/asr-qwen3/` or `H3_ASR_QWEN_DIR` | Copy the [csukuangfj2 Qwen3-ASR 0.6B INT8 files](https://huggingface.co/csukuangfj2/sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25/tree/main) with the tokenizer directory intact. |

**Using stock Tela 0.5.19?** Keep `H3_HANDOFF=off` from [.env.example](.env.example). With no handoff settings the checkout launcher selects stock Tela. A direct Python launch defaults to latent handoff, which requires the private fork. The public Tela download does not provide the anchor or split binaries. Set `H3_TELA_EXE` for stock Tela. With `H3_HANDOFF=latent`, set `H3_HANDOFF_TELA` to the fork executable or put `tela-live7-anchor.exe` in `bin/` (`tela-live7-split.exe` with `H3_SPLIT_HISTORY=1`).

**Before first launch, adapt [scripts/start.ps1](scripts/start.ps1) to your machine.**

1. The launcher sets `$env:TELA_MODELS` to `runtime/models`. Change its hard-coded `$env:COMFYUI_MODELS` assignment to your `<models-dir>`. Neither setting is read from `.env`.
2. Set the executable as above and `H3_CHECKPOINT` to the diffusion model. Update `--lora` in the script and `BASELINE` in [app/loras.py](app/loras.py). Keep the suffix `:1:fold` in the script.
3. Override `H3_TEXT_ENCODER` or use `-TextEncoder` if the encoder is outside `runtime/models`. Set `-LlmModel` if using a local GGUF.
4. The launcher passes its effective paths, budgets and DiT quantization to a newly started web process. Explicit switches take precedence over process variables, then [.env](.env.example), then defaults. Direct Python launches need the environment variables exported separately.

### Local engine lifetime

The last session releases Tela immediately by default. `H3_SESSION_TIMEOUT_S=300` controls inactivity. Set `H3_ENGINE_KEEP_S=120` to reuse the loaded engine for two minutes after the last session closes. This retains GPU memory and about 20 GB of working set on the measured machine. Disable warm standby under **Settings → Engine** to restore immediate release without restarting. `H3_ENGINE_KEEP_S=0` disables the feature at startup. See the [5070 Ti configuration and timing notes](docs/rtx-5070-ti.md) and the [four-step playback, Spark, quantization and cache comparison guide](docs/optimize-5070ti-20261219.md).

For a finite multi-clip reply on a slower GPU, open `/v2/?smooth=1` to buffer the entire continuous reply before playback. This increases time to first frame. Verify motion during the wait, zero stalls over 300 ms, segment handoffs and memory release using the [playback checklist](docs/optimize-5070ti-20261219.md).

### Character assets

Einstein is the only built-in character. The checkout includes his portrait and [source information](characters/SOURCES.md). To try a different character, ask for an original guest such as “Switch to a fictional wizard named Rowan.” Say “Switch back to Einstein” to return to the preset. Local motion clips, their manifest and `static/media-unlock.mp4` are excluded.

**Calls without a preview require a playable idle clip.** For example, place a silent MP4 you have rights to use at `characters/motion/einstein/breathe.mp4` and save the following as UTF-8 in `characters/motion/manifest.json`. Add a `breathe` or `listen` clip for each character you use.

```json
{
  "einstein/breathe": {
    "kind": "breathe",
    "character": "einstein",
    "url": "/characters/motion/einstein/breathe.mp4"
  }
}
```

For microphone input, `H3_ASR_MIC=qwen3` tries Qwen3 and falls back to SenseVoice on failure.
Set `H3_ASR_MIC=sensevoice` to skip Qwen3. Generated speech checks always use SenseVoice.

## Configure the LLM

Choose **one** option in a fresh PowerShell session. For persistent settings, use `NAME=value` lines in the root `.env` as in [.env.example](.env.example).
Process variables take precedence. Use a base URL because the app appends `/chat/completions`.

**Never commit `.env` or key files.** [Git ignores](.gitignore) `.env` and filenames ending in `_key`.
Store just the key on one line. `H3_LLM_KEY` takes precedence over `H3_LLM_KEY_FILE`, which the launcher resolves from the repository root.

### A. DeepSeek cloud

Save your API key in `.deepseek_key` at the repository root. Replace the template model ID if your account uses a different one.
To persist this setup, uncomment the three DeepSeek lines in `.env` and set `H3_LLM_KEY_FILE=.deepseek_key`, or use the session settings below.

```powershell
$env:H3_EXTERNAL_LLM = '1'
$env:H3_LLM_URL = 'https://api.deepseek.com'
$env:H3_LLM_MODEL = 'deepseek-flash'
$env:H3_LLM_KEY_FILE = '.deepseek_key'
```

### B. OpenAI-compatible LAN server

The URL and model below are the launcher's private StraTa defaults. Substitute your own if your server supports streaming chat completions and structured JSON output.

```powershell
$env:H3_EXTERNAL_LLM = '1'
$env:H3_LLM_URL = 'http://192.0.2.10:8081/v1'
$env:H3_LLM_MODEL = 'qwen3.8-flash-next-iq3_s'
$env:H3_LLM_KEY_FILE = '.strata_key'
```

Save the LAN key in `.strata_key` at the repository root. Without a key, the default LAN URL triggers a lookup in a hard-coded user profile. For a different, keyless server, omit both key settings.

### C. Local llama.cpp on GPU

Leave both key settings unset. Set `CUDA_PATH` to a CUDA installation with the CUDA 12 runtime and cuBLAS DLLs in `bin/`.
Download [Qwen3VL-8B-Uncensored-HauhauCS-Aggressive-Q6_K.gguf](https://huggingface.co/HauhauCS/Qwen3VL-8B-Uncensored-HauhauCS-Aggressive/blob/main/Qwen3VL-8B-Uncensored-HauhauCS-Aggressive-Q6_K.gguf)
to `<models-dir>/LLM/` and update the hard-coded `SOURCE` in [setup_quantized_llm.py](scripts/setup_quantized_llm.py) to match.

```powershell
.\.venv\Scripts\python.exe scripts/bootstrap.py
.\.venv\Scripts\python.exe scripts/setup_llama_cuda.py
.\.venv\Scripts\python.exe scripts/setup_quantized_llm.py
$env:H3_EXTERNAL_LLM = '0'
$env:H3_LLM_URL = 'http://127.0.0.1:8871/v1'
$env:H3_LLM_MODEL = 'local'
```

`bootstrap.py` installs `tools/llama/llama-quantize.exe`. The CUDA setup installs `tools/llama-cuda/llama-server.exe`.
The quantizer checks the source and output hashes and writes `runtime/models/qwen8b-requant-Q4_K_M.gguf`.
The launcher defaults to `-LlmGpuLayers 37` and checks free VRAM again after Tela loads. Use `-LlmGpuLayers 0` for CPU.

### Proxy and fallback

- Set `H3_LLM_PROXY` to a proxy URL such as `http://127.0.0.1:<port>` for chat requests. Leave it unset for direct LAN access.
  HTTPS providers also honor `HTTPS_PROXY`, `HTTP_PROXY` and `NO_PROXY`. The web health probe connects directly.
- The [checkout provider](app/providers.py) also supports an optional fallback configured with `H3_LLM_FALLBACK_URL`, `H3_LLM_FALLBACK_MODEL` and `H3_LLM_FALLBACK_KEY`.
  The v2 release's `Start-Web.ps1` sets DeepSeek (`https://api.deepseek.com/v1`, `deepseek-chat`) as primary and StraTa as fallback.
  It sets `H3_LLM_FALLBACK_URL`, `H3_LLM_FALLBACK_MODEL` and `H3_LLM_FALLBACK_KEY` itself. Check its hard-coded paths to `.deepseek_key` and `.strata_key` when moving a deployment.

## Start and verify

For the optional [pi-H3 1.5 two-step DWD experiment](docs/dwd-single-pass.md), use the matching Tela branch and the separate startup instructions. It is off by default. DWD uses single-pass clips and pixel continuity, with no latent handoff or reanchoring.

From the same shell, start the checkout. External providers skip the local GGUF and llama.cpp server.

```powershell
powershell -NoProfile -File .\scripts\start.ps1 -TextEncoder runtime/models/qwen32-int4.safetensors -LlmModel runtime/models/qwen8b-requant-Q4_K_M.gguf
Invoke-RestMethod http://127.0.0.1:8766/health
Invoke-RestMethod http://127.0.0.1:8870/api/health
```

The web server can respond while Tela is loading. Wait for Tela `ready` to be true.
Check `tela.ok`, `llm.ok` and an empty `asr_error` in the web response. The LLM probe calls `/models`.
If startup fails, inspect `runtime/web.stderr.log`, `runtime/tela.stderr.log` and, for local inference, `runtime/llm.stderr.log`.

- **v1** at [http://127.0.0.1:8870/](http://127.0.0.1:8870/) — Send "Say hello" and check for moving video and audible speech.
- **v2** at [http://127.0.0.1:8870/v2/](http://127.0.0.1:8870/v2/) — Use the microphone button and grant browser access for voice input.
  Both pages share the [same backend](app/server.py). The v2 route serves [the checked-in HTML](static/v2.html).

The checkout launcher reuses running services without reloading settings. Run `powershell -NoProfile -File .\scripts\stop.ps1` to stop its registered processes before restarting.

**Existing v2 deployments only.** The command-line [v2 builder](scripts/build_ui_v2.py) expects `releases/latent-20261214-live/`, which Git excludes. Serving the checked-in HTML requires no rebuild.
On a provisioned host with the release binaries, backup manifest and key files, use `pwsh -NoProfile -File .\scripts\live-latent.ps1 -CheckOnly` to check the deployment.
Omit `-CheckOnly` to start the release instead of the checkout. It can restart existing release processes.

## Run tests

Run the unit tests without a GPU or a microphone. The voice harness also imports Playwright from [requirements-evidence.txt](requirements-evidence.txt).

```powershell
.\.venv\Scripts\python.exe -B -X utf8 -m unittest scripts.test_native_contract scripts.test_mic_asr scripts.test_voice_control
.\.venv\Scripts\python.exe -m pip install -r requirements-evidence.txt
.\.venv\Scripts\python.exe -B -X utf8 scripts/test_voice_regression.py
```

The native contract suite skips one media check when `evidence/latent-ab/controlled/latent.mp4` is absent. The offline Chrome suite (`python scripts/test_ui_v2.py --src .`) uses FFmpeg to generate temporary CPU clips if local recordings are absent.

For [live voice regression](scripts/voice_regression.py), use an idle v2 server on 8870 with zero active sessions, working ASR and rendering.
Install Chrome, Windows PowerShell 5.1, System.Speech and Microsoft Zira Desktop. Install the Playwright recording binary if missing, then choose one test.

```powershell
.\.venv\Scripts\python.exe -m playwright install ffmpeg
.\.venv\Scripts\python.exe -X utf8 scripts/voice_regression.py  # Smoke test
.\.venv\Scripts\python.exe -X utf8 scripts/voice_regression.py --suite full
```

The harness feeds synthesized English through Chrome's simulated microphone and checks playback and GPU release.
Find `report.json` and `report.md` under `docs/voice-regression-20261218/runs/<timestamp>/`. Exit code zero indicates success.

## Docs and licensing

See the [user manual](docs/user-manual.md), [microphone setup](docs/asr-mic-v2-20261217/README.md) and [voice regression guide](docs/voice-regression-20261218/README.md).
Consult [image credits](characters/SOURCES.md) and the upstream licenses for each model and runtime.

## License

H3LiveChat's own code (web/application, UI, scripts, documentation) is licensed under the **Apache License, Version 2.0** — see [LICENSE](LICENSE) and [NOTICE](NOTICE).

Tela and its H3-native rendering engine remain under the Business Source License 1.1. The fork's binaries and [native patches](patches/README.md) are maintained in the private `dragonsn/tela` repository. Older H3LiveChat revisions containing those patches grant no Apache-2.0 rights to Tela.

Model weights, LoRA adapters, third-party packages, archived third-party sources and [reference images](characters/SOURCES.md) retain their respective terms.
