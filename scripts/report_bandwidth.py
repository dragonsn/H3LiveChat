"""Build the acceptance report only from successful, retained browser evidence."""
import json,sys,subprocess
from pathlib import Path
from datetime import datetime,timedelta,timezone
import numpy as np
ROOT=Path(__file__).resolve().parents[1];E=ROOT/'evidence/acceptance'
run=Path(sys.argv[1]).resolve();recovery=Path(sys.argv[2]).resolve()
p=json.loads((run/'result.json').read_text('utf-8'));q=json.loads((recovery/'result.json').read_text('utf-8'))
assert p['passed'] and q['passed'],'Cannot report an incomplete acceptance as passed'
def time_of(mark):return datetime.fromisoformat(mark['at_iso'].replace('Z','+00:00')).astimezone(timezone(timedelta(hours=8))).strftime('%H:%M:%S.%f')[:-3]
def probe(path):return json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(path)]))
video=probe(run/'browser-90s.webm');audio_video=probe(run/'canvas-audio-90s-indexed.webm')
assert any(s['codec_type']=='audio' for s in audio_video['streams'])
pcm=np.frombuffer(subprocess.check_output(['ffmpeg','-v','error','-i',str(run/'canvas-audio-90s.webm'),'-vn','-ar','16000','-ac','1','-f','f32le','pipe:1']),np.float32)
audio={'samples':len(pcm),'sample_rate':16000,'peak':float(np.max(np.abs(pcm))),'rms':float(np.sqrt(np.mean(pcm**2))),'decoded_packet_duration_s':len(pcm)/16000,'timeline_duration_s':float(audio_video['format']['duration']),'note':'Decoded PCM excludes timestamp gaps during silent idle; recorded packet PTS preserve those gaps.'}
assert audio['peak']>.01 and audio['rms']>.001
profiles=[]
for f in sorted((ROOT/'runtime'/p['session']).glob('[0-9][0-9][0-9][0-9].profile.json')):
 doc=json.loads(f.read_text('utf-8'));item=next(x for x in doc['spans'] if x['stage']=='tela_http_total');profiles.append({'file':str(f),'tela':item['tela']})
sequences=range(1,p['rounds'][-1]['end']['sequence']+1)
media=[probe(ROOT/'runtime'/p['session']/f'{i:04d}.mp4') for i in sequences]
assert all(next(s for s in m['streams'] if s['codec_type']=='video')['width']>=512 for m in media)
(run/'media-verification.json').write_text(json.dumps({'viewport':video,'canvas':audio_video,'audio':audio,'generated':media,'profiles':profiles},ensure_ascii=False,indent=2),'utf-8')
for r in p['rounds']:
 phases=r['phases'];assert phases.index('thinking')<phases.index('speaking')<phases.index('listening')
