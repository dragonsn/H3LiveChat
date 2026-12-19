import html,json,random
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'evidence/unified-contract/09-final-actions'
rows=json.loads((BASE/'results.json').read_text('utf-8'))
# Human observations were made from the saved source frames, not inferred from prompts.
OBS={
 '01-red':('部分完成','上衣出现红色，但胸前仍保留绿色；不计入完整换衣通过数。'),
 '02-turn':('通过','0 秒正面，1.46 秒侧背，2.21–5.12 秒背面；转身可见。'),
 '03-right-hand':('通过','1.46 秒开始抬起，2.21 秒右手举到头侧并保持；人物右侧即画面左侧。'),
 '04-jump':('证据不足','身体和画面有垂直变化，但镜头同时拉远；现有抽帧不足以独立证明双脚离地。'),
 '05-remove-hat':('通过','0 秒戴帽，0.71 秒手接触帽顶，1.46 秒帽子离开头部，2.21 秒后无帽。'),
 '06-sit':('通过','1.46 秒开始屈膝下降，2.96 秒后落座椅面，双手置于腿上。'),
 '07-close':('通过','人脸在画面中变大；台词不再声称人物移动。'),
 '08-wide':('画面通过、语义不通过','镜头真实拉远；但台词仍说“我稍微退后”，与仅移动镜头的指令不一致。'),
 '09-face':('通过','半身逐渐变为额头到下巴的脸部特写，台词描述镜头拉近。'),
 '10-spoken-jump':('证据不足','台词与 JSON 都包含跳跃，画面也有起伏；但抽帧不能把离地与镜头移动可靠分开，不计通过。'),
 '11-spoken-wave':('通过','右手抬起并多次左右摆动，同一段台词提到挥手。'),
 '12-spoken-stretch':('通过','双臂从两侧抬过头顶、后伸，随后放下；与台词中的伸懒腰一致。')}

def main():
 cards=[];structured=[];md=['# 单次调用：12 条动作证据','',
 '严格计数：8/12 台词与画面动作明确一致；1 条换衣部分完成，1 条镜头画面成功但台词矛盾，2 条跳跃证据不足。每个请求只渲染一次。','',
 '| 用例 | 用户原话 | 结果 | 画面证据 |','|---|---|---|---|']
 for r in rows:
  name=r['case']
  if name not in OBS:continue
  status,note=OBS[name];e=next(x for x in r['events'] if x['event']=='direction_prompt')
  item={'case':name,'user':r['user'],'status':status,'observation':note,'output':r['joint']['output'],
        'prompt_before':e['before'],'prompt_after':e['after'],'model_timing':r['joint']['calls'],
        'video':str((BASE/name/'video.mp4').resolve()),'contact':str((BASE/name/'contact.jpg').resolve())}
  structured.append(item)
  md.append(f"| {name} | {r['user']} | {status} | {note} [抽帧]({name}/contact.jpg) · [带声音视频]({name}/video.mp4) |")
  esc=html.escape
  cards.append(f'''<article><h2>{esc(name)} · {esc(status)}</h2><p>用户：{esc(r['user'])}</p>
<p>台词：{esc(r['segment']['text'])}</p><p>{esc(note)}</p><video controls preload="none" src="{name}/video.mp4"></video>
<p><a href="{name}/contact.jpg"><img src="{name}/contact.jpg"></a></p>
<details><summary>同一次调用 JSON 与完整 prompt 差异</summary><pre>{esc(json.dumps(r['joint']['output'],ensure_ascii=False,indent=2))}</pre>
<h3>加入指令前</h3><pre>{esc(e['before'])}</pre><h3>实际提交 Tela</h3><pre>{esc(e['after'])}</pre></details></article>''')
 (BASE/'gallery.html').write_text('<!doctype html><meta charset="utf-8"><title>单次调用动作证据</title><style>body{max-width:1100px;margin:32px auto;font:16px system-ui;background:#eef1ef;color:#13231c}article{padding:20px;background:white;margin:20px 0}img{width:100%}video{width:512px;max-width:100%}pre{white-space:pre-wrap;overflow-wrap:anywhere}</style><h1>12 条动作实测</h1><p>同一次模型调用产出台词与动作。失败也保留；没有视频重渲。仅本地文件。</p>'+''.join(cards),'utf-8')
 (BASE/'action-evidence.json').write_text(json.dumps(structured,ensure_ascii=False,indent=2),'utf-8')
 (BASE/'ACTIONS.md').write_text('\n'.join(md)+'\n','utf-8')
 selected=random.Random(20261212).sample(list(OBS),5);checks=[]
 for name in selected:
  r=next(x for x in rows if x['case']==name);q=json.loads((ROOT/'runtime'/r['session']/f"{r['segment']['sequence']:04}.quality.json").read_text('utf-8'))[0]
  checks.append({'case':name,'speech':r['segment']['text'],'visual_matches':OBS[name][0]=='通过',
    'observation':OBS[name][1],'asr_exact':q['asr'].get('exact'),'asr_recognized':q['asr'].get('recognized')})
 (BASE/'random-consistency-review.json').write_text(json.dumps({'seed':20261212,'checks':checks},ensure_ascii=False,indent=2),'utf-8')
 print('12 cases; 8 strict visual+semantic passes; random sample',selected)

if __name__=='__main__':main()
