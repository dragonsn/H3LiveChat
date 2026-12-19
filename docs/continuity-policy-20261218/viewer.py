"""Generate a portable viewer from the published lab files, verifying hashes before embedding."""
from pathlib import Path
from base64 import b64encode
from hashlib import sha256
import sys, json
d=Path(__file__).resolve().parent
src=Path(sys.argv[1])
jobs=json.loads((d/'jobs.json').read_bytes())
mae=json.loads((d/'metrics.json').read_bytes())
groups=[('起立','riseOld','follow0'),('坐下','downOld0','down0'),('换装','outfitOld','outfitBridge'),
        ('水粉画','styleOld','styleBridge'),('夕阳','lightOld','lightBridge'),('机器人','morphOld','morphBridge')]
data=[]
def clip(key):
    raw=(src/(key+'.mp4')).read_bytes()
    assert sha256(raw).hexdigest()==jobs[key]['mp4_sha']
    return dict(key=key,mae=mae.get(key,{}).get('first'),src='data:video/mp4;base64,'+b64encode(raw).decode())
for i,(title,a,b) in enumerate(groups):
    assert jobs[a]['source']==jobs[b]['source'] and jobs[a]['seed']==jobs[b]['seed']
    data.append(dict(title=title,phase='第一阶段 · 已部署' if i<2 else '过渡实验 · 未上线',seed=jobs[a]['seed'],
                     clips=[clip(k) for k in (jobs[a]['source'],a,b)]))
html="""<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>同一镜头的两种接法</title>
<style>
*{box-sizing:border-box}body{margin:4vw auto;padding:0 3vw;max-width:1380px;background:#10171b;color:#e8eeee;font:16px/1.6 system-ui,sans-serif}
h1{font-size:clamp(24px,3vw,42px);margin:0}small,p{color:#b7c7ce}nav{display:flex;flex-wrap:wrap;gap:6px;margin:16px 0}
button{background:#22313b;color:white;border:1px solid #415161;font:inherit;border-radius:6px;padding:7px 13px;cursor:pointer}
[aria-pressed=true],#play{color:#042e28;background:#7fddc2;border-color:#7fddc2}
main{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin:20px 0}article{min-width:0}
video{width:100%;display:block;aspect-ratio:1;background:#1a2227;border-radius:7px;margin:9px 0}
@media(max-width:650px){main{grid-template-columns:repeat(2,1fr);gap:10px}article:first-child{grid-column:1/-1;width:48%;margin:auto}body{font-size:14px}}
</style>
<h1>同一镜头的两种接法</h1>
<p>原创角色 · 已发布的原始片段 · 416 × 416 · 24 fps</p>
<nav></nav><strong id="mode"></strong>
<main></main>
<button id="play">从头并排播放</button> <button id="pause">暂停</button>
<p>左侧参考停在上段末帧。两种接法各自从首帧开始，数字是上段末帧与该首帧的全图平均绝对差，范围 0–1。请同时观察动作是否完成和布景是否保留。换装、画风、灯光与机器人使用了额外的过渡提示。</p>
<script>
const rows=DATA,nav=document.querySelector('nav'),main=document.querySelector('main');
rows.forEach((row,i)=>{const btn=document.createElement('button');btn.textContent=row.title;btn.onclick=()=>select(i);nav.append(btn)});
function select(i){
 const row=rows[i];[...nav.children].forEach((btn,j)=>btn.setAttribute('aria-pressed',j===i));
 document.querySelector('#mode').textContent=row.phase+'　种子 '+row.seed;
 main.replaceChildren();
 row.clips.forEach((c,k)=>{
 const card=document.createElement('article'),v=document.createElement('video'),label=document.createElement('small');
 card.append(['上一段末帧','旧版重新生成',i<2?'第一阶段接续':'实验接续'][k]);
 v.playsInline=v.controls=v.muted=true;v.preload='auto';
 if(!k)v.onloadedmetadata=()=>{v.currentTime=Math.max(0,v.duration-.04)};
 v.src=c.src;label.textContent=c.key+(k?' · 帧差 '+c.mae.toFixed(5):'');
 card.append(v,label);main.append(card)});
}
document.querySelector('#play').onclick=()=>[...main.querySelectorAll('video')].slice(1).forEach(v=>{v.currentTime=0;v.play()});
document.querySelector('#pause').onclick=()=>main.querySelectorAll('video').forEach(v=>v.pause());
select(0);
</script></html>"""
(d/'samples.html').write_text(html.replace('rows=DATA','rows='+json.dumps(data,ensure_ascii=False,indent=1)),encoding='utf8')
