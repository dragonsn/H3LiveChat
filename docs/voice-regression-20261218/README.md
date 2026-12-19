# H3 Live Chat · English voice regression

The archived cast turn is anonymized in the reports and captions. The revised command table uses Rowan. A new capture is required before comparing the new command with a recording. Historical hashes describe the original files.

[Watch the vertical demo](promo.mp4) · [Watch the landscape cut](promo-landscape.mp4) · [Review each request](review.html) · [Live report](report.md) · [JSON results](report.json) · [Command list](commands.json)

## Close-up edit

[Microphone](frames/01-microphone.png) · [Portrait](frames/02-portrait.png) · [Arena](frames/03-landscape.png) · [Platform game](frames/04-platform.png) · [Japanese close-up](frames/06-japanese.png) · [Frame times](frames/index.json)

The vertical promo and the Tifa story are both 720 × 1280. The separate landscape promo is 1280 × 720. These sizes keep enlargement moderate for the 384 × 640, 416 × 416 and 640 × 384 inputs. The [framing code](../../scripts/voice_framing.py) crops out the standby portrait's embedded side padding, resamples with Lanczos and applies light sharpening before compositing text. The microphone chapter pairs the cropped character and the actual dictation bar from the same frames. Settings use the captured panel and screenshots. Game shots use the matching generated clips. The vertical edit pairs a player close-up with a full view of the arena. No server setting is needed for a re-edit.

The baseline review page uses the cropped MP4 files under `focus/`, including original sound when present. The [story player](story/review.html) defaults to portrait chapters with the original input and clip audio. Use **Original reply** to view the generated take alone. Use **Picture in picture** for the floating window. **Full UI from mic on** and **UI at first frame** open the original unmodified screen recording, including its native letterboxing. Use those recordings to assess original timing and layout.

## Extended story

[Watch Tifa across worlds](story/story.mp4) · [Story commands, results and rerun guide](story/README.md). Run `.venv\Scripts\python.exe -X utf8 scripts\voice_regression.py --suite story` for two games, a science fiction film and Japanese dialogue with an English return. This suite includes the full edit.

## December 18 reference run

The full capture took 8 minutes 55 seconds. All 26 automated checks passed, including 18 live microphone requests with zero word edits after normalization. The median first frame was 8.30 seconds. The six-part city entrance took 24.15 seconds to start and began playing 18.48 seconds before the last segment arrived. The largest join between clips was 16 ms. All 28 generated speech samples were classified as English. Independent transcription matched 23 exactly. See the [input audio check](audio-check.json) and [offline replay of the assertions](recheck.md).

**Visual regression found.** The player sits on the bench, then moves away despite the persistent seated pose in the director state. The player is moving before the stand-up response starts. The [timestamped frames](screens/continuity.jpg) show why the visual review marks `sit` as failed and `stand` as inconclusive. The automatic checks cover state, timing and motion. The review notes are separate observations in `report.json` under `visual_review`. The edited demo shows selected moments. Use the full recording for continuity.

The vertical film runs 113.56 seconds and the landscape highlights run 33.88 seconds. All five calls released the renderer. The service returned to 416 × 416 with zero active sessions.

## Run from the repository root

Use Windows PowerShell or PowerShell 7 with the existing project environment. The default target is the local v2 app at `http://127.0.0.1:8870/v2/`. Run on an idle GPU.

```powershell
.venv\Scripts\python.exe -X utf8 scripts\voice_regression.py --suite full --promo
```

Each run prints its output directory under `runs/YYYYMMDD-HHMMSS/`. Allow about 10–13 minutes for the live suite and another minute or two for video editing on this machine. The command builds both videos, selectable English captions, matching SRT files and an interactive review page. The default suite is a shorter smoke test. No one needs to click, speak into a microphone or adjust the resolution by hand.

| Task | Arguments to `scripts/voice_regression.py` |
|---|---|
| Smoke test | No arguments. Covers the mic, greeting, question, captions, history, stopping and hang-up. |
| All 18 requests and the UI checks | `--suite full` |
| Just one orientation | `--suite portrait` or `--suite landscape` |
| Synthesize the English WAV files offline | `--audio-only` |
| Check local VAD and ASR without opening a browser | `--check-audio` |
| Recheck an existing recording without contacting the server | `--recheck docs/voice-regression-20261218` |
| Use an isolated deployment | `--base http://127.0.0.1:8871` with a separate engine and the same v2 API |
| Choose a new output directory | `--out docs/voice-regression-20261218/runs/my-run` |

