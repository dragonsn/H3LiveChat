"""Controlled, offline H3 shot pairs. Arguments: disposable release, unused output name, suite.
A separate renderer owns port 18786. No generation requests are sent to 8870.
"""
import asyncio
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import urllib.request

ROOT=Path(__file__).resolve().parents[2]
live=ROOT/'releases/latent-20261214-live'
lab=Path(sys.argv[1]).resolve()
assert lab!=live and live not in lab.parents and not (lab/'Start-Web.ps1').exists()
name=sys.argv[2]
assert name.isalnum()
folder=lab/'runtime'/name
suite=sys.argv[3]
port=18786
os.environ.update(H3_HANDOFF='latent', H3_SPLIT_HISTORY='1', H3_PREFIX_REFRESH='pulse',
    H3_HANDOFF_TELA=str(live/'bin/tela-live7-split.exe'), H3_BINARY_CANVAS='1', H3_CPU_PARTITION='0',
    H3_TELA_URL=f'http://127.0.0.1:{port}', H3_SUBTITLE_REPAIR='0',H3_PIPELINE_TIMELINE=str(lab/'runtime/lab.jsonl'))
sys.path.insert(0,str(lab))
from app import engine,media,latent,director,handoff,idle,postprocess,timeline
engine.PORT=port
cfg=engine.load()
engine.activate(cfg)
assert engine.size()=='416x416' and cfg['steps']==4

actor=director.guest_profile(dict(name='Miro Vale',identity='Miro Vale, a fictional middle-aged male instructor',
    visual='A tall adult man with curly silver hair, short gray beard and brown eyes',persona='Art teacher'))
bot=director.guest_profile(dict(name='Brasswing',identity='Brasswing, an original humanoid robot',
    visual='A brass robot with a smooth oval copper head, cyan round eyes and articulated bronze limbs',persona='Instructor'))
base=dict(scene='A classroom with a large green chalkboard, a single wooden chair in the center and windows to the left.',
          identity=director.cast_identity(actor),style='Photorealistic live action.',
          outfit='A bright red cardigan, white shirt, navy trousers and black shoes.',lighting='Soft daylight.')
sit='Seated upright on the wooden chair, feet on the floor.'
stand='Standing upright in front of the wooden chair.'
decisions={}
def shot(before,action='',edits=None,camera=''):
    item=dict(changes=[dict(field=k,value=v) for k,v in (edits or {}).items()],action=action,action_name='',
              reset=False,conflicts_active=False,action_mode='once' if action else 'keep',camera=camera)
    return dict(director.plan(before,item),language='zh')

def quiet():
    with urllib.request.urlopen('http://127.0.0.1:8870/api/health',timeout=6) as r:
        h=json.load(r)
        return h.get('active_sessions')==0 and h['tela'].get('sleeping') is True

async def make(key,src,decision,seed,words,method='policy',cue='',cast=actor):
    tail=folder/(key+'.tail.png')
    parent=folder/(src+'.tail.png') if src else None
    out=folder/(key+'.mp4')
    raw=folder/(key+'.raw.mp4')
    if method=='policy':
        method='cut' if decision['changed'] or not parent or cast is not actor else 'continue'
    anchor=parent if method in ('continue','bridge') else None
    p=latent.request([words],anchor,seed=seed,directions=[decision],character=cast)
    if not director.motion(decision) and not decision['changed'] and not decision['camera']:
        p['frames']=latent.head_frames()
    if method=='layout':
        p['refs']=[str(parent)]
        cue='Preserve the framing, floor line and subject placement of <Picture 1>. '+cue
    if cue:p['prompt']=cue+' '+p['prompt']
    if not p.get('refs'):p.pop('refs',None)
    latent.validate(p,[words],['zh'])
    handoff.condition(p,anchor,'latent')
    started=time.monotonic()
    res=await media.render(os.environ['H3_TELA_URL'],p,raw,session_id='policy-lab')
    frames,skip=handoff.publication(p)
    await asyncio.to_thread(media.publish_video,raw,out,frames if skip or frames==100 else None,skip=skip,post=postprocess.paths(p,tail),crf=p['crf'])
    await asyncio.to_thread(idle.tail,raw,tail)
    handoff.save(tail,'latent',raw,res,p['size'])
    row=dict(source=src,method=method,job=res['job']['id'],seed=seed,prompt_sha=hashlib.sha256(p['prompt'].encode()).hexdigest(),
             size=p['size'],steps=p['steps'],parent_sha=p.get('_digest'),refs=bool(p.get('refs')),skip=skip,
             frames=frames,render_publish_s=round(time.monotonic()-started,3),mp4_sha=hashlib.sha256(out.read_bytes()).hexdigest())
    decisions[key]=row
    (folder/'jobs.json').write_text(json.dumps(decisions,indent=2))
    print(key,method,row['job'],row['render_publish_s'],flush=True)

