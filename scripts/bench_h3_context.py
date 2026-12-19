"""Seven short renders against an already running isolated 18769. Pass a NEW output directory."""
import asyncio, json, time, os, sys
from pathlib import Path
import cv2
import shutil
import tempfile

root=Path(__file__).resolve().parents[1]
output=Path(sys.argv[1]).resolve()
output.mkdir(parents=True,exist_ok=False)
session=tempfile.TemporaryDirectory()
sandbox=Path(session.name)
shutil.copytree(root/'releases/director-20261213-live/app',sandbox/'app')
import subprocess
subprocess.run(['git','apply','--no-index',root/'patches/context-18769-web.patch'],cwd=sandbox,check=True)
sys.path.insert(0,str(sandbox))
from app import media, handoff, native_asr, timeline
here=sandbox/'runtime'
here.mkdir()
fixture=root/'releases/director-20261213-live/runtime/3d1cacbf389f'
base=json.loads((fixture/'0001.attempt0.h3.request.json').read_text('utf8'))
os.environ['H3_SUBTITLE_REPAIR']='0'
async def one(label,kind,parent,idx):
    anchor=fixture/'0001.tail.png' if parent=='fixture' else here/(parent+'.tail.png')
    if parent=='fixture':
        shutil.copy(anchor,here/'initial.png')
        anchor=here/'initial.png'
    elif kind=='video' and parent=='root':
        anchor=here/'video-root.tail.png'
    out=here/(label+'.raw.mp4')
    dest=here/(label+'.mp4')
    png=here/(label+'.tail.png')
    t=time.perf_counter()
    text=['今天的风很舒服，你也感受到了吗？','我们一起去看看那边的花吧。','好呀，明天我们再来这里散步。'][idx]
    p=dict(base,seed=20261221+idx,frames=100,steps=3,refs=[str(anchor)],first_frame=str(anchor))
    p['prompt']=base['prompt'].split('<d>')[0].replace('One person.', 'The person in <Picture 1>.')+'<d>[Chinese] '+text+'</d>'
    if kind!='off': handoff.condition(p,anchor,kind)
    result=await media.render('http://127.0.0.1:18769',p,out)
    render=time.perf_counter()-t
    cap=cv2.VideoCapture(str(out));cap.set(1,cap.get(7)-1)
    ok,a=cap.read();cap.release();assert ok and cv2.imwrite(str(png),a)
    if kind!='off':handoff.save(png,kind,out,result,p['size'])
    await asyncio.gather(native_asr.read_audio(out),asyncio.to_thread(media.publish_video,out,dest,100))
    ready=time.perf_counter()-t
    audio=await native_asr.read_audio(dest)
    row=dict(label=label,parent=parent,request=p,render=render,ready=ready,onset=audio['audio_onset_s'],job=result['job'])
    (here/(label+'.json')).write_text(json.dumps(row,ensure_ascii=False,indent=2),'utf8')
    print(label,render,ready,audio['audio_onset_s'],flush=True)
async def main():
    await one('root','latent','fixture',0)
    video_anchor=here/'video-root.tail.png'
    shutil.copy(here/'root.tail.png',video_anchor)
    handoff.save(video_anchor,'video',here/'root.raw.mp4',{},'320x512')
    for label in ['p1','l1','v1','v2','l2','p2']:
        await one(label,dict(p='off',l='latent',v='video')[label[0]],
                  'root' if label[-1]=='1' else label[:-1]+'1',int(label[-1]))
    timeline.flush()
    shutil.copytree(here,output,dirs_exist_ok=True)
    shutil.copytree(sandbox/'handoff-cache',output,dirs_exist_ok=True)

asyncio.run(main())
