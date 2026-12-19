# H3 Live Chat | Voice regression

2026-12-18T11:12:11.308931 · http://127.0.0.1:8870

Offline review of the same capture. Live UI observations are preserved. Only recorded evidence is rescored.

## Visual review

Playback checks passed for these requests, but the rendered actions diverged from the plan.
See the [timestamped frames](screens/continuity.jpg) and [uncut recording](raw/landscape.webm).

- **sit · FAIL** · At 01:39.9 the character is seated on the bench. By 01:42.6 he has left it and at 01:47.8 he sits on a car. The director still specifies the bench.
- **stand · INCONCLUSIVE** · The character is already moving at 01:53.1, before the new clip starts at 02:00.6. The recording cannot establish that the command caused him to stand up from the bench.

## Automated checks

Case | Spoken request and expectation | Observed | Seconds | First frame (ms) | Longest hold (ms) | Result
---|---|---|---:|---:|---:|---
[hello](screens/hello.jpg) · [WAV](audio/hello.wav) · [Log](logs/hello.json) | Say hello to me in English. Show live dictation, then play the greeting with English captions. | Say hello to me in English. / Hello there! Curiosity is the best way to begin any conversation. / einstein · 416x416 · 2 clip(s) / Longest join 16 ms | 22.45 | 7486 | 108 | PASS
[ask](screens/ask.jpg) · [WAV](audio/ask.wav) · [Log](logs/ask.json) | What's your favorite color? Toggle captions during the answer and verify the last two exchanges in order. | What's your favorite color? / I have a soft spot for violet, the color of the short wavelengths / einstein · 416x416 · 3 clip(s) / Longest join 16 ms | 28.19 | 7059 | 110 | PASS
[stop](screens/stop.jpg) · [WAV](audio/stop.wav) · [Log](logs/stop.json) | Tell me a twenty second story about outer space. Press Stop during playback. Verify cancellation, an empty queue and no further frames from the old reply. | Tell me a twenty-second story about outer space. / Imagine a tiny star, no bigger than a grain of sand. / einstein · 416x416 · 1 clip(s) / Stop latency 30 ms | 13.81 | 6915 | 108 | PASS
[stopvoice](screens/stopvoice.jpg) · [WAV](audio/stopvoice.wav) · [Log](logs/stopvoice.json) | Please stop reading. Recognize the English playback control while listening. Verify cancellation without creating a new reply. | Please stop reading. / Playback control · True | 4.89 | — | — | PASS
[size-base](screens/size-base.jpg) |  Select 384x640 in Settings and verify saved dimensions and automatic layout. | 384x640 · portrait | 2.5 | — | — | PASS
[hangup-base](screens/hangup-base.jpg) |  Hang up, stop playback, close the session, exit the engine and release GPU memory. | Live sessions 0, GPU memory 15087 → 1977 MiB | 3.42 | — | — | PASS
[cast](screens/cast.jpg) · [WAV](audio/cast.wav) · [Log](logs/cast.json) | Switch to the archived character. Switch to the archived character. Check the director, session and player. | Switch to the archived character. / Good day. Shall we let an apple ask the first question? / archived-cast · 384x640 · 1 clip(s) | 16.36 | 8177 | 106 | PASS
[return](screens/return.jpg) · [WAV](audio/return.wav) · [Log](logs/return.json) | Switch back to Albert Einstein. Switch back to Einstein and play the new character. | Switch back to Albert Einstein. / Ah, back to me. Shall we ask a beam of light a question? / einstein · 384x640 · 1 clip(s) | 15.34 | 6879 | 195 | PASS
[scene](screens/scene.jpg) · [WAV](audio/scene.wav) · [Log](logs/scene.json) | Change the background to a beach at sunset. Change the background to a beach at sunset without entering a game world. | Change the background to a beach at sunset. / A beach at sunset, then. Even light takes its time there. / einstein · 384x640 · 1 clip(s) | 18.61 | 8497 | 106 | PASS
[outfit](screens/outfit.jpg) · [WAV](audio/outfit.wav) · [Log](logs/outfit.json) | Put on a bright red jacket. Show a new red outfit. | Put on a bright red jacket. / Red, like a photon with somewhere to be. / einstein · 384x640 · 1 clip(s) | 16.8 | 7593 | 104 | PASS
[anime](screens/anime.jpg) · [WAV](audio/anime.wav) · [Log](logs/anime.json) | Make it look like an anime. Apply an anime or cartoon style. | Make it look like an anime. / Anime, then. Even the sunset gets a little more expressive. / einstein · 384x640 · 1 clip(s) | 18.09 | 8831 | 107 | PASS
[sing](screens/sing.jpg) · [WAV](audio/sing.wav) · [Log](logs/sing.json) | Please sing the words, stars dance above the sea. Check the singing prompt, audio onset, captions and playback through the last frame. | Please sing the words: "Stars dance above the sea." / Stars dance above the sea. / einstein · 384x640 · 1 clip(s) | 17.36 | 7480 | 107 | PASS
[long](screens/long.jpg) · [WAV](audio/long.wav) · [Log](logs/long.json) | Tell me a fifteen second story about a star in the ocean. Play at least two story segments in order without a stall. | Tell me a fifteen-second story about a star in the ocean. / A small star slipped from the sky one evening. It sank into the s / einstein · 384x640 · 3 clip(s) / Longest join 16 ms | 30.56 | 8966 | 695 | PASS
[size-portrait](screens/size-portrait.jpg) |  Select 640x384 in Settings and verify saved dimensions and automatic layout. | 640x384 · landscape | 2.48 | — | — | PASS
[hangup-portrait](screens/hangup-portrait.jpg) |  Hang up, stop playback, close the session, exit the engine and release GPU memory. | Live sessions 0, GPU memory 15173 → 1977 MiB | 3.12 | — | — | PASS
[city](screens/city.jpg) · [WAV](audio/city.wav) · [Log](logs/city.json) | Enter a neon city in an open world game like G T A five. Enter an original city game with rules and a camera. Start the cutscene before the last segment arrives. | Enter a neon city in an open-world game like GTA 5. / Well, this city certainly bends the light. A moving frame changes / einstein · 640x384 · 6 clip(s) / Playback began 18484 ms before the final segment arrived | 63.02 | 24154 | 109 | PASS
[sit](screens/sit.jpg) · [WAV](audio/sit.wav) · [Log](logs/sit.json) | Sit down on that bench and stay seated. Stay in the city and sit on the bench. Check motion across the transition. | Sit down on that bench and stay seated. / A bench is a fine laboratory for patience. I will stay seated and / einstein · 640x384 · 2 clip(s) / Wait loops 1, peak image delta 45.453 | 26.08 | 9251 | 499 | PASS
[stand](screens/stand.jpg) · [WAV](audio/stand.wav) · [Log](logs/stand.json) | Now stand up, please. Stand up in the same world and check playback continuity. | Now stand up, please. / Up we go. A change of position changes the view. / einstein · 640x384 · 1 clip(s) / Wait loops 1, peak image delta 42.789 | 20.25 | 8986 | 109 | PASS
[prop](screens/prop.jpg) · [WAV](audio/prop.wav) · [Log](logs/prop.json) | Take out a water pistol and hold it up. Raise a water pistol in the same world and check continuity. | Take out a water pistol and hold it up. / A water pistol: a small experiment in pressure and aim. / einstein · 640x384 · 1 clip(s) / Wait loops 1, peak image delta 27.336 | 19.44 | 7857 | 111 | PASS
[arena](screens/arena.jpg) · [WAV](audio/arena.wav) · [Log](logs/arena.json) | Switch to a side view arcade fighting game on a rooftop. Switch worlds and verify fighting rules, a side view and the landscape canvas. | Switch to a side view arcade fighting game on a rooftop. / A rooftop duel. Let us test momentum. / einstein · 640x384 · 1 clip(s) | 20.25 | 9319 | 110 | PASS
[power](screens/power.jpg) · [WAV](audio/power.wav) · [Log](logs/power.json) | Keep firing blue energy blasts. Keep the fighting world, persist the action and play a generated follow-up clip. | Keep firing blue energy blasts. / Blue energy blasts, steady and bright. / einstein · 640x384 · 1 clip(s) / Wait loops 1, peak image delta 42.18 | 23.84 | 8301 | 110 | PASS
[size-landscape](screens/size-landscape.jpg) |  Select 384x640 in Settings and verify saved dimensions and automatic layout. | 384x640 · portrait | 2.45 | — | — | PASS
[hangup-landscape](screens/hangup-landscape.jpg) |  Hang up, stop playback, close the session, exit the engine and release GPU memory. | Live sessions 0, GPU memory 15165 → 1975 MiB | 3.11 | — | — | PASS
[wave](screens/wave.jpg) · [WAV](audio/wave.wav) · [Log](logs/wave.json) | Look at the camera and wave goodbye. Return to portrait and wave goodbye on the new canvas. | Look at the camera and wave goodbye. / Goodbye, and keep asking questions. / einstein · 384x640 · 1 clip(s) | 19.8 | 8322 | 109 | PASS
[hangup-back](screens/hangup-back.jpg) |  Hang up, stop playback, close the session, exit the engine and release GPU memory. | Live sessions 0, GPU memory 15157 → 1975 MiB | 3.11 | — | — | PASS
[hangup-restore](screens/hangup-restore.jpg) |  Hang up, stop playback, close the session, exit the engine and release GPU memory. | Live sessions 0, GPU memory 15069 → 1975 MiB | 3.14 | — | — | PASS

Automated checks passed 26 / 26 in 534.75 seconds.
First frame is measured from the last voiced mic block and includes VAD and ASR. Holds are estimated from canvas samples.

Median first frame 8301 ms, slowest 24154 ms.

- [base · 416x416](raw/base.webm) · ea8cdd508ba2
- [portrait · 384x640](raw/portrait.webm) · feb0f44ec5bd
- [landscape · 640x384](raw/landscape.webm) · cd987db79b49
- [back · 384x640](raw/back.webm) · d19f6d75bed8
- [restore · 416x416](raw/restore.webm) · 1d6e3d9460ab

## Microphone recognition

0 word edits across 128 reference words in 18 recognized requests. Case, punctuation, GTA spacing and the numbers 5, 15 and 20 are normalized.

## Generated speech diagnostics

Independent audio recognition detected English in 28 of 28 spoken clips. 23 had an exact normalized transcript match. These diagnostics describe the generated voice. Input recognition is checked separately.


Settings restored · True

