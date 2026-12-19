"""Build a file:// review page with chapter seeks into the original v2 recordings."""
import argparse
import json
from pathlib import Path

from voice_promo import DOC, read, sync
from voice_framing import clean_players

HTML = """<!doctype html>
<html lang="en-US"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>H3 Live Chat · Voice review</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#08121c;color:#eef6ff;font:16px/1.6 "Segoe UI",sans-serif}
main{max-width:1250px;margin:auto;padding:2vw}header,.nav{display:flex;align-items:center;gap:18px;flex-wrap:wrap}
h1{margin:0;font-size:1.65rem}h2{font-size:1.28rem;line-height:1.4;margin:12px 0}
small,footer{color:#acc0cf}a,.pass{color:#73f4d2;text-decoration:none}.fail{color:#ff997d}
section{display:grid;grid-template-columns:minmax(0,1.5fr) minmax(330px,1fr);gap:26px;margin-top:20px}
video{display:block;margin:auto;width:min(100%,calc(73vh * var(--ratio,1)));height:auto;border-radius:12px;background:#091622}
#stage{background:linear-gradient(130deg,#0d2630,#111b2a);border-radius:14px}
#stage.wide{background:transparent}
#pip[hidden]{display:none}
button:disabled{opacity:.48}#mode{font-size:.92rem;color:#73f4d2;margin-bottom:8px}
button{border:1px solid #244154;background:#112332;color:inherit;padding:10px 16px;font:inherit;cursor:pointer;border-radius:10px}
button:hover,button.active{background:#175355;border-color:#61dbc3}
nav{display:grid;gap:7px;max-height:78vh;overflow:auto;padding-right:6px}
nav button{text-align:left;display:flex;gap:12px;align-items:center;font-size:.93rem}
nav button span:first-child{font:600 .77rem monospace;min-width:35px}
.nav{margin:10px 0;gap:12px}.nav a{font-size:.92rem}p{margin:8px 0}audio{width:100%;height:42px;margin-top:8px}
footer{margin:22px 0;font-size:.9rem}
@media(max-width:800px){section{grid-template-columns:1fr}main{padding:16px}nav{max-height:none}video{width:min(100%,calc(64vh * var(--ratio,1)))}}
</style>
<main>
<header><h1>H3 Live Chat · Voice review</h1><small id="summary"></small><a href="report.md">Live report</a></header>
<section><div>
<div id="mode"></div><div id="stage"><video id="recording" playsinline controls preload="auto"></video></div>
<div class="nav"><button id="play">Play close-up</button><button id="pip">Picture in picture</button><button id="voice">Full UI from mic on</button><button id="frame">UI at first frame</button>
<a id="native" hidden>Original reply</a><a id="story" hidden href="story.mp4">Full portrait story</a><a id="shot">Screenshot</a><a id="log">Events</a><a id="full">Full recording</a></div>
<h2 id="name"></h2><small>Spoken request</small><audio id="command" controls></audio>
<p id="visual" class="fail"></p><a href="screens/continuity.jpg" id="strip" hidden>Bench sequence · timestamped frames</a><p id="result"></p><p id="info"></p><small id="metrics"></small>
</div><nav id="list"></nav></section>
<footer>Portrait chapters include the microphone input and clip audio. Original replies keep their own sound. Full UI recordings are silent. The audio player holds the original microphone request. The live report also covers settings and hang-up checks.</footer>
</main>
<script>
const report=DATA;
const el=id=>document.getElementById(id),v=el('recording'),a=el('command');
let current,end;
v.onloadedmetadata=()=>{
 const ratio=v.videoWidth/v.videoHeight;
 v.style.setProperty('--ratio',ratio);
 el('stage').classList.toggle('wide',ratio>1);
};
function seek(point,play,focus=false){
 v.pause();a.pause();
 const src=focus?current.focus:current.path;
 if(v.getAttribute('src')!==src)v.src=src;
 v.currentTime=Math.max(0,point);end=focus?current.closeEnd:current.end;
 el('mode').textContent=focus?(current.closeEnd?'Portrait · microphone input and clip audio':current.control?'Playback control · microphone view':'Close-up · original generated audio'):'Full UI · silent screen recording';
 el('pip').disabled=!focus;
 if(play)v.play().catch(()=>{});
}
el('pip').hidden=!document.pictureInPictureEnabled;
el('pip').onclick=async()=>{
 try{
  if(document.pictureInPictureElement===v)await document.exitPictureInPicture();
  else await v.requestPictureInPicture();
 }catch(e){el('mode').textContent='Picture in picture is unavailable in this browser.'}
};
v.ontimeupdate=()=>{if(end && v.currentTime>=end){end=null;v.pause()}};
function choose(i){
 const r=report.rows[i];current=r;
 el('name').textContent=r.say;
 el('result').textContent='Heard · '+r.heard;
 el('info').textContent='Expected · '+r.expect;
 el('metrics').textContent=r.metrics;
 el('visual').textContent=r.review ? r.review.result+' · '+r.review.note : '';
 el('strip').hidden=!r.review;
 a.src=r.audio;el('shot').href='screens/'+r.id+'.jpg';el('log').href='logs/'+r.id+'.json';el('full').href=r.path;
 el('native').hidden=!r.native;el('native').href=r.native||'';
 el('story').hidden=!r.closeEnd;
 el('play').disabled=!r.focus;el('play').onclick=()=>seek(r.closeAt||0,true,true);
 el('voice').onclick=()=>seek(r.start,true);el('frame').disabled=r.control;
 el('frame').onclick=()=>seek(r.first,true);
 [...el('list').children].forEach((b,j)=>b.classList.toggle('active',i===j));
 if(r.focus)seek(r.preview||.4,false,true);else seek(r.first+.4,false);
}
el('summary').textContent=report.title;
report.rows.forEach((r,i)=>{
 const b=document.createElement('button'),status=document.createElement('span'),text=document.createElement('span');
 status.className=r.ok && !r.review?'pass':'fail';status.textContent=r.review?'REVIEW':r.ok?'PASS':'FAIL';
 text.textContent=r.say;b.append(status,text);b.onclick=()=>choose(i);el('list').append(b);
});
choose(Math.max(0,report.rows.findIndex(r=>!r.ok)));
</script></html>"""


