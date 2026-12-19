## Windows x64 portable · H3LiveChat {version}

Download **H3LiveChat-portable-{version}.zip** below. It is one complete application archive. The TSV is an optional per-file size and SHA-256 inventory. GitHub's automatic source archives do not include the runtime.

**Default video is 384 × 640 portrait at four steps.** Adjust both in Settings. Existing saved preferences are preserved.

### Get started

1. Extract the ZIP to a short writable path on NTFS. Copy `.env.example` to `.env`, set the LLM base URL and model, and save your API key in `api.key` beside `start.cmd` or set `H3_LLM_KEY`. The template uses DeepSeek. An external OpenAI-compatible chat completions API is required and may incur charges.
2. Run `download_models.cmd` for INT8 (41.07 GB) or run `.\download_models.cmd --variant int4` in PowerShell for the smaller checkpoint (31.87 GB total). Re-run the same command to resume. It also installs verified FFmpeg and Visual C++ runtime files locally and fetches the [H3LiveChat Tela fork](https://github.com/dragonsn/tela/releases/tag/tela-v0.5.19-h3livechat-20261219) into `bin/`. Use `--skip-fork` for stock only.
3. Double-click `start.cmd` and leave its window open. The browser opens [the v2 interface](http://127.0.0.1:8870/v2/). Wait for the first session to load. Double-click `stop.cmd` to shut down this copy.

See [PORTABLE.md](https://github.com/dragonsn/H3LiveChat/blob/{commit}/PORTABLE.md) for Chinese instructions, proxy settings, model paths and advanced options.

### Requirements and contents

- Windows 10/11 x64, Chrome or Edge, an NVIDIA RTX 30/40/50 series GPU and a current driver supporting CUDA 12.8. Linux is not supported in this release.
- Plan for 16 GB or more VRAM, at least 10 GiB free on GPU 0, 32–64 GB host RAM and at least 60 GB free SSD space. Actual requirements depend on your settings. Performance and fit on individual cards have not been verified.
- Includes embedded CPython 3.11.9, application dependencies, stock [Tela v0.5.19 cu128](https://github.com/sfumato-ai/tela/releases/tag/v0.5.19) with SM 86/89/120 kernels, CUDA runtime DLLs, tokenizer and calibration data, CPU SenseVoice and Silero VAD. No system Python, CUDA Toolkit or ComfyUI installation is needed.
- Starts with `H3_HANDOFF=off` and `bin/stock/tela.exe`. The separate fork targets SM 89 and embeds upstream build paths. Its original binaries are fetched at setup and checked against the published SHA-256 values. Experimental DWD requires a separate build and adapter.
- **No H3 generation weights, Qwen encoder, VAEs, LoRA or API credentials are included.** The installer uses pinned [Comfy-Org](https://huggingface.co/Comfy-Org/MiniMax-H3) and [Sfumato AI](https://huggingface.co/sfumato-ai/MiniMax-H3-INT4) files.

### Licensing

H3LiveChat code is Apache-2.0. **Tela is separately licensed under Business Source License 1.1** with production-use conditions. Read `bin/stock/LICENSE`, `bin/LICENSE`, `bin/stock/THIRD_PARTY_NOTICES.txt`, `bin/NVIDIA-EULA.html` and `NOTICE`. CUDA libraries, speech models, model weights, FFmpeg components, Python packages and portrait assets retain their respective terms.

### SHA-256

```text
{sha256}
```
