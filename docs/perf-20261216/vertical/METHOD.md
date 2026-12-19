# 隔离复现

所有命令从 H3LiveChat 仓库根目录运行。本批导出留在 vertical。GPU 重跑请在同级新目录放入本目录的 Python 和 blind/index.html，复用上一级 lab.py、metrics.py 和 top5。脚本会写 JSONL 和临时会话，不能把新样本追加到本批。

## 只校验本批

第一条只依赖 Python 和 NumPy。第二条还依赖本机 release 和 tools/live-7-anchor 源文件，在临时目录校验两个原生补丁的顺序和 Web 补丁的 SHA。第三条是离线 Chrome 视口测试。跨机检出时，保留补丁和源文件的原始换行符。

```powershell
$py = '.venv/Scripts/python.exe'
$d = 'docs/perf-20261216'
$v = "$d/vertical"
$env:PYTHONUTF8 = '1'
& $py "$v/validate.py"
& $py "$v/prepare.py" --check
& $py "$v/test_blind.py"
```

## 重跑

需要匹配的模型、W4A4 缓存、LoRA、FFmpeg、Python 依赖、MSVC 14.38、CUDA 12.8 和静态库。缓存副本约 20 GB，仅为实验使用。确认 8870 休眠且 active_sessions 为 0，19876 未占用。prepare.py 在 TEMP 下创建新目录，复制应用、角色 JSON、ASR 及缓存，核对 9 个文件的哈希。Web 补丁默认关闭三个开关。主测试用原版 EXE，测点版在独立的 probe 目录构建。本次原生按 d552a9e 独立 fork 构建，prepare.py 也可由本机工具树叠加 top5 测点还原该起点。

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$dest = "$d/vertical-" + (Get-Date -Format 'yyyyMMdd-HHmmss')
New-Item -ItemType Directory "$dest/blind" | Out-Null
Copy-Item "$v/*.py" $dest
Copy-Item "$v/patches.json" $dest
Copy-Item "$v/blind/index.html" "$dest/blind"
$env:PERF_ROOT = Join-Path $env:TEMP ('h3-916-' + [guid]::NewGuid().ToString('N'))
$env:H3_LAB_SWEEP = '0'
$env:H3_NVML = '0'
$env:H3_BINARY_CANVAS = '0'
$env:H3_EARLY_TAIL = '0'
$env:H3_HEAD_FRAMES = '100'
$env:H3_PUBLISH_CRF = '27'
$env:H3_PUBLISH_MAXRATE = '480k'
$env:H3_PUBLISH_AUDIO_KBPS = '48'
& $py "$dest/prepare.py"
& $py "$d/top5/build_native.py"
& $py "$dest/run.py" main 44 0 8
Start-Sleep 4
& $py "$dest/run.py" rev 45 0 8 384x640 448x800 416x704 416x736 384x672 288x512 320x576
Start-Sleep 4
& $py "$dest/run.py" portrait 44 1 5 288x512 384x672 416x736
Start-Sleep 4
& $py "$dest/run.py" framing 45 1 5 416x736 384x672 288x512
foreach ($batch in 'ab','ba','idle','extra','phone','cache') {
    Start-Sleep 4
    & $py "$dest/sweep.py" $batch
}
& $py "$dest/idle_check.py"
Start-Sleep 4
& $py "$dest/run.py" shared 46 0 4 288x512 320x576 384x672 416x736
Start-Sleep 4
& $py "$dest/watcher.py"
& $py "$dest/build_capture.py"
foreach ($batch in 'stock','capture','compare','repeat') {
    Start-Sleep 5
    & $py "$dest/capture.py" $batch
}
foreach ($mode in 'base','all','watch') {
    Start-Sleep 6
    & $py "$dest/decoder.py" $mode
}
```

每轮先检查 GPU 余量和利用率，运行时若 8870 被唤醒或出现新的挂断日志会让出 GPU。也可在 PERF_ROOT 放 halt 文件中断。看日志是否有异常，发生错误的组不会自动补造数据。本批主测 44 在 Web 候选改动前启动，45 及后续在显式开关关闭或按试验设定的副本运行。仅用本地固定台词，无远程请求。本批编译和部分 CPU 核验与 GPU 任务同时进行，可能增加主机抖动，建议复验时单独运行。

## 独立分析

```powershell
foreach ($task in 'stats916','chart','quality','shared','paired','audit','continuity','standby','precision','provenance','transport','check_local','repeat','test_vertical','regress','reconnect','mobile','codec_control','codec_threads','convert_only') {
    & $py "$dest/$task.py"
}
& $py "$dest/continuity.py" int4base
& $py "$dest/continuity.py" int4all
& $py "$dest/repeat.py" --targeted
& $py "$dest/repeat.py" --current
& $py "$dest/watched_quality.py"
& $py "$dest/blind.py" main rev portrait framing shared decoder
& $py "$dest/test_blind.py"
& $py "$dest/archive.py"
```

盲评编号重新随机。只分享 blind 目录，先写评分再查看 reveal.json。R4 为共同参考实验。CSV 中各项以 1–5 表示明显缺陷至优秀。模型只观察匿名抽帧，读者可用打包的原视频另做主观评估。校验脚本针对已交付的固定批次，新的评分、运行前后哈希和日志须各自保留。

## 原始数据与补测规则

- 用原始 JSONL 的 ready 计算间隔。第一项是首个带历史续段的发布耗时，不能带入组内分位数。原生分解来自同一任务的毫秒字段，未将几项 p95 直接相加。NVML 文件按时间戳和整卡用量保存，含组间启动和清理。主表取已完成的连续链。
- 本批首次 416×736 组合第二段后报错，缓存热组第七段后让出显卡，保留 partial.json。error_evidence.py 需要另存的控制台文件 cache-run.log。重跑正常完成时 warm 读 cachewarm，首次热组中断且已有独立缓存时可用下列命令在单独的 PowerShell 进程复测。完成的两种热组只保留其一参与统计。

```powershell
$env:ALT_BIN='probe'
$env:E_CACHE='on'
$env:R_CACHE='on'
$env:PROMPT_STORE='cache-test'
& $py "$dest/run.py" warmretry 44 0 8 384x672
```

- standby、恢复长对白、故障注入和编码前导出均为附加检查。捕获构建会把虚构 QA 主持人的原始帧写入 TEMP，另需约 5 GB。记录缓冲区哈希与 PCM，不把调试导出用于测速。实验副本不进入发布目录。codec_control.py 使用解码后的固定帧作为代理输入，和真实模型编码前取样分开。
- mobile.py 用隔离副本静态资源和实际样片，拦截全部请求，只执行播放器和 SpeechStream 模块，不创建线上会话。重连测试仅在临时目录运行，把测试超时缩短为 2 秒。部分试验还需要 Node.js、Playwright、Chrome、PyAV、OpenCV 和仓库内的 YuNet / SFace。
- INT4 对照复用主组每个尺寸、种子的同一个根和后处理初始状态，仅切换视频解码精度，编码器仍为 INT8。只看权重文件名无法区分，核对 native.csv 中初始化 prec 和每次实际派发的 ViT3DDecoder 模式。int4base 对应原版，int4all 对应测点版合开。precision.py 对两组都与 INT8 的同一句比对父子摘要。paired.py 的 int4 只在相同 INT4 下对比优化。两份 int4*-continuity-stats.csv 的 delta 都相对 INT8 主组。
