"""Use published lab MP4s as fixtures. Simulates delays, measures real mobile Chrome playout."""
import asyncio
import json
import shutil
import sys
from pathlib import Path
from unittest.mock import patch
import test_world_wait as wait


def fixture(s, src, jobs, key, token, fields, parent=None):
    from app import idle, handoff
    folder = idle.CACHE/s.cid
    folder.mkdir(exist_ok=True)
    row = jobs[key]
    item = dict(id=token, kind='h3idle', parent=parent, size=row['size'], version=1, session=s.id,
                character=s.cid, frames=row['frames'], duration=row['frames']/24, audible=False,
                url=f'/media/einstein-idle/{s.cid}/{token}.mp4')
    (folder/(token+'.json')).write_text(json.dumps(item))
    for suffix in ('.tail.png','.mp4','.tail.handoff'):
        shutil.copyfile(src/(key+suffix),folder/(token+suffix))
    path = folder/(token+'.tail.png')
    cache = handoff.context_path(path,'latent')
    cache.parent.mkdir(exist_ok=True,parents=True)
    shutil.copyfile(src.parents[1]/'handoff-cache'/src.name/(key+'.tail.safetensors'),cache)
    return dict(item,scene_shot=True,continuous=True,shot_version=1,director_prompt=dict(state=fields)),path


async def run(browser,server,base,args):
    from app import director, handoff
    src,out = args
    jobs = json.loads((src/'jobs.json').read_bytes())
    results = []
    for route,bridge in [('/v2/',False),('/v2/',True),('/',False)]:
        errors = []
        page = await browser.new_page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
        page.on('pageerror',lambda e:errors.append(str(e)))
        child = None
        async def fetch(route):
            if child and route.request.post_data_json.get('parent')==child['parent']:
                return await route.fulfill(json=child)
            await route.fulfill(status=204)
        await page.route('**/idle/next',fetch)
        await page.goto(base+route+'?speechStream=0')
        await page.wait_for_function("window.h3?.session&&h3.connection.status==='online'")
        s = server.sessions[await page.evaluate('h3.session')]
        await page.evaluate('h3.player.unlock()')
        state = dict(director.initial_fields(director.CATALOG[s.cid]), scene='Classroom.')
        director.commit(s,0,s.cid,state,None)
        item,path = fixture(s,src,jobs,'seated','a'*24,state)
        if bridge:
            child,path = fixture(s,src,jobs,'follow0','b'*24,state,item['id'])
        token = (child or item)['id']
        await page.evaluate("async i=>{const p=h3.player;p.character=i.character;await p.play(i,'idle',true)}",item)
        await page.wait_for_function("h3.player.current.entry.video.currentTime>=3.65",polling='raf')
        await page.evaluate(wait.PROBE)
        await page.evaluate("t=>h3.submit(t)",'坐下' if bridge else '站起来')
        assert s.reply_parent==str(path),(s.reply_parent,path)
        key = 'down0' if bridge else 'follow0'
        p = dict(frames=124,size=item['size'],prompt='')
        assert handoff.condition(p,s.reply_parent,'latent')=='latent'
        assert p['_digest']==jobs[key]['parent_sha']
        s.emit('direction',intent='action',target_role=s.cid,segment_count=1)
        s.emit('generating',sequence=1,segment_index=1,segment_count=1)
        await asyncio.sleep(5.6)
        s.sequence = 1
        shutil.copyfile(src/(key+'.mp4'),s.directory/'0001.mp4')
        data = dict(sequence=1,character=s.cid,role='speech',text='好的。',url=f'/media/{s.id}/0001.mp4',
                    duration=jobs[key]['frames']/24,frames=jobs[key]['frames'],final_segment=True,
                    segment_index=1,segment_count=1,shot_version=2,scene_shot=True,idle_parent=token)
        s.pending[1] = data
        s.emit('segment',**data)
        await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='first_frame'&&m.sequence===1)",timeout=9000)
        await asyncio.sleep(.45)
        samples,marks = await page.evaluate("()=>[window.samples,callDiagnostics.marks]")
        clips = [m['id'] for m in marks if m['name']=='clip_start' and m.get('id')]
        assert clips[-1]==token,clips
        row = dict(route=route,bridge=bridge,case=key,sha256=p['_digest'],tail_error=await page.evaluate('tailError()'),
                   loop=any(m['name']=='world_wait_loop' for m in marks),**wait.measure(samples,marks,1))
        results.append(row)
        print(row,flush=True)
        out.write_text(json.dumps(results,indent=2))
        assert not errors,errors
        assert (row['loop'] and row['frozen_samples']>0) or bridge
        assert row['frozen_peak']==0 and row['first_s']<=7.2 and row['media_s']<.2
        assert row['tail_error'] is not None and row['tail_error']<.002 and row['peak_mae']<.14
        await page.close()


if __name__=='__main__':
    with patch.object(wait,'run',run):
        asyncio.run(wait.main(tuple(map(Path,sys.argv[1:]))))
