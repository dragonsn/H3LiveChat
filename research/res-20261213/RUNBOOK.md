# 独占窗口的复测流程

[返回总报告](REPORT.md) · [原生开关](CLI.md) · [显存依据](MEMORY.md)

## 2026-12-13 独占窗口记录

已完成[第 1 节实测](REPORT.md)。下文为原始全量设计。本轮指定每档计时两次，使用 [exclusive.py](exclusive.py) 复用 bench.py 的隔离执行流程，按每档一次预热、两次换词取样。三步组仅 320×512、384×640。另按第 2 节验证三段尾帧接续，按第 3 节单列 480×640 解码边界。没有执行四步 ancestral 或重复命中组。进程计数使用本机适配器 LUID 和每个新 PID，换机或重启后需先复核 LUID。

在已交付的空卡维护窗口，从研究目录顺序执行，每组结束确认成功及无异常再继续。仅监听 127.0.0.1:18767。

```powershell
$py = '..\..\.venv\Scripts\python.exe'
& $py -B exclusive.py --arm euler4 --execute-in-maintenance
& $py -B exclusive.py --arm ancestral3 --execute-in-maintenance
& $py -B chain_probe.py --execute-in-maintenance
& $py -B exclusive.py --arm euler4 --boundary --execute-in-maintenance
```

本轮归档的离线复核命令如下。重跑时将目录名替换为当次生成的四组时间戳。

```powershell
& $py -B extract_clips.py run-20261213-083450
& $py -B exclusive_qa.py run-20261213-083450 run-20261213-083755 run-20261213-083926 run-20261213-084106
& $py -B exclusive_budget.py run-20261213-083755 run-20261213-083926
```

## 1. 只读验证

在仓库根 PowerShell 运行。默认 `bench.py` 只把计划写到本目录。不执行项目代码，不开端口。

```powershell
$py = '.\.venv\Scripts\python.exe'
$lab = '.\research\res-20261213'
& $py -B "$lab\bench.py"
& $py -B "$lab\check_cli.py"
& $py -B "$lab\test_bench.py"
```

