# H3LiveChat 0.9.1.41

H3LiveChat runs a speech-driven video avatar with MiniMax H3 and Tela. Dialogue follows a conversation. Director mode stages timed takes with cast, camera and editing controls. Game mode places the player in a persistent scene. The browser shows activity and version information on both call pages.

Game and dialogue playback support progressive HTTP delivery with fragmented MP4 on browsers that expose Media Source Extensions, and keep whole-file MP4 fallback. Playback reports actual buffered state and can adapt rendition bitrate to measured throughput.

Ref2VA uses a continuous two-slot latent history with automatic resolution-aware drift defaults; FL2VA keeps ordinary history at 0.25.

This public source snapshot includes the application, two example reference packs, front ends, launch and setup scripts and a small offline test suite. The [examples](characters/SOURCES.md) are **Arthur Finch** and **Nella Vey**. The FL2VA library starts with a text lead. Select the reference library for the example portraits and synthetic voices. Local models, credentials, engine binaries, research evidence, recordings and deployment tools are separate.

## Developer setup on Windows

Use 64-bit Python 3.11 and an NVIDIA GPU for rendering. From the checkout run the following commands in PowerShell.

~~~powershell
py -3.11 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe -m unittest scripts.test_version
node scripts/test_activity_hud.mjs
~~~

The tests above need no model downloads. For actual generation, review [third-party requirements](NOTICE) and the [model downloader](scripts/download_models.py). Supply compatible Tela and CUDA binaries, H3 checkpoint and adapter, text encoder, decoder and speech assets. Review [the launcher](scripts/start.ps1) and adapt model and executable paths before starting. The optional reference library requires Ref2VA assets and local voice validation models.

Use [.env.example](.env.example) as a template for a local ignored .env file. Set your planner endpoint and model, and provide credentials through the environment or a local key file. Keep the service on a trusted network. Run scripts/start.ps1 from PowerShell and open http://127.0.0.1:8870/. Use scripts/stop.ps1 to stop your local stack. The root command files require a separate portable installation with embedded Python.

## Portrait framing

The default canvas is 384 × 512. The application binds visual instructions to the chosen aspect before generation. It publishes generated frames without an orientation filter.

See [project purpose](PROJECT_PURPOSE.md) and [license](LICENSE).
