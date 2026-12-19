"""Build the auditable director report from real API/browser artifacts."""
import json,sys,difflib,textwrap,statistics,subprocess,cv2
from pathlib import Path
from datetime import datetime,timezone,timedelta

ROOT=Path(__file__).resolve().parents[1]
batch=ROOT/sys.argv[1];browser=ROOT/sys.argv[2];out=ROOT/'evidence/director'
read=lambda p:json.loads(p.read_text('utf-8'))
rows=read(batch/'results.json');metrics=read(batch/'measurements.json');motion=read(batch/'vertical-motion.json');b=read(browser/'result.json')
for r in rows:
 p=batch/r['case']
 (p/'director.json').write_text(json.dumps(r['direction']['output'],ensure_ascii=False,indent=2),'utf-8')
 (p/'request.json').write_text(json.dumps(r['request'],ensure_ascii=False,indent=2),'utf-8')
 quality=ROOT/'runtime'/r['session']/f'{r["segment"]["sequence"]:04}.quality.json'
 (p/'quality.json').write_bytes(quality.read_bytes())
images=[cv2.imread(str(batch/'01-red/first-frame.png'))]+[cv2.imread(str(batch/n/'frame-123.png')) for n in ('01-red','01-red-hold2','01-red-hold3')]
cv2.imwrite(str(batch/'red-hold-comparison.jpg'),cv2.hconcat(images))
cv2.imwrite(str(batch/'right-hand-comparison.jpg'),cv2.hconcat([cv2.imread(str(batch/'03-right-hand'/f'frame-{n:03}.png')) for n in (0,35,123)]))
def link(label,p):return f'[{label}]({p.resolve().as_posix()})'
def local(mark):return datetime.fromisoformat(mark['at_iso'].replace('Z','+00:00')).astimezone(timezone(timedelta(hours=8))).isoformat(timespec='milliseconds')
observed={
 '01-red':'上衣由输入图绿色变为红色；首帧已呈红色，未声称逐帧换装过程。',
 '02-turn':'身体转到侧面再回正；未声称完整旋转 360 度。',
 '03-right-hand':'解剖学右手（画面左侧）从画外抬起至头侧并保持。',
 '04-jump':'下蹲、双脚离地、落地。',
 '05-remove-hat':'双手拿住蓝帽、向上摘掉，之后保持不戴帽。',
 '06-sit':'身体下降，坐到椅子上并保持坐姿。',
 '07-close':'镜头连续推进，脸框面积增大。',
 '08-wide':'镜头连续拉远，出现全身和地面。',
 '09-face':'从半身推到面部大特写。',
 '10-spoken-jump':'含“跳一下”的同段音频和画面中，双脚明确离地；ASR 逐字匹配。',
 '11-spoken-wave':'右手左右挥动；ASR 检出了开头重复“我”，如实保留。',
 '12-spoken-stretch':'双臂上举、身体后仰、放松收回；ASR 逐字匹配。'}
