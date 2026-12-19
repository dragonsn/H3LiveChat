# Tifa across worlds

[Watch the film](story.mp4) · [English subtitles](story.srt) · [Review the calls](review.html) · [Live checks](report.md) · [Rechecked evidence](recheck.md) · [Commands and criteria](commands.json) · [Actual director prompts](director-prompts.json)

This English presentation runs **2 minutes 51.60 seconds** at 720 × 1280, 25 fps, with H.264 video, AAC audio and a selectable English subtitle track. The film follows 13 microphone requests. The live report also covers four settings or hang-up checks. The original 18-request suite and promo remain separate.

## Close-up cut

The entire film uses the portrait promo layout. Game scenes pair a player close-up with a simultaneous view of the whole arena. Portrait footage fills the width between the title and the captions. The [framing code](../../../scripts/voice_framing.py) takes response shots directly from the generated videos played during the call. The request shots use cropped browser captures. Title graphics are rendered at delivery resolution. The review page opens on a portrait preview of the reply. **Play close-up** starts that chapter with its microphone request. **Picture in picture** keeps the portrait framing. **Original reply** opens the generated take, including the in-world Japanese dialogue. The two UI buttons show the unmodified silent capture.

[Portrait](../frames/09-tifa.png) · [Platform game](../frames/04-platform.png) · [Fighting game](../frames/05-fight.png) · [Japanese dialogue](../frames/06-japanese.png)

## One command

Run this from the project root on an idle service with the [existing installation](../README.md).

```powershell
.venv\Scripts\python.exe -X utf8 scripts\voice_regression.py --suite story
```

The story suite includes editing by default. Allow about 9–12 minutes on this workstation. Each run gets its own directory under `story/runs/`. Add `--check-audio` for an offline Zira and CPU ASR pass. Add `--base http://127.0.0.1:8871` only for an isolated deployment with its own engine and a locally accessible release. No typed input or ASR injection is used. A failed check returns a nonzero exit status even when enough material exists to cut a video. Missing footage or incomplete cleanup stops editing.

| Chapter | What to watch | Result |
|---|---|---|
| Cast | Switch to Tifa, then verify the guest identity in the director, session, generated clips and player | Tifa appeared and replied in English. The microphone's final transcript was in Chinese. |
| Floating Isles | Jump a gap and collect a coin in a side-scrolling game | Six clips. Playback began 18.234 s before the last clip arrived. |
| Lava Arena | Challenge a rival, spin into a kick and fire blue energy blasts | Five clips. Playback began 12.202 s early. Dialogue began in the fifth clip. |
| Orbital Dawn | Switch to portrait, reconnect as Tifa in silver armor, enter an original science fiction film and point toward Earth | Six clips. Playback began 18.414 s early. The entrance had no requested English line. The next request produced “Blue planet.” |
| Japanese dialogue | Greet the camera, bow and thank the viewer, then return to English | The audio recognizer and UI both matched the Japanese lines. The last reply was in English. |

## Interpreting the results

**14 of 17 live checks passed. The offline recheck passed 15 of 17.** The first version looked for a caption during a silent opening shot in the lava arena. The corrected test requires a sound event for each spoken sequence and checks caption visibility when the first clip has dialogue. The [original results](report.json) and [recheck](recheck.json) retain both verdicts. The two remaining failures are the short English casting transcript and the silent film entrance. The film's subsequent English and Japanese turns passed. The independent ASR matched 7 of 18 generated English and Japanese clips exactly. Several action lines differ from their intended wording. Subtitles use the intended dialogue, translated for the Japanese scenes.

The release uses the first landscape call and a portrait retake. The initial generic request to enter a realistic science fiction movie left the background unchanged. “Enter the movie Orbital Dawn as Tifa on a space station and speak English” opened the film world. “Switch to Tifa Lockhart in silver armor and greet me in English” produced a reliable English transcript in both portrait calls. The shorter “Switch to Tifa” stays first to expose the regression. The offline [audio check](audio-check.json) recognized all 13 WAV files in isolation. The live report preserves verbatim ASR text even when its language is wrong.

The game and film worlds are original. The title card uses the existing armored Tifa clip from the project's local capture `cde8f55959ca/0439.mp4`. It is cached as [reference.mp4](cache/reference.mp4). The two calls have different guest IDs. Each retains the same Tifa identity within its call. All UI footage is from the selected browser captures. The edit removes waits. The only sound sources are the actual input WAVs and matching clip audio. The title and settings transition are silent. There is no narration or music bed. The raw WebM files are silent.

## Visual review

- [Game frames](screens/landscape-review.jpg) show the jump, coin, kick and energy effects. [Film frames](screens/portrait-review.jpg) show the space station and Earth. The pointing gesture and final wave are hard to confirm. The rear camera also makes the outfit and hair look inconsistent in several shots. Passing prompt checks do not prove visual fidelity.
- [Good morning](screens/japan-timing.jpg) and [Thank you](screens/thanks-timing.jpg) show sampled video frames and relative audio energy. The first sound occurred 33 ms and 16 ms after the first frame. This measurement includes background effects. It cannot establish phoneme-level lip sync.
- The front-facing [greeting](screens/studio-japan.jpg) and [bow](screens/studio-thanks.jpg) come from the earlier portrait call. Mouth opening and closure broadly follow the audible lines. The head dips out of view during the bow. Precise lip alignment remains **inconclusive**. The edit plays each Japanese line once, using the front-facing shot labeled “Alternate take” and its own audio. [Take metadata](closeups.json) and [Japanese diagnostics](japanese.json) preserve the source details.
- The offline editor uses the front-facing shots only when the run contains matching alternate footage and metadata. A fresh live run uses its own takes. The opening can fall back to a portrait clip if the archived reference is unavailable.

[Landscape call](raw/landscape.webm) · [Portrait retake](raw/portrait.webm) · [Alternate portrait call](raw/studio.webm) · [Restoration call](raw/restore.webm) · [Edit decisions](edit.json) · [Media metadata](media.json)

## Offline review and re-editing

From the project root, substitute the directory of any subsequent capture.

```powershell
.venv\Scripts\python.exe -X utf8 scripts\voice_story.py --audit docs\voice-regression-20261218\story
.venv\Scripts\python.exe -X utf8 scripts\voice_story_edit.py docs\voice-regression-20261218\story
```

The [runner](../../../scripts/voice_story.py) uses the same idle guard, local TTS, fake microphone, real ASR, frame observer, hang-up checks and restoration code as the baseline suite. The [editor](../../../scripts/voice_story_edit.py) reads the matching local segment files on the first edit. Keep the cache for offline reuse. The editor also updates the review page and [sample frames](../frames/index.json). New runs keep the samples in their own `frames/` directory. The [frame sampler](../../../scripts/voice_story_frames.py) requires OpenCV and FFmpeg. Physical microphones, device rotation and weak networks still need separate checks.