- [check_cli.py 第 5–40 行](check_cli.py#L5-L40) 对安装的 `render --dry-run` 做参数检查，四档 × 3 组，另测 9 种调整与 5 种预期拒绝。依据 [render.cpp 第 316–368、794–806 行](https://github.com/sfumato-ai/tela/blob/v0.5.19/native/apps/tela/render.cpp#L794-L806)，此分支先解析和验证，再直接返回。结果中的 `frames=100` 是输入，`format=INT8` 是源权重。没有显存、速度和画质含义。
- [test_bench.py](test_bench.py) 有 4 个离线测试。检查计划分组、模拟现有进程时拒绝、258 条历史记录的缓存判别、用本地归档与假客户端验证单作业状态机、视频和汇总。没有发 HTTP 请求、没有启动引擎。未覆盖真实 serve 启动、预热、缓存路径、鉴权、CUDA 及退出时序。
- [history.py 第 22–104 行](history.py#L22-L104) 在根目录项目数据中按请求宽高、音频、CFG、状态、GPU、版本、时间过滤，按作业 ID 去重。历史窗口固定为 PID 106788 的前 668 个完成事件，文件盘点截至当天 06:39:48。按 `health_before.renders + 1 … health_after.renders` 枚举候选，再用编码和解码各 ≤5.1 ms、DiT ≤30 ms 误差，以及日志输出时长和像素档交叉核对。只保留唯一符合条目。无单独 schedule 时采用请求的 steps 并标记，不能用前一条缓存状态填空。CSV 的 `log_begin` 和 `log_perf` 指向根目录 `runtime/tela.stderr.log`。历史前缀哈希见 [mem_summary.json](mem_summary.json)。
- [passive.py](passive.py) 和 [first_token.py](first_token.py) 只读分析已有的采样文件、队列、作业及阶段记录。前台以 `pipeline_timeline.jsonl` 的 `tela_http_total` 为范围，后台取 `h3idle/events.jsonl` 的开始至结束。行号为 1 起算。仅保留计数器增加 1 且 NVML 采样连续的完成作业。中断、取消、未完成、计数跳跃不得计入正常分位数。采样文件换档处有空档，`passive.json.reject` 保留剔除原因。
- [sample_gpu.py 第 11–40 行](sample_gpu.py#L11-L40) 只读物理卡 0。NVML 统计整卡，含系统和其他应用，Windows 下不能从其计算单进程分配量。[NVIDIA 计数定义](https://docs.nvidia.com/deploy/nvml-api/620/api/group__nvmlDeviceQueries.html) 与 [实机快照](gpu_info.csv) 可对照。此机 nvidia-smi 将 reserved 426 MiB 单列，采样器 `used` 接近 total − free。两种 used 不混用。
- [pdh.py](pdh.py) 采集 Windows `GPU Process Memory` 指定实例。此轮实例只适用于这次 PID 与适配器。每段仅保留采样间隔及首尾距离均 ≤200 ms 的序列。Dedicated 是进程专用显存计数，Shared 单列，不能相加当物理卡显存。Windows 特定版本存在[微软列出的进程计数偏差](https://learn.microsoft.com/en-us/troubleshoot/windows-client/performance/gpu-process-memory-counters-report-wrong-value)，因此把它作为整卡采样的补充。

## 2. 维护窗口内的执行顺序

以下命令只适用于维护窗口已经交付、当前没有运行中 Tela 的本机。脚本不会申请停服，也不会自动预约。**先跑第一条，检查每档是否有流送、降级、错帧、异常音频和显存压力，再按需跑其余两条。**

```powershell
& $py -B "$lab\bench.py" --arm euler4 --execute-in-maintenance
& $py -B "$lab\bench.py" --arm ancestral4 --execute-in-maintenance
& $py -B "$lab\bench.py" --arm ancestral3 --execute-in-maintenance
```

1. [bench.py 第 22–46、135–192 行](bench.py#L135-L192) 用 `tasklist` 查现有 Tela，任何同名实例均阻止启动。本轮脚本自定的清洁条件是启动前空闲显存 ≥20 GiB、研究盘空闲 >25 GiB、新端口 `127.0.0.1:18767` 可独占。这些是实验护栏，不能解释成 Tela 最低硬件要求。只向子进程设置随机令牌、临时缓存和输出目录。复制本机已校准的约 9.39 GiB W4A4 缓存至独立临时工作副本。要求 NTFS 硬链接可用，不链接原始权重。需保留本机原型号、文件及报告中的相对目录结构。
2. 单并发，依次 320×512、384×640、448×640、512×640。每档私有 serve 独立启动一次，加载期间不计段耗时。同一档六段共用该进程。验证 `dense`、50/50、W4A4 命中、文本 W4A8、6/3 时间表和 GPU 名，再开始。检查进程未降级、没有其他任务。收尾只终止脚本自己创建的子进程。若检测到计数不符、缺日志、显存低于 2048 MiB 或驱逐等情况，保留已有证据并停止后续实验。
3. [bench.py 第 22–40 行](bench.py#L22-L40) 每组 24 作业。首条冷形状单列，换台词 3 条为主表，原样复用最后一条 2 次作为缓存对照。每个档位都用同一份 QA 尾帧作 refs 和 first_frame、同一套中文台词及正种子、`audio=generate`、CFG 1、请求 100 帧。锁定输入便于横向比较，但固定的 320×512 参考图会限制细节，也更容易触发缓存。另测动态锚点和高精参考图时，另开组，不能与固定锚点合并。
4. [bench.py 第 47–134 行](bench.py#L47-L134) 对每段要求原生 107 帧、24 fps、正确宽高且存在音轨。记录前后健康、服务器原始日志、视频、50 ms 目标间隔的整卡采样、最大实际采样间隔。主指标 `job.tela.wall_ms`，客户端另报 POST 到文件写完的时间。若需进程专用显存，在私有进程启动后用新的 PDH 实例单独采样。调度日志可省略重复行，缺失时 `schedule_logged=false`，文本标志缺失为 unknown。分别看 `text_evictions`、`aux_evictions` 差、`heap_parks`、`streamed_blocks`、`degraded_reason`，不把 `peak_mib` 当实测。
5. 结果目录 `run-日期-时间/` 含计划、逐条 `rows.json`、按分辨率和冷热状态分组的 `summary.json`、分档证据。时间报中位数，显存报各段最大值的中位数以及全组最大值。若换台词组混入 L1/L2、降级、流式或其他不同路径，需按这些字段再分层，补足每组至少两次。不能用两轮数据声称 p95 稳定。脚本不自动打主观分。
6. 逐条盲看原片与同分辨率发布片，按同种子横向对比。记录第 0、53、106 帧的人脸、发丝、服装、边缘、纹理和文字伪影，实时看口型、眨眼、动作连贯及末帧跳变。听中文有无漏字、吞尾、静音，记 ASR 严格匹配与人工差异。对上一段原始尾帧复用另做三段链，保留第一帧与相邻尾帧。无画面不得填画质。
7. 单机浏览器复验用同一时钟记录输入、首次可听、每次播放起止和下一段首次可听。分别报告画面空档与声音空档。画面用上一段结束至下一段首帧，声音用上段最后活动块至下段第一活动块。direct 路径需本地音频回采。先固定导演结果测视频，再接回对话端测真实首声。此脚本不包含 LLM、客户端或连续会话。

## 3. 第二轮单变量实验

- 先同帧同种子比较两种 Euler 和 3/4 步，确认候选能保留口型、人物和音频。8 步 LoRA 另起组，核对本机文件与时间表，不能在 4 步 LoRA 上只调步数冒充匹配组。
- 选取最接近时长预算的一档，先单独换 `--cuda-graph auto`，记录捕获和回放。再独立换 `--spark on`，核对稀疏步骤、行数、warmup 和回退。当前脚本固定 dense，启动断言也固定 dense。Spark 实验需独立计划和校验，不能只换一个字段后复用原标签。
- 优先维持现有 W4A4 与 INT8 VAE。若高档发生驱逐或流式，先固定并发 1，检查其他 GPU 进程和主机锁页情况，再测 VAE 精度、分块边界与量化。若 512 档解码突增，补 480×640 作为两列/三列分块的分界对照。详见 [CLI.md](CLI.md) 和 [MEMORY.md](MEMORY.md)。