main=[r for r in rows if r['case'] in observed]
assert len(main)==12 and all(r['segment'] for r in rows)
parse=[r['direction']['parse_s'] for r in main]
lines=['# 导演层验收结果表（2026-12-12）','',
 '| 验收项 | 结果 | 证据 |','|---|---|---|',
 '| 12 条动作与镜头 | 已逐条实际生成并抽帧复核；不是台词承诺 | 下方逐条 JSON、提示词差异、原片 |',
 '| 换红衣后连续 3 段 | 通过，后两段普通聊天仍重申红衣状态 | HSV 表及对比图 |',
 '| 镜头变化 ≥20% | 拉近、拉远均通过；怼脸显著放大 | 脸框逐帧数据 |',
 '| 举手、嵌入动词跳跃 | 实际举手；跳跃有双脚离地及背景补偿后垂直位移 | 抽帧与位移数据 |',
 f'| Qwen 解析 ≤0.3 秒 | 12 条中位数 {statistics.median(parse):.3f} 秒，最大 {max(parse):.3f} 秒 | 每条 case.json 中原始时序 |',
 f'| 1 Mbps 三轮首声 ≤6.5 秒 | {"通过" if b["passed"] else "未通过"}：'+ ' / '.join(f'{r["first_sound_s"]:.3f}' for r in b['rounds'])+' 秒 | 浏览器逐片音频分析器，非服务端时钟 |',
 f'| 入口、播放、状态与刷新 | 三个入口 {list(b["checks"].values())}；轮询最大 {b["poll_max_bytes"]} B；刷新续聊 {b.get("refresh_reply")} | '+link('浏览器原始结果',browser/'result.json')+' |',
 '| 无烧入字幕 | 12 条抽帧未见新加对白字幕；所有 H3 提示词保留禁止字幕约束 | 原参考图已有 BAZAAR 等背景文字，未声称无任何文字 |',
 '| 额外动作重试 | 无；每次请求仅一次渲染，QC/ASR 只记录 | attempts=1 与 quality.json |',
 '| 当前外部修改后的局域网 Qwen 配置 | 未通过：1 Mbps 三轮首声 8.427 / 8.476 / 9.393 秒 | 已适配、能出片；不沿用本机性能结论 |','',
 '测试范围：旧版匿名预设，512×320、124 帧、4 步、H3 原生音频。12 条固定 seed 43；另有两条红衣保持及一条戴帽准备。其他角色未逐一视觉验收。这里的“通过”只覆盖列出的实测样本，不保证任意生成都准确。','',
 '## 改了什么','',
 '本地 Qwen 从用户原话、最近两轮上下文、当前保持状态和本段台词生成受 JSON Schema 约束的英文画面指令，没有正则或动作词表解析。动作进入 `<Picture 1>` 描述，台词保留精确 `<d>[Chinese] …</d>`。有 camera 指令时移除固定焦距/构图/no zoom；其他时候保留固定机位约束。','',
 'held 状态按 kind 更新并逐段重申；不相关状态保留。覆盖记录 `direction_replaced`，瞬时动作到期记录 `direction_expired`，旧 revision 放弃和解析失败也写明原因。原始模型偶尔在新 hold 指令上给出 replace_state=false；服务端仍执行明确的新状态，并记录 `direction_contract_warning`，原 JSON 不被改写。','',
 '验收时导演使用同一个本地 8B Qwen。原生 `/apply-template` + `/completion` JSON Schema 避免聊天格式解析错误。当时启动配置使用 Flash Attention、Q8 KV cache 和 ngram-simple 推测解码，不加载第二个模型。显存低于 2 GiB 的 CPU 退让保护仍启用。低显存导致的早期 CPU 回退记录保留，没有为了延迟降低保护阈值。发布分辨率恢复为至少 512×320。','',
 'CPU 音轨存在检查与发布转码并行，二者都完成才发 segment；空音频仍不发布，QC/ASR 不阻塞、不重渲。首声埋点改为当前片段的独立音频分析器，避免把上一段哼唱计入新回复。','',
 '完整录屏复查还发现旧 H3 待机缓存带字幕，且换衣后的回退待机恢复了旧衣服。仅在生成待机尾帧作为输入时，明确要求移除继承的字幕；干净的预渲染首帧及语音尾帧保持简洁提示词。待机生成继续遵守 held 状态，已完成的镜头动作只保持、不再次推进。语音播放中允许预取下一段 H3 待机；它未就绪时短暂静音循环当前 H3 片段尾部 1.5 秒，保持衣服/构图，记录 held_visual_fallback。没有裁掉字幕、后期抹字或重渲质量重试。','',
 '## 十二条实际出片','',
 '| 用户原话 | 解析秒数 | 画面观察 | 全部证据 |','|---|---:|---|---|']
for r in main:
 p=batch/r['case'];d=r['direction']['output'];e=next(e for e in r['events'] if e['event']=='direction_prompt')
 delta='\n'.join(difflib.unified_diff(textwrap.wrap(e['before'],100),textwrap.wrap(e['after'],100),fromfile='without director',tofile='actual H3 request',lineterm=''))
 (p/'prompt.diff').write_text(delta,'utf-8')
 body=[f'# {r["user"]}','',observed[r['case']],'',f'解析 {r["direction"]["parse_s"]:.6f} 秒；一次渲染；seed 43。','',
  link('带声 H3 原片',p/'video.mp4')+' · '+link('抽帧',p/'contact.jpg')+' · '+link('完整事件与时间',p/'case.json'),'',
  '## 本地 Qwen 原始 JSON','','```json',json.dumps(d,ensure_ascii=False,indent=2),'```','',
  '## 最终 H3 提示词差异','','```diff',delta,'```','',
  '## 最终完整提示词','','```text',r['request']['prompt'],'```','',
  link('实际请求 JSON',p/'request.json')+' · '+link('质量和 ASR 记录',p/'quality.json')]
 (p/'case.md').write_text('\n'.join(body)+'\n','utf-8')
 lines.append(f'| {r["user"]} | {r["direction"]["parse_s"]:.3f} | {observed[r["case"]]} | '+link('JSON / diff / 视频',p/'case.md')+' |')