async def run():
    initial=shot(base,edits=dict(pose=sit),camera='Locked wide shot at eye level. The whole body and chair stay in frame, with space above to stand up.')
    rise=shot(initial['fields'],'He pushes off the wooden chair, straightens his knees and stands fully upright, staying in place.',dict(pose=stand))
    lower=shot(rise['fields'],'He bends both knees, lowers his hips onto the chair and remains seated.',dict(pose=sit))
    if suite=='core':
        folder.mkdir()
        await make('seated',None,initial,412800,'好的，我坐着。')
        await make('riseOld','seated',rise,412801,'好，我站起来。','cut')
        await make('rise','seated',rise,412801,'好，我站起来。')
        await make('sitOld','rise',lower,412802,'我坐下了。','cut')
        await make('sit','rise',lower,412802,'我坐下了。')
        await make('talk','sit',shot(lower['fields']),412803,'今天我们来聊聊色彩。')
        await make('skill','talk',shot(lower['fields'],'He raises his right hand and casts a glowing orange ring of light above his palm.'),412804,'看我的手。')
        await make('place','skill',shot(lower['fields'],edits=dict(scene='A vast sunny orchard with rows of flowering peach trees.',pose=stand)),412805,'这里是果园。')
        return
    assert suite in ('edits','framing','follow','rig','final')
    decisions.update(json.loads((folder/'jobs.json').read_bytes()))
    if suite=='final':
        for i in range(3):
            src='follow'+str(i)
            assert director.pose_framing(rise)==director.pose_framing(lower) and director.pose_framing(rise)
            original=json.loads((folder/(src+'.raw.submitted.json')).read_bytes())['prompt']
            pure=json.loads((folder/(('rise'+str(i) if i else 'rise')+'.raw.submitted.json')).read_bytes())['prompt']
            assert original==director.pose_framing(rise)+pure
            await make('downOld'+str(i),src,lower,412802+i*10,'我坐下了。','cut')
            for key,dec,seed,words in [('down',lower,412802,'我坐下了。'),('up',rise,412803,'好，我站起来。'),('end',lower,412804,'我坐下了。')]:
                dst=key+str(i)
                await make(dst,src,dec,seed+i*10,words,cue=director.pose_framing(dec).strip())
                src=dst
        return
    if suite=='rig':
        for key,cue in [
                ('track','The camera smoothly pulls back and tilts up, following his face as he rises. Wide shot, his full head visible.'),
                ('wide','Smooth dolly out to a wide shot, framing the entire person from head to toe with generous headroom.'),
                ('follow','The camera tracks the face in a smooth vertical tilt. Keep the eyes in the upper third of the frame.')]:
            for i in range(3):
                await make(key+str(i),'seated',rise,412801+i*10,'好，我站起来。',cue=cue)

    if suite=='framing':
        for i in range(3):
            seed=412801+i*10
            if i:
                await make('riseOld'+str(i),'seated',rise,seed,'好，我站起来。','cut')
                await make('rise'+str(i),'seated',rise,seed,'好，我站起来。')
            await make('frame'+str(i),'seated',rise,seed,'好，我站起来。',cue='Maintain the same set and smoothly follow the movement to keep the entire head in frame.')
        return
    fields=initial['fields']
    edits=[
        ('outfit',shot(fields,edits=dict(outfit='A cobalt blue zippered jacket over a white shirt, navy trousers and black shoes.')),
         '好的，换上蓝夹克。','He pulls the jacket across his shoulders and zips it up. The cloth turns entirely cobalt blue. Hold the new blue jacket for the final two seconds.',actor),
        ('style',shot(fields,edits=dict(style='Hand-painted gouache illustration, flat shapes, ink outlines and paper texture.')),
         '换成水粉画吧。','A wash of pigment sweeps over the room and teacher, leaving a fully hand-painted gouache illustration with ink outlines.',actor),
        ('light',shot(fields,edits=dict(lighting='Deep amber sunset from the windows. Long warm shadows.')),
         '太阳要下山了。','The light shifts gradually to rich amber sunset across the whole classroom.',actor),
        ('morph',shot(director.recast_fields(fields,bot),edits=dict(outfit='',pose=sit)),
         '变身完成。','A single seated figure transforms in place. A bright wave of cyan sparks from head to toe reveals polished brass plates instead of skin, a smooth metal head and two cyan eyes. Hold the complete robot at the end.',bot)]
    for i,(label,plan,words,cue,cast) in enumerate(edits):
        if suite in ('follow','rig','final'):
            follow=shot(plan['fields'])
            await make(label+'Next',label+'Bridge',follow,412860+i,'你看，现在怎么样？',cast=cast,method='continue')
            await make(label+'Later',label+'Next',follow,412870+i,'我们接着说吧。',cast=cast,method='continue')
            continue
        await make(label+'Old','seated',plan,412810+i,words,'cut',cast=cast)
        await make(label+'Layout','seated',plan,412810+i,words,'layout',cue,cast)
        await make(label+'Bridge','seated',plan,412810+i,words,'bridge',cue,cast)

async def main():
    if engine.pid_on_port() or not quiet():raise RuntimeError('busy')
    proc=engine.launch(cfg)
    print(time.ctime(),'isolated renderer',proc.pid,'active_sessions=0 sleeping=true',flush=True)
    try:
        async with asyncio.timeout(165):
            while True:
                if proc.poll() is not None:raise RuntimeError('renderer exited')
                if (engine.health(1) or {}).get('ready'):break
                if not await asyncio.to_thread(quiet):raise RuntimeError('new call')
                await asyncio.sleep(.55)
        task=asyncio.create_task(run())
        try:
            async with asyncio.timeout(300):
                while not task.done():
                    if not await asyncio.to_thread(quiet):raise RuntimeError('new call')
                    await asyncio.wait([task],timeout=.35)
                await task
        finally:
            if not task.done():task.cancel()
    finally:
        if proc.poll() is None:proc.terminate()
        proc.wait(timeout=15)
        print(time.ctime(),'isolated renderer closed',flush=True)
        timeline.flush()
if __name__=='__main__':asyncio.run(main())

