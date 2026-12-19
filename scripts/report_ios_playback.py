"""Build the playback report from saved browser observations, without inferred passes."""
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'evidence/ios-playback'
NORMAL = sorted(p for p in BASE.iterdir() if p.is_dir() and (p / 'normal-av.webm').exists())[-1]
FAULT = BASE / '20261212-083510'
n = json.loads((NORMAL / 'normal.json').read_text('utf-8'))
f = json.loads((FAULT / 'ios_faults.json').read_text('utf-8'))
assert not n['errors'] and not f['errors']
assert n['build'] == f['build'] == '20261212-paths1'
marks = n['diagnostics_before_refresh']['marks']
def local(iso):
    return datetime.fromisoformat(iso.replace('Z', '+00:00')).astimezone(timezone(timedelta(hours=8))).strftime('%H:%M:%S.%f')[:-3]

rows, breakdown = [], []
for i, c in enumerate(n['cases'], 1):
    end = next(m for m in marks if m['name'] == 'speech_end' and m['sequence'] == c['speaking']['sequence'])
    rows.append(f"| {i} | {local(c['send']['at_iso'])} | {local(c['frame']['at_iso'])} | {local(c['sound']['at_iso'])} | {local(end['at_iso'])} | {c['speaking_s']:.3f} | {c['first_frame_s']:.3f} | {c['first_sound_s']:.3f} | {c['audio_live']} |")
    p = json.loads((ROOT / 'runtime' / n['session'] / f'{i:04d}.profile.json').read_text('utf-8'))
    spans = {s['stage']: s for s in p['spans']}
    tela = spans['tela_http_total']
    breakdown.append(f"| {i} | {spans['llm_total']['duration_s']:.3f} | {spans['app_gpu_queue']['duration_s']:.3f} | {tela['duration_s']:.3f} | {tela['tela']['wall_ms']/1000:.3f} | {p['elapsed_s']:.3f} | {c['speaking_s']:.3f} |")

