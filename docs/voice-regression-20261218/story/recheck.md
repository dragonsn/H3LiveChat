# H3 Live Chat | Voice regression

2026-12-18T11:45:25.249049 · http://127.0.0.1:8870

Offline review of the same capture. Live UI observations are preserved. Only recorded evidence is rescored.

This release combines the original landscape call and a portrait retake. Elapsed time sums the selected cases. The source captures are listed in the JSON report.

Case | Spoken request and expectation | Observed | Seconds | First frame (ms) | Longest hold (ms) | Result
---|---|---|---:|---:|---:|---
[intro](screens/intro.jpg) · [WAV](audio/intro.wav) · [Log](logs/intro.json) | Switch to Tifa. Switch from the default character to Tifa and greet the caller in English. | 切换到TIFA。 / Hey. I'm Tifa. What's on your mind? / guest-522dfa7cf8d16575 · 640x384 · 1 clip(s) / word_accuracy, english_asr | 15.92 | 7089 | 112 | **FAIL**
[sky](screens/sky.jpg) · [WAV](audio/sky.wav) · [Log](logs/sky.json) | As Tifa enter a side scrolling platform game and describe the floating islands in English. Start a side-scrolling game among floating islands with an English introduction. | As Tifa enters a side scrolling platform game and describes the floating islands in English. / So this is the Floating Isles. The islands drift like slow clouds / guest-522dfa7cf8d16575 · 640x384 · 6 clip(s) / cutscene · 6 clips · arrival of last clip relative to first frame 18234 ms | 59.8 | 22527 | 109 | PASS
[leap](screens/leap.jpg) · [WAV](audio/leap.wav) · [Log](logs/leap.json) | As Tifa on the floating islands jump across the gap and shout here we go in English. Jump across a gap in the same game while calling out in English. | As Tifas on the floating islands jump across the gap and shout, "Here we go!" in English. / Here we go! / guest-522dfa7cf8d16575 · 640x384 · 1 clip(s) | 21.42 | 9320 | 104 | PASS
[coin](screens/coin.jpg) · [WAV](audio/coin.wav) · [Log](logs/coin.json) | As Tifa on the next island collect a gold coin and cheer in English. Reach for the gold coin and celebrate in English. | As Tifa on the next island collects a gold coin and cheers in English. / Got it! That's one more for the climb! / guest-522dfa7cf8d16575 · 640x384 · 1 clip(s) | 21.22 | 9934 | 106 | PASS
[duel](screens/duel.jpg) · [WAV](audio/duel.wav) · [Log](logs/duel.json) | As Tifa enter a side view fighting game in a lava arena and challenge your rival in English. Change to a side-view fighting game and challenge an opponent in English. | As Tifa enters a side-view fighting game in a lava arena and challenges your rival in English. / Stay down. I'm not done climbing yet. / guest-522dfa7cf8d16575 · 640x384 · 5 clip(s) / cutscene · 5 clips · arrival of last clip relative to first frame 12202 ms | 55.17 | 22439 | 108 | PASS
[kick](screens/kick.jpg) · [WAV](audio/kick.wav) · [Log](logs/kick.json) | As Tifa in the lava arena spin and kick your rival while shouting in English. Spin into a kick in the arena while calling out in English. | As Tifa in the Lava Arena spin and kick your rival while shouting in English. / Take this! / guest-522dfa7cf8d16575 · 640x384 · 1 clip(s) | 20.64 | 8861 | 112 | PASS
[ice](screens/ice.jpg) · [WAV](audio/ice.wav) · [Log](logs/ice.json) | In the lava arena keep firing blue energy blasts and count to three in English. Fire energy blasts and count aloud in the same arena. | In the lava arena, keep firing blue energy blasts and count to three in English. / One! Two! Three! Keep your guard up! Stay with me! Don't give up  / guest-522dfa7cf8d16575 · 640x384 · 2 clip(s) / Longest join 16 ms | 26.92 | 9581 | 599 | PASS
[size-landscape](screens/size-landscape.jpg) |  Select 384x640 in Settings and verify saved dimensions and automatic layout. | 384x640 · portrait | 2.47 | — | — | PASS
[hangup-landscape](screens/hangup-landscape.jpg) |  Hang up, stop playback, close the session, exit the engine and release GPU memory. | Live sessions 0, GPU memory 15165 → 1977 MiB | 3.53 | — | — | PASS
[recast](screens/recast.jpg) · [WAV](audio/recast.wav) · [Log](logs/recast.json) | Switch to Tifa Lockhart in silver armor and greet me in English. Reconnect in portrait with Tifa wearing silver armor, as in the reference clip. | Switch to Tifa Lockhart in silver armor and greet me in English. / Hey there. I'm Tifa. Ready to talk, or maybe spar a little? / guest-498bd0e663a22a90 · 384x640 · 1 clip(s) | 20.62 | 9054 | 111 | PASS
[film](screens/film.jpg) · [WAV](audio/film.wav) · [Log](logs/film.json) | Enter the movie Orbital Dawn as Tifa on a space station and speak English. Enter the original sci-fi film Orbital Dawn aboard a space station and speak English. | Enter the movie Orbital Dawn as Tifa on a space station and speak English. / guest-498bd0e663a22a90 · 384x640 · 6 clip(s) / cutscene · 6 clips · arrival of last clip relative to first frame 18414 ms / spoken | 62.69 | 26084 | 110 | **FAIL**
[window](screens/window.jpg) · [WAV](audio/window.wav) · [Log](logs/window.json) | On the space station point at Earth and say blue planet in English. Point at Earth and say blue planet in the same film. | On the space station point at Earth, and say "blue planet" in English. / Blue planet. / guest-498bd0e663a22a90 · 384x640 · 1 clip(s) | 19.72 | 8596 | 111 | PASS
[japan](screens/japan.jpg) · [WAV](audio/japan.wav) · [Log](logs/japan.json) | As Tifa on the station look at the camera and say good morning in Japanese. Face the camera and greet the viewer in Japanese. | As Tifa on the station look at the camera and say good morning in Japanese. / おはよう。 / guest-498bd0e663a22a90 · 384x640 · 1 clip(s) / Audio vs first frame 33 ms · check lip motion in the recording | 20.58 | 8889 | 112 | PASS
[thanks](screens/thanks.jpg) · [WAV](audio/thanks.wav) · [Log](logs/thanks.json) | On the space station bow to the camera and say thank you in Japanese. Bow on the station and thank the viewer in Japanese. | On the space station, bow to the camera and say thank you in Japanese. / ありがとう。 / guest-498bd0e663a22a90 · 384x640 · 1 clip(s) / Audio vs first frame 16 ms · check lip motion in the recording | 20.51 | 9180 | 109 | PASS
[home](screens/home.jpg) · [WAV](audio/home.wav) · [Log](logs/home.json) | As Tifa on the station wave to the camera and switch back to English to say goodbye. Return to English and wave to the viewer on the station. | As Tifa on the station waved to the camera and switched back to English to say goodbye. / Take care out there. Goodbye. / guest-498bd0e663a22a90 · 384x640 · 1 clip(s) | 20.84 | 8762 | 113 | PASS
[hangup-portrait](screens/hangup-portrait.jpg) |  Hang up, stop playback, close the session, exit the engine and release GPU memory. | Live sessions 0, GPU memory 15172 → 1982 MiB | 3.11 | — | — | PASS
[hangup-restore](screens/hangup-restore.jpg) |  Hang up, stop playback, close the session, exit the engine and release GPU memory. | Live sessions 0, GPU memory 15078 → 1982 MiB | 3.11 | — | — | PASS

Automated checks passed 15 / 17 in 398.27 seconds.
First frame is measured from the last voiced mic block and includes VAD and ASR. Holds are estimated from canvas samples.

Median first frame 9180 ms, slowest 26084 ms.

- [landscape · 640x384](raw/landscape.webm) · c45e3f14e307
- [portrait · 384x640](raw/portrait.webm) · 27a0da871f5c
- [restore · 416x416](raw/restore.webm) · f9bfbd180194

## Microphone recognition

11 word edits across 182 reference words in 13 recognized requests. Case, punctuation, GTA spacing and the numbers 5, 15 and 20 are normalized.

## Generated speech diagnostics

Independent audio recognition detected English in 15 of 18 spoken clips. 7 had an exact normalized transcript match. These diagnostics describe the generated voice. Input recognition is checked separately.


## Japanese dialogue

Onset compares the first sound with the first presented frame. Inspect mouth shapes separately.

- japan · おはよう。 · Audio transcript おはよう · Onset 33 ms
- thanks · ありがとう。 · Audio transcript ありがとう · Onset 16 ms

Settings restored · True