Exit code 0 means all requested checks passed and the original configuration was restored. A failed check, service error or busy server returns a nonzero exit code. With `--promo`, automatic editing starts only after a successful full run. The live report and logs remain available on failure. Each new run needs a fresh directory. The default reply timeout is 210 seconds per command. Use `--timeout` to change it.

## What to install

- Windows with the English (United States) voice **Microsoft Zira Desktop**, Windows PowerShell 5.1 and System.Speech. [The speech script](../../scripts/voice_sapi.ps1) runs locally and requires no paid TTS service.
- Google Chrome, the project Python environment, httpx and Playwright. Run `.venv\Scripts\python.exe -m playwright install ffmpeg` if the Playwright recording binary is missing.
- The full live run needs microphone ASR enabled on v2, a working director provider, a rendering engine and `nvidia-smi`. The director on this deployment uses a network service. The audio-only path is offline. The optional CPU check also uses the installed release's Silero VAD, microphone ASR weights, NumPy and SciPy.
- The editor needs FFmpeg with libx264 and AAC, Pillow, NumPy, OpenCV and the Windows Segoe UI fonts. Keep the local release's generated segments until the first edit. Allow at least 1 GB for recording and editing plus separate space for the service's render cache.

## English command choices

The [command list](commands.json) drives both synthesis and assertions. `say` is the actual spoken text. `asr` checks the key words. Each WAV is named `audio/<id>.wav`. The UI may display the character's own localized labels.

| Initial wording | Wording used for release | What changed |
|---|---|---|
| “Hey there! Say hello in English.” | “Say hello to me in English.” | Zira's pause after the exclamation mark made the local VAD see two turns. |
| Switch to a different preset. | Switch to a fictional wizard named Rowan. | The current suite checks a dynamic guest ID and its name, then returns to Einstein. |
| “Take me to the beach at sunset.” | “Change the background to a beach at sunset.” | The first version opened a third-person world with a six-shot cutscene. The background test now checks that the world stays closed. |
| “Sing this line for me. The stars are dancing tonight.” | “Please sing the words, stars dance above the sea.” | A single phrase keeps the request and the original lyric in one turn. |
| A game request followed by a second sentence about a street | “Enter a neon city in an open world game like G T A five.” | One sentence avoids a split. Spelling out the initials helps Zira. The recording uses an original city with GTA 5 as a reference. |
| “Stop talking.” | “Please stop reading.” | The local playback control accepts “stop reading” or “stop playback”. The mic is half-duplex, so the spoken command is checked while listening. A separate test clicks Stop during speech. |
| “Switch to landscape.” | Settings → 640 × 384 | Resolution is an engine setting. The harness clicks the selector, checks the layout and verifies the decoded frame in the next call. |

The default rate is 0. After changing `--rate` or a phrase, run the CPU check first. It reports whether each file produced exactly one recognized utterance. The [browser harness](../../scripts/voice_regression.py) then verifies the actual Chrome microphone path.

## How to review the evidence

Open [review.html](review.html) locally in Chrome. Pick a request, play its input WAV and jump to mic activation or the first rendered frame. The unedited Playwright recordings are silent. In the MP4 files, enable the English subtitle track for dialogue or use the separate [vertical subtitles](promo.srt) and [landscape subtitles](promo-landscape.srt). The two promo cuts use selected input WAVs and audio from the same generated segments. The edit removes waits and places selected voice requests over their results. It shows the relevant controls and plays a quiet original instrumental track underneath. No third-party game footage, commercial music or downloaded soundtrack is used.

| Recording | Content |
|---|---|
| [Base](raw/base.webm) | Mic on/off, live text, English conversation, captions, two-turn history, Stop and portrait settings |
| [Portrait](raw/portrait.webm) | Guest and preset switches, beach background, red jacket, anime, singing and a story, then landscape settings |
| [Landscape](raw/landscape.webm) | City entrance, bench, standing, water pistol, original rooftop fighter and energy blasts, then portrait settings |
| [Back to portrait](raw/back.webm) | Wave goodbye |
| [Restore](raw/restore.webm) | Cold start with the initial dimensions and final release check |

Each row links to screenshots, the input WAV and per-turn evidence when applicable. [Edit decisions](edit.json) identify the source group, start time, duration and audio sources. [Video offsets](sync.json) align screenshots to recorded frames. Screen recordings, WAVs, logs, generated video and caches stay local under Git ignore rules. Keep them with the reports when moving a run. Logs may include local paths.

## What a pass means

