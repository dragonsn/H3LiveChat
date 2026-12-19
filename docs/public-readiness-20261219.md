# H3LiveChat 公开前复查 · 2026-12-19

**建议暂缓原仓直接公开。** 当前树已分离 Tela 原生补丁，但旧提交和标签仍能取回它们，研究目录还含未核清许可的第三方代码。Tela 的 5 个资产可在历史构建条件下逐字节复现到仅 PE 时间戳不同。常规临时路径构建未达到这一标准。

从 H3LiveChat `master` 的 `ee5ba9b` 和私有 `dragonsn/tela` 的 `h3livechat` 分支 `96e6a5a` 开始检查。两库保持私有，未重写历史或移标签，未改线上 `releases/` 或 GitHub Release，未重启服务、访问 8870/8766、运行 GPU 渲染或发送语音回归。浏览器测试使用本地回放或临时端口。

## 补充复查 · 仅保留爱因斯坦

本节记录 `7af4020` 之后的最终状态。`a8f1897` 清理角色和历史记录，`421e9a7` 将缺失外部样本的换装测试改成自包含夹具。下方首轮数据保留作对照。

- **目录与图片**。从 5 个预设中删除 4 个非保留真人条目，删除 3 组对应待机配置及 1 张受跟踪的全身舞台 PNG。其余旧头像原本就不在 Git 中。`characters.json` 与 `idle-beats.json` 均只含 `einstein`。`characters/images/` 仅有 `einstein-source.jpg`、`einstein.png`，[来源与许可](../characters/SOURCES.md)仅保留该图。核查 24 个剩余图片文件及 18 段内嵌 MP4 的抽帧和用例来源，其他演示图涉及原创或虚构角色，未发现其他真人角色的肖像。抽帧核对不等于逐帧身份鉴定。
- **文档与样例**。清理前词表命中 146 个文件，涉及 72 个脚本、49 份文档和记录、13 个研究文件、7 份补丁、3 份角色资料、根 README 和一个前端脚本。[手册](user-manual.md) T-02 先切动物再返回预设，T-03 用原创厨师吴霖舟，T-04 检查已设造型，T-09 和 T-11 检查同一访客的风格和语言切换。身份、体貌、换装、角色切换、统一生成、语音报告及字幕均已处理。新语音用例切换到虚构巫师 Rowan，再返回爱因斯坦，旧录制不能当作新指令的实测结果。
- **历史材料**。性能数据保留测量值，旧角色 ID 匿名为 `archived-cast`。离线回放所需的对应缓存须在实验副本内按此目录名准备。Anchor 单测可用 `H3_TEST_ANCHOR_TAIL` 指定匹配摘要的样本。七份历史补丁的 `git apply --numstat` 均可解析，旧部署哈希和应用上下文有变化，见[补丁说明](../patches/README.md)。没有触碰线上文件或改写历史。**历史提交中仍可取回旧姓名和图片**，公开快照也应排除这些旧对象。
- **范围**。补充清理只覆盖 H3LiveChat 的当前跟踪内容。私有 Tela 的上游演示 README 和分词器词表仍有姓名匹配，未更改其演示或模型词表。本轮 Tela 改动仍为下文的 `7e1f831`。

为避免把移除的姓名重新写进仓库，143 项中英文姓名、别名及拼写变体保存在本机 `names.txt`，逐项原名与文件见 `cast-inventory.csv`。从仓库根目录执行下列命令，`$work` 指审查临时目录。清理前 146 个文件，最终 Git 索引和文件名均为 0 命中。另检查大小写、分隔符、转义字符、URL 编码及图片元数据。原始 Base64 中有两段四字母子串，核实为视频编码内容。词表与人工检查无法证明不存在任何未识别的人名。

```powershell
git grep -iIlF -f "$work/names.txt" 7af4020 --
git grep -iIlF -f "$work/names.txt" --cached --
git ls-files | Select-String -SimpleMatch -Pattern (Get-Content "$work/names.txt")
python "$work/cast_scan.py"
$env:H3_TEST_RELEASE = (Get-Location).Path
$env:CUDA_VISIBLE_DEVICES = '-1'
python -m unittest scripts.test_identity scripts.test_multilang scripts.test_world_continuity scripts.test_continuity_policy
```

