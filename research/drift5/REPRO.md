# 复跑与查证

在同一台机器的项目根目录执行。需要本机原有虚拟环境、FFmpeg、live-7 的原始构建目录、验收链 I4、模型与空闲的 8766 队列。脚本不会启动 Web 或修改现有引擎参数。新跑的一轮使用空的研究工作目录，已存在回执时拒绝覆盖。保留本次结果时，将脚本复制到同层新目录复跑。不要在有实时渲染时另启 GPU 实例。

```powershell
Set-Location research\drift5
$python = '..\..\.venv\Scripts\python.exe'
& $python -B -X utf8 history.py
& $python -B -X utf8 run.py initial
& $python -B -X utf8 run.py switches
& $python -B -X utf8 build.py
& $python -B -X utf8 lab.py int8,int4 q16 s16 a16 q24 s24 q20 s20 a20 q14 s14 a14
& $python -B -X utf8 batch.py
& $python -B -X utf8 movies.py fps compare switch16 active16
& $python -B -X utf8 exact.py
& $python -B -X utf8 sync.py
& $python -B -X utf8 summarize.py --archive
& $python -B -X utf8 pairs.py
& $python -B -X utf8 matrix.py
& $python -B -X utf8 verify.py --record
```

- 本次 CPU 评分与部分视频拼接在 GPU 渲染其他组时进行。耗时会随负载、编码缓存和任务次序波动。评分和拼接读取已完成的段，未用这些处理时间计算后端循环。
- matrix.py 用新数据更新同目录 REPORT.md 内的实测表格，复跑到新目录时需带上报告模板。正文保留本次分析。verify.py 加 --record 记录新一轮哈希，核验原件时请省略该选项。
- q、s、a 分别代表关、12,288 和 4,096，数字代表目标 fps 档，14 表示 96/7。无前缀的组通过本机常驻 8766 等待空队列，l、i 前缀分别代表 18785 上相同预算的 INT8、INT4。x17 和 x21 是复用原片的精确时长成片。实验日志与 [INT8 参数](int8.json)、[INT4 参数](int4.json) 相互对应。
- [原始回执压缩包](evidence.zip)按组名分目录。anchor/6.tail 是共同 I6 的真实尾码。各段 JSON 保存请求（不重复保存大画布）、原始 job、渲染证据、前后尾码及视频哈希。frames.csv 取发布片，native.csv 在原片上取相同的新帧索引。run.py 的 canvas 只在自己的 Python 进程中扩展窗口，时间维度按完整周期计算。计时不含组外空队列等待。
- [校验脚本](summarize.py)检查每一跳的前后 SHA-256、冻结数、帧数、同提示同 seed、同配置跨引擎尾码一致性、稀疏步判定。暖机和起点共 4 个任务不入总表。量化只改视频 VAE 解码，DiT 保持 W4A4，文本编码器保持 W4A8。启动参数中的 INT8 路径是原权重文件名，实际解码精度看日志的 ViT3DDecoder int8 或 w4a4。
- [视频拼接脚本](movies.py)逐帧检查四段重封装，先比对原发布片再校验所有 PTS。可单独运行 `verify.py` 检查最终视频和证据归档，不需要重跑推理。仅保留起点与成片、日志及统计，未打包中间大文件、编译产物或模型。