lines+=['','## 换衣保持与可测动作','',
 'HSV 红色占比只统计脸框下方的上衣区域：H=0–10 或 170–179，S≥100、V≥60；范围和每帧结果保存在 measurements.json。不是整幅画面的红色比例。','',
 '| 片段 | 输入上衣红色占比 | 成片逐帧中位数 | 最后一帧 |','|---|---:|---:|---:|']
for m in metrics[:3]:lines.append(f'| {m["case"]} | {m["red_input"]["ratio"]:.2%} | {m["red_output_median"]:.2%} | {m["red_output_last"]["ratio"]:.2%} |')
lines+=['',link('换衣前 + 连续三段尾帧',batch/'red-hold-comparison.jpg'),'','脸框使用 OpenCV YuNet；前 8 帧面积中位数对比最后 12 帧中位数，变化为相对变化，不是百分点。','',
 '| 镜头 | 起始脸框/画面面积 | 结尾脸框/画面面积 | 相对变化 |','|---|---:|---:|---:|']
for m in metrics:
 if m['case'] in ('07-close','08-wide','09-face'):lines.append(f'| '+link(m['case'],batch/m['case']/'face-area.jpg')+f' | {m["face_first_median"]:.3%} | {m["face_last_median"]:.3%} | {m["face_change"]:+.2%} |')
lines+=['',link('举右手：0 / 1.46 / 5.12 秒抽帧',batch/'right-hand-comparison.jpg')+'。首帧手腕在画外，无法给可信的首帧腕坐标；按要求提供明确的抽帧对比，不编造位移。','',
 '| 跳跃 | 背景补偿后的头部向上位移 | 画面高度占比 | 背景配准残差 |','|---|---:|---:|---:|']
for m in motion:lines.append('| '+link(m['case'],batch/m['case']/'jump-measure.jpg')+f' | {m["upward_displacement_px"]:.2f} px | {m["upward_fraction_of_height"]:.2%} | {m["peak"]["background_residual_px"]:.3f} px |')
lines+=['','位移方法：48–123 帧，背景 ORB + RANSAC 相似变换，排除中央人物区域后将脸框中心映射到尾帧坐标；最后 10 帧作为落地基线。该数值是画面中的头部位移，不是物理跳高；双脚离地另由抽帧直接显示。',
 link('完整颜色/脸框数据',batch/'measurements.json')+' · '+link('跳跃位移及配准数据',batch/'vertical-motion.json'),'','## 1 Mbps 浏览器三轮时间表','',
 '独立 Chromium，纯文字、不加入、不打开实体麦克风；downloadThroughput=125000、uploadThroughput=62500、latency=120。音轨为当前 video 的真实 WebAudio RMS>0.008，同时检查 muted=false 和 currentTime 增长。首声是首个可测音频信号，不冒充首个中文字的强制对齐时间；物理扬声器被静音，不影响录制音轨。','',
 '| 轮次 | 发送（北京时间） | 首帧 | 首声 | 播放结束 | 首声延迟 |','|---|---|---|---|---|---:|']
for r in b['rounds']:lines.append(f'| {r["round"]} | {local(r["send"])} | {local(r["first_frame"])} | {local(r["first_sound"])} | {local(r["end"])} | {r["first_sound_s"]:.3f}s |')
lines+=['',f'连续测试 {b["continuous_s"]:.3f} 秒；每轮 thinking → speaking → listening。错误横幅 {len(b["visible_errors"])}，pageerror {len(b["errors"])}，unhandled rejection {len(b["unhandled"])}。刷新历史保留并成功继续回复。', '',
 link('90 秒以上完整带声画面录屏',browser/'canvas-audio-90s.webm')+' · '+link('完整 UI 录屏（此文件无声音）',browser/'browser-90s.webm'),'']
for i,name in enumerate(['换衣','拉近','跳跃'],1):lines.append(link(name+'带声短录屏',browser/f'action-{i}.mp4')+' · '+link('截图',browser/f'round-{i}.png'))
lines+=['','短录屏从同一份实时 canvas+WebAudio 录屏按浏览器 mark 裁取，音画一起裁切，没有替换音轨或跳过生成片段开头。原始长录屏完整保留。','',
 '## 未通过记录与边界','',
 '早期版本曾出现 CPU 回退、Schema 格式失败和首声超过门槛；所有文件留在 evidence/director/ 与 evidence/acceptance/director-browser-*。其中 102646 三轮旧总通道埋点为 5.878 / 6.194 / 6.593 秒，不能当成严格逐片首声通过证据；103217 虽然延迟通过，但完整录屏中旧字幕被继承，不能算整体通过。104121 实验把“移除继承字幕”用于所有输入，红衣片又生成了字幕，因此撤回这个全局改法，只保留在生成待机尾帧路径。没有把该失败批次说成通过。','',
 '本报告保留的 103019 动作批次（15 段）和 103843 浏览器三段分别覆盖两种首帧来源。scripts/test_director_evidence.py 已确认这 18 段实际 H3 提示词与最终代码装配结果逐字一致；报告未拿改动前不同提示词的画面冒充最终行为。模型随机输出仍可能出现字幕，本次通过不等于任意台词/seed 的成功率保证。第三轮首声距 6.5 秒门槛仅约 5 毫秒，没有稳定余量。','',
 'H3 原生音频不保证每字必然正确。当前 15 个生成片段（含准备/保持）严格 ASR 匹配情况：','']