**复跑结果**。共 1,277 个跟踪文件。210 个 JSON 可解析，420 个非第三方节点 Python 文件通过语法检查，`app/` 36/36 通过 `py_compile`，6 个改动的 PowerShell 脚本和前端控制器通过语法检查。角色相关四组 75/75，涵盖真实会话创建和消息处理，模拟模型返回，确认爱因斯坦的回复已进入待播队列。核心三组无样本时 12 通过、1 跳过，补样本后 13/13。模拟语音 14/14，v2 浏览器 8/8 组，Node 5/5，虚构角色 300 秒超时重连通过。未验证真实模型回复、语音或 GPU 出片。

扩展复跑 45 个模块，34 个全过，9 个有失败或错误，2 个无法启动。351 次执行中 317 通过、1 断言失败、33 错误。相较首轮，新增 2 个通过用例，原舞台图测试改成用保留首帧检验动作、相机和服装后通过。其余失败类别同首轮，未新增失败模块。详情见本机 `cast-results.csv` 和 `cast-tests/`。当前 Markdown 本地路径 4,234 处，缺目标 3,234 处，其中 3,210 处被忽略。

## 公开前应处理的事项

1. **历史中仍有 9 个 Tela 补丁。** `1d324f4` 可读到全部 9 个。远端 6 个标签中，v0.1.0 含 0 个，v0.2.0、v0.3.0 各 4 个，v0.4.0、v0.5.0、v0.5.1 各 8 个。旧补丁未随附完整 Tela 许可。[BSL 1.1 条款](https://mariadb.com/bsl11/)允许有条件再分发，原件、修改版及派生作品仍受其约束，副本须显著展示许可证。以私有 fork 的 `LICENSE` 为准。建议另建仅含核准文件、无旧历史和旧标签的发布快照，保留私有原仓。若保留历史，先逐版本核实授权及许可展示。
2. **研究快照的第三方授权待核。** `git ls-files -ci --exclude-standard` 列出 213 个虽被忽略却仍受跟踪的文件。其中 175 个在 `research/` 下五份实验目录的 `custom_nodes/` 中，分属 `author` 40 个、`comfyui-kjnodes` 125 个、`comfyui-minimax-h3-turbo` 10 个，未见随目录提交的 LICENSE。[KJNodes 上游](https://github.com/kijai/ComfyUI-KJNodes)目前标注 GPL-3.0。发布前应核对所用版本、补齐分发材料或排除这些副本。另查 `static/upstream-shenming/` 的 5 个文件、角色来源和文档截图的授权。未批量删除研究资料。
3. **新克隆无法复现整套演示。** 清理后仅保留 Einstein 预设和配套头像。无预览接通需要可播放的待机片和清单，另缺 `static/media-unlock.mp4`。模型、私有引擎、历史测试样本须另备。启动器与应用内重启各有固定路径，默认 LAN 服务和用户目录中的密钥回退也需迁移。参见 [README](../README.md) 和[素材记录](../characters/SOURCES.md)。

## 首轮检查与修复（补充清理前）

- H3LiveChat `d1bac27`、`fd09e7c` 及本报告配套说明。核对 [LICENSE](../LICENSE)、[NOTICE](../NOTICE)、[README](../README.md) 与[补丁索引](../patches/README.md)，Apache-2.0 限自有内容，未发现当前文本对 Tela 作双重授权。`.env.example` 给出原版 Tela 的 `H3_HANDOFF=off`，应用默认值未改。补齐 PyAV、PyYAML、静态目录占位、缓存父目录创建、Windows 换行规则及离线测试的会话、事件和超时处理。
- `git ls-files`、`git grep` 和补丁头检查未发现已跟踪的 Tela 二进制、头文件或原生补丁。70 个 `.patch` 涉及 56 个路径，均为应用文件或 `/dev/null`。3 个 C++ 测试通过外部头文件或 `inpaint.cpp` 引用原生实现。与 Tela 原生源码做连续 4 个非空行、超过 96 字节的精确匹配，无命中。此法不能排除短片段，`research/drift4/build.py` 和 `drift5/build.py` 中改写原生源码的字符串仍建议单独核查。
- 逐项复查迁移涉及的 13 篇文档与 `scripts/test_latent_native.py`，修复私有仓路径、相对链接和 `TELA_REPO`，另修 7 处 `split.patch` 旧链接。干净克隆中按索引导出 LF 源码，4 条 `git apply --check --no-index` 均通过。抽取 Markdown 内联本地路径后，129 个文件仍有 **3,313** 处目标未入库，涉及 2,530 个不同目标。其中 3,289 处命中忽略规则，其余 24 处多为录像或实验目录。与 `git log --all --name-only` 交叉检查，未发现剩余目标曾按该路径跟踪后被删除。未检查所有外站或页内锚点。
- 查初始 13 个提交的 1,201 个不同 blob 和修订后的跟踪文件，未发现已提交的真实 `.env`、令牌、私钥或已知格式的密钥。已复核变量名、媒体 ID 和内嵌图像等误报。本地密钥文件被忽略，另补环境变体及私钥扩展名忽略规则。模式扫描无法证明不存在任意格式的秘密。
- 路径模式命中 105 个文件、232 处，含示例和系统路径。工作区路径 35 个文件、模型目录 25 个、ComfyUI 目录 17 个、管理员目录 7 个，类别有交叉。一个内网地址共 10 处，涉及 README、`patches/live-latent-web.patch`、`scripts/start.ps1` 及 `scripts/` 下的 `accept_director_state`、`measure_camera`、`pipeline_lab`、`regression_suite`、`report_director`、`verify_world_state` 六个 Python 脚本。原值和行号保留在本机 `locations.csv`，未再写入仓库。

## Tela 复编与测试

私有 fork `7e1f831` 修订 `patches/README.md`、换行和 `H3LIVECHAT-FORK.md`，并修复 MSVC 编译测试时的内部错误。9 个补丁在各自基线上检查全部通过，8 个与迁出前 Git blob 相同，`anchor-native.patch` 仅换行不同。Release `tela-v0.5.19-h3livechat-20261219` 指向 `b1ab971`。下载的 `SHA256SUMS` 及全部 5 个资产和 fork 文档一致。Release 正文仍指向旧 Web 提交 `1d324f4`，单独下载的资产未附 LICENSE，后续分发前需处理。

Windows x64，VS 2022，MSVC 19.38.33145，CUDA 12.8.93，SM 89，CMake 4.3.3，Ninja。下列 `$work` 指本机临时目录，`$targets` 为 CMake 注册的 CPU 测试构建目标。

```powershell
tools\live-7\compile.cmd "$work\portable" -j 10
python tools/live-7/compare_pe.py "$work/release" "$work/portable/bin"
# 第二次复编完成后，核对历史路径下生成的产物
python tools/live-7/compare_pe.py "$work/release" "$work/ref/bin"
$env:CUDA_VISIBLE_DEVICES = '-1'
cmake -S native -B "$work/cpu" -G Ninja -DH3_TESTS=ON -DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_ARCHITECTURES=89
$targets = Select-String -Path native/CMakeLists.txt -Pattern '^\s*h3_add_test\(cpu\s+(\w+)' |
    ForEach-Object { 'test_' + $_.Matches[0].Groups[1].Value }
cmake --build "$work/cpu" -j 8 --target $targets -- -k 0
ctest --test-dir "$work/cpu" -L cpu --output-on-failure --timeout 120
```

**两次构建的区别**如下。第 1 次在临时 Git 克隆中用 `compile.cmd` 导出快照，产物 5/5 编出，去除时间戳后 0/5 相同。第 2 次只读使用已核对的历史源码路径，在临时目录重新生成全部对象。按 `-DH3_TESTS=OFF` 与 `cmake --build <build> --target h3-cli h3 -j 8` 重建 legacy、live7 和初始 anchor。按原路径重编 3 个 serve 单元与 `dit.cpp`，将 DiT 对象放在静态库前。split 在原编译工作目录编译 `pipeline.cpp`，对象紧跟 DiT。嵌入路径、工作目录和链接顺序均影响结果。第二次 **5/5 OK**，不代表任意克隆都能复现。

| 文件 | 字节 | Release SHA-256 前 12 位 | 允许的 PE 时间戳字段起始偏移（十进制） |
|---|---:|---|---|
| tela.exe | 53,455,872 | `9f1299e0454d` | 280, 5095940 |
| tela-live7.exe | 53,457,408 | `fb6bf923902d` | 280, 5097636 |
| tela-live7-anchor.exe | 53,482,496 | `c9f9ee80ce04` | 280, 5116804 |
| tela-live7-split.exe | 53,485,056 | `0b40e14719fb` | 280, 5119620 |
| h3.dll | 52,419,072 | `46c780dd610e` | 272, 4505316, 4246644 |

逐字节复核每个文件仅有 6 个不同字节，均在 COFF、调试或导出目录的时间戳字段内。四个 EXE 的 `--version` 均返回 `sfumato tela 0.5.19 (abi v5)`。原始哈希不同，勿替换按哈希锁定的部署文件。

- 初次 CTest 65 通过、1 未运行。`engine_inpaint.cpp` 的临时初始化列表触发 MSVC C1001，改为具名数组，保留所有非法网格用例。重编 `test_engine_inpaint` 后得到 `100% tests passed, 0 tests failed out of 66`，28.74 秒。`python scripts/perf_lint.py --strict` 通过，`python scripts/style_scan.py . --include-tests --strict` 返回 1，7 个文件中有 9 处既有 `comment_prose`。
- x64 开发者命令行执行 `python scripts/test_latent_native.py`，4 组网格各 30,720 值匹配。临时 CPU 测试驱动编译 `test_h3_prefix.cpp`，T=32、37 均通过。`cl /std:c++20 /EHsc /O2 /utf-8` 编译 `test_anchor_archive.cpp` 后回放 100/100 段，历史不变，最大绝对误差 0。未找到独立的原生 split CPU 测试入口，Web 端重锚 12/12、开关 3/3 通过。

## H3LiveChat 首轮离线验证（补充清理前）

使用本机现有 Python 3.11.16 虚拟环境，未从零安装。以下命令在隔离副本中运行，浏览器检查使用本机已有录像。

```powershell
python -m pip check
python -m py_compile @(git ls-files 'app/*.py')
python -m unittest scripts.test_native_contract scripts.test_mic_asr scripts.test_voice_control
python scripts/test_voice_regression.py
python scripts/test_ui_v2.py --src .
```

依赖检查无冲突，应用 36/36 编译通过。新克隆可导入 `app.server`，三组核心单测 12 通过、1 缺录像跳过，补本地录像后 13/13。模拟语音回归 13/13，Chrome v2 检查 8/8 组，5 个 `node scripts/test_*.mjs .` 脚本均通过。未执行 `scripts/voice_regression.py`。

按模块分别运行 `python -m unittest -v scripts.test_<名称>` 或脚本专用入口，另含研究基准。**45 个模块中 34 个全过，9 个有失败或错误，2 个未能启动。** 共执行 349 次，314 通过、1 断言失败、34 错误、0 跳过。包含上述核心和模拟语音单测及聚合脚本重复用例，不含浏览器和原生测试。`tela_publication` 在当前源码上未通过历史哈希检查，从 QA 存档按清单还原 10 个文件后 3/3 通过，计入通过数。

| 模块（省略 test_） | 通过 / 执行 | 主要现象 |
|---|---:|---|
| director、director_evidence | 1/10 | 旧接口已移除，旧动作列表与当前镜头字典不兼容 |
| flow1892 | 28/29 | 旧用例的 `name` 字段未通过现有 schema |
| idle_soften | 4/6 | 缺旧待机片元数据和尾帧 PNG |
| observe_policy、reply_length | 1/5 | 分批输入为 `None`，或文本队列为空 |
| resilience_contract | 1/6 | 期望 2 批，实际 3 批，另有空输入及缺 `prompt` |
| unified_contract | 1/11 | 缺 `Session.directory`、`SHOTS`、`ContractError`，解码接口已变 |
| research/res-20261213/test_bench.py | 0/4 | 缺历史移动端尾帧、质量数据和 Tela 日志 |
| director_state、motion_queue | 未启动 | 历史补丁与可用基线不匹配，另缺 `app.motion` |

另测离线播放。`test_reserve_toggle.py --src .` 8 组通过，世界场景生命周期 23 项及连续播放、策略回放各 3 组通过。`test_phone_gap.py . <out> --modes <mode>` 默认 6 种场景分开复跑，clean、fallback、gap、hole 通过，**web 和 stale 失败**。web 断线后播放序列为 `1,2,3,4`，未按预期重新开始第 2 段。stale 的结束事件为 `1,2`，期望仅 `1`。尚需区分客户端行为变化和旧测试预期，未改播放器来消除失败。依赖真实会话、外部服务、历史录音或缺失媒体的其余场景不在通过范围内。

原始记录仅存本机。构建见 `portable.log`、`ref.log`、`link.log`、`split.log`、`compare-portable.log`、`compare-ref.log`、`pe-fields.log`、`artifacts.csv`。测试与扫描见 `ctest-final.log`、`unit-results.csv`、`tests/`、`mode-*.log`、`locations.csv`、`missing-links.csv`。
