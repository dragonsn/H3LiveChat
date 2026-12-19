# 16 fps 复测方法与复现

本目录输出属于 2026-12-16 这次复测。使用仓库根目录的 .venv、FFmpeg、Chrome、模型和本地缓存，不运行部署脚本。新测试请复制本目录新脚本到 docs/perf-20261216 下的空白同级目录，保留上一级 lab.py、metrics.py、top5 与 vertical。不要把新记录追加到已有 JSONL。旧的 prepare.py 对应上线前构建，本次用 isolate.py。

## 生成

```powershell
$py = '.venv/Scripts/python.exe'
$f = 'docs/perf-20261216/fps16-repeat'
$env:PERF_ROOT = Join-Path $env:TEMP ('h3-avpair-'+[guid]::NewGuid().ToString('N'))
$env:PYTHONUTF8 = '1'
& $py "$f/isolate.py"
& $py -m pip install --target "$env:PERF_ROOT/landmarks" --no-deps mediapipe==0.10.21 protobuf==4.25.8 absl-py flatbuffers sounddevice
& $py "$f/bench_av.py" pair1
# 如监控让出，下一条会等待空闲并跳过完整链，参数为最晚允许再次启动的 Unix 时间
& $py "$f/resume.py" $([DateTimeOffset]::Now.ToUnixTimeSeconds()+1800)
& $py "$f/saved_av.py" saved1
& $py "$f/hot_av.py" hot1
& $py "$f/transition_av.py" switch1
```

- [隔离副本](isolate.py)从 releases/latent-20261214-live 取 app、bin、static、ASR、角色 JSON 和 engine.json，并复制 W4A4 缓存到 TEMP。模型只读，服务监听 127.0.0.1:19876。只向 8870 查询 health。沿用 [lab.py](../lab.py) 在启动前检查零会话、引擎休眠、空闲显存 >19,000 MiB、利用率 ≤10%、端口空闲。监控启动后轮询线上 hangup 日志大小与健康状态，触发时只退出实验子进程。可在 PERF_ROOT 建立 halt 文件使实验停止。[探测记录](checks.jsonl)使用 Unix 秒。pair1 在生成首条 24 fps 待机链时让出，没有将中断片段计作成功样本。pair2 使用不同的待机缓存键前缀，防止缓存命中替代推理。
- [主测](bench_av.py)运行 [真实 worker](../top5/common.py) 及 idle.api_idle_runner，用同一套虚构成年主持人、八句中文、静态镜位和 breathe。每个尺寸和种子单独生成根，复制相同的父尾张量及后处理状态到各分支。顺序为 seed 44 先 384 再 320，先对白 24、对白 16、待机 68/85、待机 119、待机 79，seed 45 反序。对白实际走 pipeline、预取、异步写片、媒体检查、SenseVoice 诊断。待机按父 ID 串行生成，连续请求 lead=5，不伪造对白的预取。79 组使首段和续段都选 IDLE_WINDOW，便于连续测量。24 组在隔离进程把两个静默窗口都设为 (141,119,24)，跳 22 帧，不给无声原片加音轨。均为有父张量的续接，未覆盖无父首屏。
- 质量候选用 INT4 视频解码、W4A4 DiT、W4A8 文本、INT8 视频编码配置、双 LoRA 1.0/0.7、四步 euler_ancestral、Spark on / 4096 / 0.2 / 0.2、Anchor 开 0.25、七格 latent、Color Match 和 H3 Soft、CRF 27 / maxrate 480k，关闭字幕修复、图和缓存，启用一秒 GPU Guard、提前写片交接、binary canvas、NVML、发布并行。提前交接和 binary canvas 只用于适用的对白。缓存开关指 step、encode、ref，权重缓存保留。另见 [保存配置复测](saved_av.py)，继续复用各尺寸的同一起点。
- 唯一的长对白改动是临时替换 postprocess.encode 的入参，保留序号 22 + round(i × 1.5)，i=0…78。输入仍为 141 帧，保留原发布音频参数与原 119/24 秒排片时钟。两版各自跑完全部渲染，核对父摘要、提示、尾张量及原音频。16 fps 的文件为 79 帧，应用内部原 119 帧排片元数据只作实验时钟，不是可部署实现。完整 24 fps 对照不改发布函数。单句另测现有 124→100 逻辑。
- [耗时](stats_av.py)为线性分位数。对白单段从 tela_http_total 开始到 segment_ready_at，首段另报从请求开始算的延迟。待机从发起生成到返回，包含健康检查、重试和退避。间隔按同链相邻 ready 相减，包含待机的少量记录开销。阶段与间隔均只用第 2–8 段，峰值覆盖首段。encode 为原生任务 encode_ms，不等于视频转码。publish 包含 CPU 解码、后处理、x264、AAC（仅对白）、封装和进程通信。NVML 每 50 ms 采样整卡已用 MiB，包含桌面及并行任务，不是单进程分配。超时按该段可播秒数计。minlead 模拟开始时有一整段 119/24 秒对白可播，逐段扣掉实际等待再增加新片时长。未计公网、排队、外部导演与播放器冷启动，不能据此承诺实时。
- [同片交叉复发](replay_av.py)另读 TEMP 下 h3-916-1216 的 int4watchall44/45 存档，先对照既有 JSONL 原片 SHA-256，再使用当前副本及同一份父后处理状态。每个输入按正反顺序各测一次。含初次启动。archive_match 比较整个 24 fps MP4 文件与存档，pcm_match 比较本次 24 / 16 音频。未将存档当作本次 GPU 实测。
 
## 离线分析