for r in rows:
 q=read(batch/r['case']/'quality.json')[0]['asr']
 lines.append(f'- {r["case"]}：exact={q.get("exact")}；期望“{q.get("expected")}”；识别“{q.get("recognized")}”。')
lines+=['','这些不匹配保留为记录，未触发自动重渲；部分为同音字，部分为重复音节，不能一律认定 ASR 错误。未做逐词动作时间强制对齐；嵌入动词验收是同一 5.17 秒片段内语音与实际动作。任意人物/任意 seed 的成功率、手机实机、冷启动不在本次验收范围。','',
 '测量工具来源：[OpenCV YuNet](https://github.com/opencv/opencv_zoo/blob/main/models/face_detection_yunet/README.md)。下载来源及哈希位于 tools/vision/source.json。','',
 '验收运行命令为 `powershell -NoProfile -File D:\\GITHUB\\H3LiveChat\\scripts\\start.ps1`，页面 http://127.0.0.1:8870 。本轮仅按需重启本项目 web/LLM，复用 Tela；未改 VideoForFather、受保护端口、nginx、证书或登录，未 push。', '',
 '## 当前运行配置变更待确认','',
 '10:43:18 启动脚本被外部同时修改，改用局域网 Qwen 192.0.2.10:8081，原本机 LLM 已停止。随后 server.py 也被同步调整以支持该配置。外部修改已保留，没有擅自恢复。导演层另补上标准 Chat Completions + JSON Schema 路径，实际一次请求已出片：导演解析 2.129 秒（encode 1.416 秒、生成 0.686 秒），服务端首段 7.884 秒；'+link('原始记录',out/'lan-smoke.json')+'。该配置未达到 0.3 秒解析目标，不能沿用本机 Qwen 的性能数字。', '',
 '显存保护识别 external 模式，不会因旧的本机 owner 文件误启动 CPU 回退。16 个契约/兼容/证据回放测试通过，播放器 revision 回归通过。']
lan=ROOT/'evidence/acceptance/director-browser-20261212-105055/B'
if (lan/'result.json').exists():
 l=read(lan/'result.json')
 events=[json.loads(x) for x in (ROOT/'runtime'/l['session']/'events.jsonl').read_text('utf-8').splitlines()]
 ds=[e for e in events if e['event']=='direction']
 lines+=['','同样的独立 Chromium、同样的 1 Mbps / 120 ms、同样三句话，再跑当前局域网配置：','',
 '| 轮次 | 首帧 | 首声 | 导演解析 | 其中提示词编码 | Tela HTTP |','|---|---:|---:|---:|---:|---:|']
 for i,r in enumerate(l['rounds']):
  tela=next(s['duration_s'] for s in l['segments'][i]['profile']['spans'] if s['stage']=='tela_http_total')
  lines.append(f'| {i+1} | {r["first_frame_s"]:.3f}s | {r["first_sound_s"]:.3f}s | {ds[i]["parse_s"]:.3f}s | {ds[i]["timings"]["prompt_ms"]/1000:.3f}s | {tela:.3f}s |')
 lines+=['','三轮 cache_n 都是 0。画面/音频/状态流转/刷新正常，错误横幅为零，但三轮首声均超过 6.5 秒，验收结果为失败。未把 LAN 失败录像换成本机成功录像。',
  link('局域网完整带声录屏',lan/'canvas-audio-90s.webm')+' · '+link('局域网原始时间与结果',lan/'result.json'),'','当前未完成：局域网配置下的 ≤0.3 秒导演解析、≤6.5 秒首声，以及该新模型的完整 12 条视觉回归。需要确定保留新局域网配置继续优化，还是恢复已通过本轮样本的本机配置；没有未经确认回滚同时发生的配置修改。']
(out/'REPORT.md').write_text('\n'.join(lines)+'\n','utf-8')
print(out/'REPORT.md')
