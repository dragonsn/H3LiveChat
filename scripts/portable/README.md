# H3LiveChat {version} for Windows x64

Type a message or speak into your microphone. Your configured LLM writes the reply and scene directions. MiniMax H3 runs locally through Tela to produce the video and voice.

**中文用户请先看 [便携版三步配置](PORTABLE.md)。** 解压后复制 `.env.example` 为 `.env`，填好 API 配置，运行 `download_models.cmd`，完成后双击 `start.cmd`。默认 384×640、4 步，可在设置里改。

1. Extract the entire ZIP to a short, writable path on an NTFS drive. Copy `.env.example` to `.env`. Set the provider URL and model ID. For DeepSeek, put your API key alone in `api.key` next to `start.cmd`.
2. Run `download_models.cmd` for INT8 (41.07 GB) or `download_models.cmd --variant int4` for the smaller set (31.87 GB). The same command resumes partial downloads and checks SHA-256.
3. Double-click `start.cmd`. Keep the window open and visit [the v2 UI](http://127.0.0.1:8870/v2/). Wait for engine loading before chatting. Run `stop.cmd` to shut down this copy.

Use [PORTABLE.md](PORTABLE.md) for hardware, storage, troubleshooting, model locations, license notices and optional modes. See the [Chinese user guide](docs/user-manual.md), [project statement](PROJECT_PURPOSE.md), [source README](https://github.com/dragonsn/H3LiveChat/blob/{commit}/README.md) and [image credits](characters/SOURCES.md).

H3LiveChat code is licensed under [Apache 2.0](LICENSE). **Tela is separately licensed under the Business Source License 1.1.** Read [stock Tela terms](bin/stock/LICENSE), [fork terms](bin/LICENSE), [third-party notices](bin/stock/THIRD_PARTY_NOTICES.txt), [CUDA terms](bin/NVIDIA-EULA.html) and [NOTICE](NOTICE). Models retain their own terms.