1. Zira produces 16 kHz, 16-bit mono PCM. The harness pads it with 1.5 seconds of leading silence and 1.7 seconds at the end. An additional 30 seconds of silence in the temporary mic file prevents looping during a timeout. Chrome opens the file as a fake capture device. It reads the next file on the next mic activation, preserving the call and its history.
2. The harness checks the live transcript against partial WebSocket messages, requires one final transcript, checks the command pattern and allows at most 20% word edits after normalization. A typed submission to `/messages` fails the case. No ASR results or director events are injected. The dedicated playback control expects cancellation and no new video.
3. Generated replies require the same revision's user and direction events, an English language decision, a visible first frame, ordered playback and a final completion event unless stopped. Spoken segments require an English prompt tag. The independent ASR reading of generated audio is diagnostic. A transcript match cannot establish melody, pronunciation or visual accuracy.
4. First-frame latency starts at the last voiced input block, including VAD and ASR. The harness samples a 24 × 16 version of the canvas every 100 ms. A mean green-channel change below 0.1 counts as a hold. A 1.2-second hold, a sampling gap of 550 ms, a 500 ms inter-clip gap or a playback interruption fails the check. World actions also flag changes of 65 or more across samples from 1.5 seconds before the first frame. These thresholds are test heuristics. Review the actual video for camera rotation, subject drift, lip sync and whether a pose lasts.
5. The city entry must start before the final segment arrives. Switching from the city to a different game without a mission may use a single shot. Check the new rules, side view and actual landscape frame. Sustained action also needs a persistent action and a generated idle successor.

## Session handling and regression workflow

The harness checks `active_sessions` before starting, between commands and while waiting for a reply. A competing session stops the run. The service offers no exclusive reservation, so use an idle window. Each group uses a fresh browser context. The requests within a group share the same call. It never attaches to a user's call. The size selector saves only width and height. Hanging up releases the renderer. The next call activates the selected size, then the script restores the saved dimensions. A final cold start restores the original active size if needed. The web service on 8870 stays running. The test leaves generation options, step overrides and image quality untouched.

Hang-up requires no active calls, a stopped player, a sleeping renderer, no renderer PID and a drop of more than 1,024 MiB on the first GPU. Other applications can affect this reading. The runner attempts cleanup on exceptions and leaves unrelated edits alone. A forced process kill skips cleanup. The local `preflight.json` preserves the initial settings for comparison.

Schedule the live GPU pass after the project's isolated checks and the existing [144-case](../world-continuity-20261218/wait/reg144.txt) and [121-case](../world-continuity-20261218/wait/reg121.txt) suites. Those links show previous runs of the project suites. Their results are separate from this voice report. Use the following tools from the repository root. Replace the directory with the new run's path when reviewing later captures.

```powershell
.venv\Scripts\python.exe -X utf8 scripts\test_voice_regression.py
.venv\Scripts\python.exe -X utf8 scripts\voice_review.py docs\voice-regression-20261218
.venv\Scripts\python.exe -X utf8 scripts\voice_promo.py docs\voice-regression-20261218
.venv\Scripts\python.exe -X utf8 scripts\voice_verify.py docs\voice-regression-20261218 --bundle
```

[Offline tests](../../scripts/test_voice_regression.py) check failure handling, competing sessions, settings, English routing and playback assertions. [Review builder](../../scripts/voice_review.py) creates a local HTML index and a timestamped frame sheet spanning the bench sequence. On future runs, inspect that sheet before approving the visuals. [Video editor](../../scripts/voice_promo.py) uses the local release's `runtime/<sid>/<sequence>.mp4` audio and caches the selected WAVs and source videos. Use `--resync` if a recording changes. The release template assumes a portrait phone viewport at the start and the default speaking rate.

The [media verifier](../../scripts/voice_verify.py) uses ffprobe to check dimensions, audio and video durations, edit ranges, subtitle timing, WAV padding and source references. It also measures canvas holds while waiting for each in-world action to start. It writes SHA-256 checksums in [media.json](media.json). The optional `--bundle` flag builds and verifies a local `voice-regression.zip` with the scripts, current full run, both edits and selected generated audio. Extract it before opening `review.html`. The archive omits service settings, the model, unrelated runs and working files. The service and any tests linked outside the package still require the project checkout.

The phone viewports are 390 × 844 and 844 × 390 at DPR 2. Chrome emulation exercises layout, contain scaling, the input bar and focus. Physical microphones, acoustic echo, Bluetooth routing, OS keyboards, sensor rotation, iOS playback and public mobile networks still need separate testing. See the [manual checklist](../user-manual.md), [isolated UI test](../../scripts/test_ui_v2.py) and [network test](../../scripts/test_stutter_network_browser.py).