def bench_sequence(folder, rows):
    """Show uncut action context before and after the next voice request."""
    import cv2
    import numpy as np
    by_id = {r['id']:r for r in rows}
    if not all(k in by_id and by_id[k]['ok'] for k in ('sit','stand')):
        return
    a,b = by_id['sit'],by_id['stand']
    times = np.linspace(a['first'], min(b['first']+3,b['end']), 12)
    cap = cv2.VideoCapture(str(folder/a['path']))
    frames = []
    try:
        for t in times:
            cap.set(cv2.CAP_PROP_POS_MSEC,t*1000)
            ok,img=cap.read()
            if not ok:
                raise ValueError(f'Missing recording at {t:.2f} s')
            card=np.full((300,570,3),(30,24,10),dtype=np.uint8)
            card[36:]=cv2.resize(img,(570,264),interpolation=cv2.INTER_AREA)
            stage='Sit' if t<b['start'] else ('Stand request' if t<b['first'] else 'Stand response')
            cv2.putText(card,f'{int(t//60):02}:{t%60:04.1f}   /   {stage}',(12,25),
                        cv2.FONT_HERSHEY_SIMPLEX,.62,(210,245,110),1,cv2.LINE_AA)
            frames.append(card)
    finally:
        cap.release()
    sheet=np.vstack([np.hstack(frames[i:i+3]) for i in range(0,12,3)])
    if not cv2.imwrite(str(folder/'screens/continuity.jpg'),sheet):
        raise OSError('Cannot save bench sequence')


def build(folder, report_name):
    report=read(folder/report_name)
    sync_file=folder/'sync.json'
    offsets=read(sync_file) if sync_file.exists() else sync(folder, report['cases'])
    clean_players(folder,report)
    chapters={}
    if ((folder/'story.mp4').is_file() and (folder/'media.json').is_file()
            and read(folder/'media.json')['pixels']==[720,1280]):
        for shot in read(folder/'edit.json'):
            if shot['kind'] in ('request','response','alternate'):
                chapters.setdefault(shot['key'],[]).append(shot)
    rows=[]
    for r in report['cases']:
        if not r.get('audio') or r['group'] not in offsets:
            continue
        delta=offsets[r['group']]['offset']
        t=r['start_ms']/1000
        first=r.get('first_at_ms',r['start_ms'])/1000
        metrics=f"{r['seconds']} s · First frame {r.get('first_ms','—')} ms · "+(r.get('detail') or r.get('actual',''))
        if not r['pass']:
            metrics+=' · '+(r.get('error') or ', '.join(r.get('failed',[])))
        focus='focus/'+r['id']+'.mp4'
        rows.append(dict(id=r['id'],focus=focus if (folder/focus).exists() else None,control='first_at_ms' not in r,ok=r['pass'],path='raw/'+r['group']+'.webm',audio=r['audio'],
                         review=report.get('visual_review',{}).get(r['id']),
                         start=delta+t,first=delta+first,end=delta+r.get('end_ms',(t+r['seconds'])*1000)/1000,
                         say=r['say'],heard=r.get('heard','—'),expect=r['expect'],metrics=metrics))
        chapter=chapters.get(r['id'])
        if chapter:
            last=chapter[-1]
            rows[-1].update(native=rows[-1]['focus'],focus='story.mp4',closeAt=chapter[0]['at'],
                            closeEnd=last['at']+last['length'],preview=chapter[1]['at']+.4)
    if not rows:
        raise ValueError('No captured voice cases to review')
    bench_sequence(folder,rows)
    title=('Rechecked' if report.get('rechecked') else 'Live run')+f" · Automated voice tests {sum(r['ok'] for r in rows)} / {len(rows)}"
    data=json.dumps(dict(title=title,rows=rows),ensure_ascii=False).replace('<',r'\u003c')
    (folder/'review.html').write_text(HTML.replace('=DATA;','='+data+';'),'utf8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path,nargs='?',default=DOC)
    parser.add_argument('--rechecked',action='store_true')
    opt=parser.parse_args()
    build(opt.folder,'recheck.json' if opt.rechecked else 'report.json')