latencies = ' / '.join(f"{c['speaking_s']:.3f}" for c in n['cases'])
text = f'''# 验收结果表

2026-12-12，当前前端版本 `{n['build']}`。**播放器故障模拟通过；整体验收未通过：真实发送到说话仍超过 5 秒，iPhone 实机未验证。**

| 验收项 | 结果 | 证据与边界 |
|---|---|---|
| Chrome，1 Mbps，发送后 ≤5 秒说话 | **未通过** | 三轮 {latencies} 秒，均为真实新生成 H3 回复 |
| 音频播放 | 通过本机浏览器验证 | 三轮 muted=false、currentTime 增长；WebAudio RMS 检出非零音频，另有现场音画录制；未测实体扬声器 |
| 思考→说话→倾听 | 通过 | 三轮完整状态流转；无脚本异常或界面错误通知 |
| play Promise 永不结束、loadeddata 缺失 | 通过故障模拟 | 原生播放照常调用，但包装返回永久 pending；事件/媒体时钟仍推进播放 |
| playing/canplay 监听也缺失 | 通过故障模拟 | timeupdate/媒体时钟推进播放 |
| 16 秒缓冲 | 通过故障模拟 | 当前画面保持、队列仍含 1002、在线、显示“正在准备回应”；放行后正常播出 |
| iOS 直连分支 | 通过 Chrome 分支测试 | iPhone UA，三段复用同一 video，MediaElementSource 调用 0 次；**不等同 Safari 实机** |
| 刷新、入口、重新加入 | 通过 | /、app.js、pcm-worklet.js 均 200；刷新后加入成功、文字保留 |
| iPhone 无超时/能出声 | **未实机验证** | 没有可用 iPhone；不得把 UA 模拟当成实机结果 |

## 浏览器时间线

独立 Chrome、全新浏览器上下文，只允许本机 8870/8871；CDP `downloadThroughput=125000, uploadThroughput=62500, latency=120`。默认 512×320、124 帧，未降画质、未提前伪报“说话”。下表时刻为北京时间，耗时来自浏览器 performance 时钟，不用服务端时间替代。

| 轮次 | 发送 | 首帧 | 首声音频信号 | 播放结束 | 到说话(s) | 到首帧(s) | 到首声(s) | 未静音且时钟增长 |
|---|---|---|---|---:|---:|---:|---|
{chr(10).join(rows)}

首声为浏览器 WebAudio analyser RMS >0.008，不是实体音箱测量。浏览器启动时静音系统输出，避免干扰现场设备；录制从浏览器音频图取得真实播放音轨。模拟麦克风是静音设备，三轮通过文字发送。完整页面录屏 118.280 秒，含加载、三轮回复、等待/倾听和最后刷新；独立音画录制 89.977 秒，不冒充连续生成讲话。音画文件有 VP9 视频和 Opus 音轨，实际音轨 mean_volume=-15.3 dB，核验日志在 audio-verification.txt。

| 轮次 | LLM(s) | 应用 GPU 排队(s) | Tela HTTP(s) | Tela 内部 wall(s) | 服务端发布 profile(s) | 浏览器到说话(s) |
|---|---:|---:|---:|---:|---:|---:|
{chr(10).join(breakdown)}

仍差到 5 秒的部分没有消失。本轮没有改模型步数、分辨率或质量判据；早发媒体请求可以与生成重叠，但不能消除真实推理与发布耗时。最新录制第三轮还有应用 GPU 排队 3.386 秒，服务端 profile 已明确记录，不能归咎于带宽或播放器。此前同版本另一组测试为 5.549 / 5.585 / 5.403 秒，保留于 `20261212-083510/normal.json`，没有只选最快样本。

## 改了什么

- 去掉 preload 对 loadeddata 的等待；源地址设置后即可调用 play。由 playing、canplay/timeupdate 和媒体时钟判断开始，play Promise 挂起不会阻塞。
- Safari/iOS 走直接 video 音频，复用在用户点击中激活的同一个元素，不连接 MediaElementSource。其它浏览器仅在成功播放后尝试接入 WebAudio，失败保留直连。加入通话中的音频激活放在点击同步阶段，初始化不等待待机播放成功。
- 15 秒只显示“缓冲较慢，正在继续加载。”，保留当前帧、队列和准备回应状态；恢复后继续播放。没有“媒体缓冲超时”或退回待机分支。
- 保留所有媒体事件埋点，并修正 data.name 覆盖 mark 名称的问题：`name=media`，事件名在 `media_event`。通过现有 telemetry 接口异步写入服务端，失败不影响连接状态。
- 保留并回归测试工作区中的 revision 同步改动，重复观察同一 revision 不取消正在加载的视频。没有删除入口文件。版本查询参数使刷新加载本次代码。
- 增加提前媒体请求端点，必须等最终文件已发布才返回，不暴露部分写入文件；Range 206 单元测试通过。仅为载入这个端点重启本项目 8870 一次；没改 nginx、证书、登录或其它服务。

WebKit 官方说明支持用户手势激活、inline 播放和按元素处理自动播放权限的设计：[iOS video policies](https://webkit.org/blog/6784/new-video-policies-for-ios/)、[auto-play policy changes](https://webkit.org/blog/7734/auto-play-policy-changes-for-macos/)。这不能代替 iPhone 实机验证。

## 证据绝对路径

- 带实际音轨的浏览器画面录制：`{NORMAL / 'normal-av-indexed.webm'}`（仅复制流补容器索引，无拼接/加速/补声；原始 normal-av.webm 保留）
- 完整页面录屏（Playwright 视频本身无音轨）：`{NORMAL / 'normal.webm'}`
- 故障模拟完整页面录屏：`{FAULT / 'ios_faults.webm'}`
- 说话截图：`{NORMAL / 'normal-1.png'}`、`{NORMAL / 'normal-2.png'}`
- 16 秒缓冲截图：`{FAULT / 'slow-buffer.png'}`
- 原始逐轮数据：`{NORMAL / 'normal.json'}`
- 故障数据：`{FAULT / 'ios_faults.json'}`
- 媒体事件服务端日志：`{ROOT / 'runtime' / f['session'] / 'events.jsonl'}`（build={f['build']}，14 批遥测、128 条媒体事件）
- 入口 HTTP 状态与文件 SHA256：`{FAULT / 'http-final.json'}`
- 复测命令：`.venv\\Scripts\\python.exe scripts/verify_ios_playback.py normal ios_faults`

## 未完成项

1. 发送到说话 ≤5 秒未达标，不能宣布整体验收通过。
2. iPhone 实机播放和实体出声未测。Windows Playwright WebKit 测试端口没有 AudioContext，且本地 MP4 实播报解码错误；失败记录保留，未作为 Safari 通过证据。
'''
(BASE / 'REPORT.md').write_text(text, 'utf-8')
print(BASE / 'REPORT.md')