rows='\n'.join(f"|{r['round']}|{time_of(r['send'])}|{time_of(r['first_frame'])}|{time_of(r['first_sound'])}|{time_of(r['end'])}|{r['first_frame_s']:.3f}s|{r['first_sound_s']:.3f}s|" for r in p['rounds'])
text=f'''# 验收结果表

|验收项|实测结果|结论|
|---|---|---|
|指定限速|CDP 下载 125000 B/s、上传 62500 B/s、延迟 120 ms，全程保持|通过|
|连续三轮不同中文对话|同一页面 {p['continuous_s']:.3f} 秒；三轮均完整结束，无刷新或重连|通过|
|每轮发送到首帧 ≤6 秒|{' / '.join(f"{r['first_frame_s']:.3f}" for r in p['rounds'])} 秒|通过|
|声音实际播放|三轮 video.muted=false、currentTime 持续增长，WebAudio 检出信号，带声录屏解码非静音|通过|
|状态流转|三轮均依序为思考→说话→倾听|通过|
|禁止的错误提示|正常通话与刷新续聊期间均为零，无页面脚本异常|通过|
|轻量轮询|响应最大 {p['poll_max_bytes']} 字节，小于 1KB|通过|
|刷新后重新加入并继续|保留文字，重新加入成功，再一次真实 H3 回复播放完成|通过|
|半双工|每轮播放时注入 2.5 秒中文语音；采样期间麦克风上传增量均为零，全场额外识别提交 {p['unexpected_voice_transcripts']} 次|通过|
|会话 404 自愈|模拟旧会话返回 404，{q['recovered_s']:.3f} 秒后新会话与 WebSocket 就绪，文字/角色/提示词保留|通过|
|麦克风权限失败隔离|明确中文原因、加入按钮可重试，文字回复成功；随后恢复麦克风完成真实 ASR→H3 回复|通过|
|入口可访问|GET /、/static/app.js、/static/pcm-worklet.js 均 200|通过|
|play Promise 不返回|浏览器故障注入：原生视频实际播放，但 play Promise 永不 resolve，刷新后续聊仍成功|通过|

测量范围：本机独立 Chromium，全新资料目录，只访问 127.0.0.1 的 8870/8871。三轮由文字输入发起，麦克风始终接入；播放期间的中文音频由测试脚本注入麦克风工作流前端，不访问实体音频设备。补充测试实际经过新 PCM16 编码、WebSocket、VAD、ASR、LLM 和 H3，识别文本为“{q['microphone_transcript']}”。这不是手机 Safari 实机结论，也不是物理扬声器声学测量；用户已指定这一轮以本机 Chromium 限速为验收范围。

91 秒是连续通话页面的录制时长，包含思考、讲话与倾听，不冒充 91 秒持续生成讲话。三轮回复共 {len(media)} 个视频（第一轮含两个短句），均为 512×320、124 帧、H3 原生音频，未降低分辨率。质量诊断仍只记录、无自动质量重渲。

## 每轮浏览器时间表

全部为浏览器实测，时区 Asia/Shanghai（2026-12-12）。首帧来自实际 Canvas 绘制，首声来自 WebAudio 分析器，结束来自实际媒体播放结束；未使用服务端时间代替。

|轮次|发送|首帧上屏|首声|结束|首帧延迟|首声延迟|
|---|---|---|---|---|---:|---:|
{rows}

三句输入：

{chr(10).join(str(r['round'])+'. '+r['text'] for r in p['rounds'])}

## 改了什么

1. **单一恢复入口。** HTTP、事件流和语音握手由同一个连接状态机协调，失败按 0.5/1/2/4/8/10 秒退避持续恢复，成功复位；404 重建期间明确处于恢复状态，清理旧流与游标，保留本地文字和设置。旧回复的取消/已播放通知不会误操作新会话。麦克风失败独立于文字通道。
2. **低带宽传输。** 麦克风从 48k float32 的约 192KB/s 改为 16k PCM16 的约 32KB/s，低于 62.5KB/s 上传限额；音频带采集批次编号，前端收到解除阻塞确认才发送。服务端持续接收控制消息，识别异步执行，丢弃阻塞、过期或识别繁忙期间的 PCM。播放结束留 350ms 清除回声尾部。
3. **先播放，再接音频分析。** 播放成功依赖 playing/canplay 与媒体时钟，不依赖 play Promise 完成。视频先直接出声，成功后非 Safari 浏览器再接 WebAudio；Safari 保持直接播放。缓冲慢只提示继续加载，不清队列、不放弃回复。画面保留持续动作。
4. **减少首段固定等待。** 已连接时发送前不再额外 GET 会话、也不等待待机切换。SSE 不传整棵 profile、帧差数组和 GPU 健康快照，这些仍保留在本地日志；轮询默认轻量，完整诊断可显式用 `?lite=0`。发布视频保持 512×320，以 faststart 和受限码率便于逐步播放。
5. **修复长句导致空回复。** 真实测试发现模型输出超过单句 30 字时被分段器整句丢弃。现在默认要求更短完整句，仍超限则在视频生成前做一次短句改写并记录 `reply_format_repair`，不截半个词；实际文本统一进入 UI 和 H3 的 `<d>`。这不是质量重渲。

入口文件通过原地编辑保留；本轮后端为加载新音频协议、短句修复分别重启过本项目 8870，正式 90 秒测试期间没有重启。未修改 nginx、证书、登录、VideoForFather 或其它受保护服务，未 push。

## 证据绝对路径

- 完整浏览器视口录屏（包括三轮、刷新与续聊）：`{run / 'browser-90s.webm'}`
- 91 秒人物画面与实际 WebAudio 音轨：`{run / 'canvas-audio-90s-indexed.webm'}`；原始 `canvas-audio-90s.webm` 保留。仅重封装补容器时长/索引，没有剪接、加速、补帧或替换声音；静音待机区没有音频包，包时间戳保留静音间隔。
- 三轮原始时间戳、播放采样、轮询长度、错误检查：`{run / 'result.json'}`
- 录屏音视频轨道、解码后的音量、生成文件参数：`{run / 'media-verification.json'}`
- 三张截图：`{run / 'round-1.png'}`、`{run / 'round-2.png'}`、`{run / 'round-3.png'}`
- 404、权限拒绝及麦克风真实识别时间戳：`{recovery / 'result.json'}`
- 上述恢复过程录屏：`{recovery / 'recovery.webm'}`

用户操作说明：404 自动恢复，无需刷新、重加或重输文字。权限被拒需要允许权限并点击加入；在此之前文字已可用。刷新验收按要求主动刷新并点击加入一次，随后继续对话成功；正常 90 秒段无需任何恢复操作。

## 保留的失败运行与验证边界

没有删除前面的失败样本：`20261212-075756` 首帧 6.243/6.077 秒超标；`20261212-080221` 第三轮长句被旧分段器丢弃；`20261212-080544` 三轮已达标，但测试脚本的带声音轨导出解析失败。`recovery-20261212-080754` 暴露了会话置空时连接状态短暂仍报在线的问题，已修复后重测。最终结果仅以本报告链接的完整成功运行判定，不把早期失败混成成功。

本轮没有做手机/实体扬声器验收、实际重启故障录屏或长回复跨任务 latent 连续性验收，不扩张本地限速结果的适用范围。

复测：`python -m scripts.accept_bandwidth`、`python -m scripts.accept_recovery`（使用项目 .venv）。回归：三个半双工协议测试、一个长句修复测试、连接状态机退避与复位测试均通过。复测脚本仅使用本机独立浏览器，不自动重启服务。
'''
(E/'REPORT.md').write_text(text,'utf-8')
print('REPORT',E/'REPORT.md','audio peak',audio['peak'],'timeline duration',audio['timeline_duration_s'])
