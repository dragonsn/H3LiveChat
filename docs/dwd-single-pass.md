# Experimental pi-H3 1.5 single-pass video

The checkout supports a warm DWD listener with `H3_DWD=1`. Leaving it unset or setting it to `0` preserves the normal launcher, port 8766, sampler, LoRAs, engine settings and selected handoff policy. Existing release directories and binaries are unchanged.

## Start on an idle test machine

1. Complete the [base setup](../README.md#models-and-assets), including the FL2VA checkpoint, encoders, ordinary codecs, character assets, ASR and one LLM. Obtain `pi_h3_1_5_2step_dwd_adapter_int8_convrot.safetensors` from [Lakonik/pi-H3](https://huggingface.co/Lakonik/pi-H3). The adapter is distributed under the MiniMax H3 Community License. No model weights are included.
2. Build [dragonsn/tela at 5f2537b](https://github.com/dragonsn/tela/tree/5f2537b24029106d8d88251af713064555450095) from the `dwd-single-pass` branch. Use an x64 VS developer shell, CUDA 12.8, CMake and Ninja. Run the commands below from the Tela clone with architecture `120` for the 5070 Ti or `89` for the 4090.

```powershell
cmake -G Ninja -S native -B build-dwd -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_ARCHITECTURES=120 -DH3_TESTS=ON
cmake --build build-dwd --target h3-cli test_engine_serve -j 8
ctest --test-dir build-dwd -L cpu -R '^engine_serve$' --output-on-failure
```

3. Use a separate H3LiveChat checkout with no active Web or Tela process. Port 8870, the GPU, session files and launcher ownership records are still shared within one checkout. In a fresh PowerShell session in the H3LiveChat root, adjust the two paths and budgets. This example uses the 5070 Ti settings.

```powershell
$env:H3_DWD='1'
$env:H3_TELA_EXE='D:/GITHUB/tela/build-dwd/tela.exe'
$env:H3_DWD_ADAPTER='D:/AI/models/diffusion_models/pi_h3_1_5_2step_dwd_adapter_int8_convrot.safetensors'
powershell -NoProfile -File .\scripts\start.ps1 -DitQuant w4a8 -VramBudget 12gb -RamBudget 24gb
Invoke-RestMethod http://127.0.0.1:8767/health
Invoke-RestMethod http://127.0.0.1:8870/api/health
```

The Python engine defaults to `bin/tela-dwd.exe` and W4A8 for this mode. The explicit `-DitQuant` overrides the stock `.env` value. The Web settings page controls the size, initially 320×512. The local launcher and subsequent restarts use the same `engine.args` in DWD mode. Leave `H3_TELA_URL` unset for local operation. If running Web directly against an independently managed listener, export all variables before starting Python, set `H3_CPU_PARTITION=0` and point `H3_TELA_URL` at that listener. Configure the adapter on the Tela host.

Wait for Tela to report both `ready` and `dwd_single_pass` true. Web reports `dwd=true`, `handoff=off`, `continuity=single_pass` and 124 frames. Check the engine and generation panels on either UI. The experiment uses `runtime/engine-dwd.json`. The launcher logs to `runtime/tela.stderr.log` and Web-managed starts log to `runtime/tela-dwd.log`. To switch back, end the test call, stop the test checkout's processes, restore the usual executable and environment, and restart Web with `H3_DWD=0` in a fresh session.

## Rendering and continuity

- One native job per directed segment, including silent and idle clips. Each ordinary job renders 124 frames at 24 fps. Long replies are split before submission. The existing world-entry retiming can shorten publication. The short 100-frame head, 22-frame overlap, compact windows and latent-only continuous idle are disabled.
- The launcher selects piflow, two steps, shift 12/3, CFG 1, Spark on and `--lora none`. The adapter supplies its own weights. No turbo LoRA or AnyFlow overlay. Debug overrides cannot change the fixed settings. Video VAE decoding is bypassed. References still use encoding and generated sound still needs the audio codec. Warm startup can preload ordinary codec files.
- Tela accepts the local path at startup. Each Web job sends `"dwd_adapter":"startup"`, never a server path. A stock listener lacks the required capability. No `window_*`, canvas, tail export, early-tail or Anchor headers are used. Automatic windowing from insufficient memory fails explicitly. Reduce size or free memory before retrying.
- In ordinary same-shot dialogue, the previous raw clip's final PNG serves as a reference and first-frame condition. A cut or role change discards it. World shots retain the text-driven path without latent layout transfer. The internal sampler tensor has no verified correspondence to the DWD pixels. No seven-slot prefix, quiet audio prefix, Anchor statistics, split history or pulse refresh are reused. The next clip waits for publication. Expect possible jumps in pose, identity, color, voice and lip sync, especially over many segments.

## What the timings mean

Historical measurements only. At 124/24 = 5.17 seconds per ordinary clip, the 5070 Ti's 4.1 s W4A8 CLI sample implies 1.26× playback speed and 1.07 s of headroom. At the old 119-frame playback duration the margin would be 0.86 s. The 4090's 0.23 MP samples of 2.8–4.1 s imply roughly 1.26–1.85× and 1.07–2.37 s of headroom. These are different runs and resolutions. HTTP, reference encoding, publication, download, GPU contention and startup can consume the margin.

On each GPU, compare against the four-step baseline using the same scene, seed, resolution and dialogue. Record cold start separately. Check the native log for `dwd_head: SolH3DWDHead` and the submitted metadata for zero skipped frames and absent tail headers. Measure median and p95 time between consecutive published segments, client stalls and peak memory across long replies, idle transitions, interruptions and cuts. Check face detail, lip sync, speech completeness, voice changes and drift across boundaries before adopting the mode.

## Offline checks

```powershell
.\.venv\Scripts\python.exe -m unittest scripts.test_dwd scripts.test_engine_lifecycle scripts.test_native_contract
$env:H3_TEST_RELEASE=(Get-Location).Path
$env:H3_DWD='1'
.\.venv\Scripts\python.exe scripts/test_unified_settings.py
```

The worker test uses isolated processes and mocked HTTP, publication and GPU access. The settings check uses headless Chrome and Playwright with intercepted HTTP.