```powershell
foreach ($s in 'stats_av','sound','edges_av','windows','short_av','lips','visual_av','strict_pair','samples_av','test_review','results_av') {
    & $py "$f/$s.py"
}
& $py "$f/play_av.py" 384x672 320x576
foreach ($s in 'long_av','marker_av','browser_stats','join_plot') { & $py "$f/$s.py" }
# 需要此前的垂直档存档
& $py "$f/replay_av.py"
```

- [音频](sound.py)逐包对 PTS、时长、包大小及 AAC 负载做摘要。ffprobe 的流时长、末包 PTS+duration、裸解码长度分别计数。按 32 kHz 单声道 float32 解码，原片基准取下混后的 [round(22/24×32000),188000)；比较延迟、相关与残差。FFmpeg ebur128=peak=true 给积分响度和真峰值，Welch 2048 点、50% 重叠，f999 为累计功率 99.9% 频率，并非硬截止。12–16 kHz 按功率占比转 dB。ASR 走发布端同款 sherpa-onnx SenseVoice INT8 CPU 的 16 kHz 分析副本，取 token 和 CTC 时间戳，词表最长匹配，未命中保留单字。时间取词首 token，约 60 ms 量化，不能作为强制对齐真值。
- [边缘与脉冲](edges_av.py)以 10 ms RMS>0.004 为有声。检测绝对值 ≥1 的样本、接缝两侧样值差，以及 7 kHz 高通后峰值 >0.1 且高出前后各 5 ms 局部峰值 20 dB 的孤立脉冲，中心避开 0.5 ms。不能证明人耳听不到任何瑕疵。sound.py 中 step_over_half 只统计相邻样本跳幅，不作为咔哒声判定。
- [窗口负对照](windows.py)分别用 141 帧原片尝试走静默发布，然后仅截短视频至 107 或 90 帧并核对原音频未变，送进允许的几何窗口。另两支路分别将完整 24 fps 发布音轨复用，或将其补齐/裁到视频时长再编码。它们仅用于演示错误对接风险。真实静默文件也逐份验证音轨数。
- [嘴型](lips.py)以 MediaPipe Face Mesh 上下唇内缘 13–14 的距离除以嘴宽 61–291。按实际帧保持重建 1 ms 序列，取 24 与 16 之间 ±240 ms 范围、步长 5 ms 的最大相关。按识别出的普通话双唇音 m/b/p 字，在 CTC 时间前 200 至后 100 ms 取最小开口帧。正数表示视觉事件更晚，窗口中可能有多个闭口。未用简单音量对口型的 lag24/lag16 当绝对同步，部分落在搜索边界，证据弱。
- [视觉](visual_av.py)每秒同时间点抽 4 帧，YuNet 最大脸、SFace 归一向量与各自根片均值算余弦，E100 为灰度 Sobel 梯度幅值大于 100 的像素百分比，σ 为灰度标准差。段内取中位数再按段汇总。motion 为相邻帧全图 BGR 绝对差均值，jump95 为段内 p95，seam 为上段尾到本段首的 MAE（含根到第一段）。不同渲染窗会改变运动内容，不能把整条待机链的差值全归因于 fps。拼屏预览为 48 fps 整数倍帧保持，附带的单段原文件才是音质核验对象。
- [浏览器](play_av.py)用 Playwright 启动独立离线 Chrome，软件解码，内存响应只提供隔离静态文件和 media.fragment_mp4。桌面 1280×800 用默认分片，390×844 开启移动视口和触摸并模拟按关键帧分片。后者不是 iOS ManagedMediaSource 或真机。使用发布版 SpeechStream、预先就绪的片段，输出路由为 MediaElementSource → AudioWorklet，采集 48 kHz PCM，输出静音。逐段用相关峰定位音频在图时钟中的起点。每帧偏移 = AudioContext.currentTime + (expectedDisplayTime − 回调时间) / 1000 − 本段波形起点 − 帧在段内的 mediaTime。以 ms 报带符号中位数、绝对值 p95。另以 getOutputTimestamp 外推到虚拟输出端。回调通常漏掉预载的第一帧，丢帧另读 getVideoPlaybackQuality。20 ms 块原始 RMS>0.004 且捕获 RMS<0.0001 算掉音。单独用 [段末标记](marker_av.py) 发现更短的切尾，先用原声定位，再比较头尾 23 ms 单频幅度。原始时钟序列在同名 JSON。未测真实扬声器、蓝牙、屏幕与网络。

- [同源补充](strict_pair.py)使用每段主测 24 fps 原片，按链从相同根状态独立推进 16 fps 后处理。两条原片有视频像素差异的情况也因此得到控制。
- [保存配置](saved_av.py)与[热缓存复测](hot_av.py)隔离运行。热缓存组启动新进程，使用同一份已经填充的提示缓存，先 16 后 24。后台 CPU 取证与部分生成时间重叠，未对桌面调度、磁盘延迟或杀毒扫描做归因，主表保留尾部慢点。
- [待机转对白](transition_av.py)直接选择主测生成的真实待机尾张量与后处理状态，将其设为测试会话的 idle_anchor，按同一条脚本生成 24 fps 短答。reclock 对照只改待机视频包时间戳，继续引用完全相同的原始尾张量。检验服务端续接，不覆盖用户点击到浏览器切换的等待。
- [回放页自检](test_review.py)用本地 file URL 检查两档尺寸和四种模式、逐帧前后、变速播放、三段接缝 WAV 以及移动宽度是否溢出。复现时把 review.html 复制到测试目录。主报告里的时间表和质量表可用 results_av.py tables 输出。生成后的 SHA、链接与原始文件检查见 verify_av.py。
