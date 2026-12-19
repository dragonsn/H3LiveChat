"""Reconstruct 411 and 418-421 from the local session and intercept the real request before GPU submission."""
import asyncio,json,os,shutil,sys,tempfile
from pathlib import Path
from unittest.mock import AsyncMock,patch
import cv2

root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'scripts'))
from regression_suite import sandbox
source,out=map(Path,sys.argv[1:3])
is_old='--baseline' in sys.argv
session=source/'runtime/cde8f55959ca'
def read(path):return json.loads(path.read_bytes())
events=[]
with (session/'events.jsonl').open(encoding='utf8') as f:
    for line in f:
        if '"revision": 41' in line or '"revision": 42' in line or '"revision": 40' in line:
            e=json.loads(line)
            if 409<=e.get('revision',0)<=421 and e['event'] in ['user','playout','direction','segment','browser']:
                events.append(e)
segments={e['sequence']:e for e in events if e['event']=='segment'}
marks=sorted([i for e in events if e['event']=='browser' for i in e['items']],key=lambda i:i['at_iso'])
def tokens(n):
    first=next(i for i in marks if i.get('sequence')==n and i['name']=='clip_start')
    start=next(i for i in reversed(marks) if i['name']=='input_submit' and i['at_iso']<first['at_iso'])
    def visible(t):
        return next(i for i in reversed(marks) if i['name']=='clip_start' and i.get('id') and i['at_iso']<t['at_iso'])['id']
    return visible(start),visible(first)
def mae(video,second):
    v=cv2.VideoCapture(str(video));v.set(cv2.CAP_PROP_POS_FRAMES,v.get(cv2.CAP_PROP_FRAME_COUNT)-1)
    x=v.read()[1];v.release()
    v=cv2.VideoCapture(str(second));y=v.read()[1];v.release()
    return round(float(cv2.absdiff(x,y).mean()/255),6)
async def run(tmp):
    sandbox(tmp,False)
    from app import server, native_worker, handoff, media, idle, engine, director, conversation, timeline
    engine.activate(dict(engine.load(),width=416,height=416,steps=4,sampler='euler'))
    results=[]
    for n in [717,725,726,727,728]:
        last,old=segments[n-1],segments[n]
        rev=old['revision']
        row={e['event']:e for e in events if e['revision']==rev and e['event']!='browser'}
        actual,final=tokens(n)
        saved=row['playout']['anchor']
        cid=old['character']
        src=source/'runtime/einstein-idle'/cid
        folder=idle.CACHE/cid
        folder.mkdir(exist_ok=True)
        before=last['director_prompt']['state']
        info=old['director_prompt']
        after=info['state']
        diff=[k for k in before.keys()|after.keys() if before.get(k)!=after.get(k)]
        assert diff==(['active_action'] if n==717 else ['pose']),diff
        req=read(session/f'{n:04d}.attempt0.h3.request.json')
        for token in ({saved} if is_old else sorted({actual,final})):
            s=server.Session(cid,'',restored_id=session.name)
            s.revision=rev-1;s.sequence=n-1
            server.sessions[s.id]=s
            for suffix in ('.mp4','.json','.tail.png','.tail.handoff'):
                shutil.copyfile(src/(token+suffix),folder/(token+suffix))
            tail=folder/(token+'.tail.png')
            cache=handoff.context_path(tail,'latent')
            cache.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source/'handoff-cache/einstein-idle'/cid/cache.name,cache)
            record=dict(fields=before,version=last['shot_version'],preset=cid,tail=None)
            if cid.startswith('guest-'):
                guest=read(session/'shot.json')['guest']
                assert guest['id']==cid
                record['guest']=guest
            (s.directory/'shot.json').write_text(json.dumps(record))
            action=after['active_action'] if n==717 else info['action']
            edits=[] if n==717 else [dict(field='pose',value=after['pose'])]
            choice=dict(action_mode=info['action_mode'],action=action,action_name='',changes=edits,
                        camera=info['camera'],reset=False,conflicts_active=info['conflicts_active'])
            async def prepare(*args):
                decision=director.plan(before,choice)
                decision.update(language='zh',vocal='speech')
                assert decision['fields']==after
                return dict(language=dict(switch_language=False,target='zh',ui_language='zh',pinned=False),
                            record=director.load(s),timing=dict(segment_count=1),
                            parts=[dict(shot=decision,text=old['text'])],text=old['text'])
            async def intercept(url,p,path,*args,**kwargs):
                q=dict(p);handoff.prepare(q,binary=True)
                normalize=lambda x:x.replace('One person.', 'The same person.').replace('One character.', 'The same character.')
                cue=''
                if not is_old and n!=717:
                    cue=director.pose_framing(director.plan(before,choice))
                assert normalize(q['prompt'])==cue+normalize(req['prompt']),n
                assert bool(q.get('canvas'))==(not is_old or n==717)
                if q.get('canvas'):assert p['_digest']==read(tail.with_suffix('.handoff'))['sha256']
                intent=next(e['intent'] for e in s.events if e['event']=='direction')
                assert intent==('scene' if is_old else 'action')
                results.append(dict(seq=n,revision=rev,intent=intent,delta=diff,submit=actual,played_before_reply=final,
                                    prediction=saved,selected=token,prompt_identical=q['prompt']==req['prompt'],same_direction=True,pose_framing=bool(cue),parent_sha=p.get('_digest'),
                                    canvas='canvas' in q,frames=q['frames'],publication=handoff.publication(p),
                                    recorded_file_mae=mae(src/(final+'.mp4'),session/f'{n:04d}.mp4')))
                raise media.Superseded()
            with patch.object(server,'reply',server._reply),patch.object(conversation,'prepare',prepare),patch.object(
                native_worker.guard,'ensure',AsyncMock(return_value={})),patch.object(media,'render',intercept):
                screen=token if not is_old or n==717 else None
                await server.message(s.id,server.Message(text=row['user']['text'],idle_anchor=token,screen=screen,seed=req['seed']))
                await s.reply_task
                if screen:assert s.reply_parent==str(tail),(n,s.reply_parent,tail)
                task=asyncio.create_task(native_worker.worker(s))
                try:
                    async with asyncio.timeout(4):
                        while s.texts or s.active_render:
                            if task.done():await task
                            await asyncio.sleep(.01)
                finally:
                    task.cancel()
                    await asyncio.gather(task,return_exceptions=True)
                assert not any(e['event']=='error' and e['stage']!='superseded' for e in s.events),s.events[-1]
                assert results and results[-1]['selected']==token
    timeline.flush()
    out.write_text(json.dumps(results,indent=2))
    for r in results:print(r['seq'],r['selected'][:8],r['intent'],r['canvas'],r['recorded_file_mae'])
if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:asyncio.run(run(Path(tmp)))
