"""Reproduce five mobile waits with published MP4s and their exact latent inputs.
No LLM, ASR, GPU or production HTTP. H3_TEST_RELEASE selects the player build.
"""
import argparse
import base64
import asyncio
import json
import shutil
import socket
import tempfile
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

import uvicorn
from playwright.async_api import async_playwright
from regression_suite import LIVE, sandbox

# revision, first seq, input offset into silent clip, phone submit -> enqueue,
# enqueue -> clip_start, original phone submit -> first_frame (all seconds).
CASES = [(404,707,2.185,6.956,.987,7.974), (405,708,4.194,5.730,1.006,6.766),
         (406,709,3.309,11.189,.467,11.672), (407,711,5.103,5.859,.860,6.751),
         (408,712,3.990,5.983,.834,6.849)]

# Measure the rendered image before captions. A geometric displacement of one
# still (legacy drawBreath) is deliberately not counted as new video.
PROBE = """()=>{
 const p=h3.player, c=document.createElement('canvas');c.width=c.height=96;
 const ctx=c.getContext('2d',{willReadFrequently:true});
 const start=performance.now(), rows=window.samples=[];
 window.tail=null;
 function read(source){
   const full=document.createElement('canvas');
   full.width=p.scene.width;full.height=p.scene.height;
   const pixels=full.getContext('2d',{alpha:false});
   pixels.drawImage(source,0,0);
   return pixels.getImageData(0,0,full.width,full.height).data;
 }
 const pending=p.dynamicIdle&&p.pool.get(p.dynamicIdle.url)?.video;
 const v=pending?.readyState>=3?pending:p.current.entry.video;
 v.addEventListener('ended',()=>window.tail=read(v),{once:true});
 window.tailError=()=>{
   if(!window.tail)return null;
   const end=read(p.outgoing);
   return end.reduce((sum,x,i)=>sum+Math.abs(x-tail[i]),0)/(p.scene.width*p.scene.height*3*255);
 };
 let prev;
 function watch(t){
   if(rows!==window.samples)return;
   const q=p.current;
   ctx.drawImage(p.scene,0,0,96,96);
   const rgb=ctx.getImageData(0,0,96,96).data;
   let d=0;
   if(prev)for(let j=0;j<rgb.length;j++)d+=Math.abs(rgb[j]-prev[j]);
   rows.push([t,d/(96*96*3*255),!!q?.breath?.waiting,q?.item.id,q?.item.sequence]);
   prev=rgb;
   if(t-start<17000)requestAnimationFrame(watch);
 }
 requestAnimationFrame(watch);
}"""


def seed(session, src, token):
    from app import handoff, idle
    folder=idle.CACHE/session.cid
    source=src.parent/'einstein-idle'/session.cid
    folder.mkdir(exist_ok=True)
    item=json.loads((source/(token+'.json')).read_bytes())
    assert item['session']==src.name
    item.update(session=session.id)
    (folder/(token+'.json')).write_text(json.dumps(item))
    for suffix in ('.mp4','.tail.png','.tail.handoff'):
        shutil.copyfile(source/(token+suffix),folder/(token+suffix))
    path=folder/(token+'.tail.png')
    cache=handoff.context_path(path,'latent')
    cache.parent.mkdir(exist_ok=True,parents=True)
    shutil.copyfile(src.parents[1]/'handoff-cache/einstein-idle'/session.cid/cache.name,cache)
    return dict(item,world_shot=True,continuous=True,shot_version=item['version']),path


def measure(samples,marks,seq):
    start=next(i['at_ms'] for i in reversed(marks) if i['name']=='input_submit')
    first=next(i for i in marks if i['name']=='first_frame' and i.get('sequence')==seq)
    end=first['at_ms']
    changes=[start]+[t for t,d,still,*_ in samples if start<t<end and not still and d>.0004]+[end]
    gaps=[(b-a)/1000 for a,b in zip(changes,changes[1:])]
    # Ignore the one draw that restores the exact endpoint on entering a hold.
    frozen=[b[1] for a,b in zip(samples,samples[1:]) if start<a[0]<b[0]<end
            and a[2] and b[2] and a[3:]==b[3:]]
    return dict(frozen_samples=len(frozen),frozen_peak=max(frozen,default=0),
                first_s=round((end-start)/1000,3),media_s=round(first['media_time'],3),
                max_gap_s=round(max(gaps),3),stopped_s=round(sum(g for g in gaps if g>.300),3),
                changes=len(changes)-2,peak_mae=round(max(d for t,d,*_ in samples if end<=t<end+300),5),
                pre_peak=round(max(d for t,d,*_ in samples if end-100<t<end),5))


async def run(browser,server,base,args):
    from app import director,handoff
    src=args.session.resolve()
    events=[]
    with (src/'events.jsonl').open(encoding='utf8') as f:
        for line in f:
            if '"revision": 40' in line or '"sequence": 706' in line:
                e=json.loads(line)
                if e['event'] in ('user','segment','generating','direction'):events.append(e)
    segments={e['sequence']:e for e in events if e['event']=='segment'}
    # Chrome's iPhone UA exercises the direct element audio path. It does
    # not substitute for measurements on an actual Safari device.
    opts=dict(user_agent='Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1') if args.stress else {}
    page=await browser.new_page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True,**opts)
    errors=[]
    page.on('pageerror',lambda e:(print('pageerror',e,flush=True),errors.append(str(e))))
    delivery=0
    child=None
    async def network(route):
        r=await route.fetch()
        await asyncio.sleep(max(0,delivery-time.monotonic()))
        await route.fulfill(response=r)
    await page.route('**/api/sessions/*/segments/**',network)
    async def idle_next(route):
        if child and child['parent']==route.request.post_data_json.get('parent'):
            return await route.fulfill(json=child)
        await route.fulfill(status=204)
    await page.route('**/idle/next',idle_next)
    await page.goto(base+'/v2/?speechStream=0')
    await page.wait_for_function("window.h3?.session&&h3.connection.status==='online'")
    s=server.sessions[await page.evaluate('h3.session')]
    await page.evaluate('h3.player.unlock()')
    results=[]
    cases=[CASES[-1]] if args.snapshots else CASES
    if args.stress:
        cases=[(404,707,2.185,.4,.1,7.974), (405,708,4.194,12.35,2.1,14.45), CASES[3]]
        assert await page.evaluate('h3.player.directAudio')
    for rev,seq,offset,ready,transfer,phone in cases:
        bridge=args.child or (args.stress and rev!=407)
        partial=args.stress and rev==407
        s.sequence=seq-1
        head=segments[seq]
        s.cid=head['character']
        shot=segments[seq-1]['director_prompt']['state']
        token=head['idle_parent']
        item,path=seed(s,src,token)
        if partial:
            late,_=seed(s,src,'f7c71daaab19250b75960450')
            assert late['parent']==item['id']
            child=dict(late,director_prompt=dict(state=shot))
            async def cold(route):
                await asyncio.sleep(6)
                await route.abort()
            await page.route('**/'+child['id']+'.mp4',cold)
        if bridge:
            child=dict(item,director_prompt=dict(state=shot))
            item,_=seed(s,src,item['parent'])
        record=dict(fields=shot,preset=s.cid,version=item['version'],tail=None)
        (s.directory/'shot.json').write_text(json.dumps(record),encoding='utf8')
        assert director.load(s)['fields']['world']=='Grand Theft Auto V'
        await page.evaluate("async item=>{const p=h3.player;p.character=item.character;await p.play(item,'idle',true)}",item)
        await page.wait_for_function("t=>h3.player.current.entry.video.currentTime>=t",arg=offset,polling='raf')
        if bridge or partial:
            assert await page.evaluate('id=>h3.player.dynamicIdle?.id===id',child['id'])
        if partial:
            assert await page.evaluate('h3.player.pool.get(h3.player.dynamicIdle.url).video.readyState===0')
        turn=[e for e in events if e['revision']==rev]
        user=next(e for e in turn if e['event']=='user')
        intent=next(e['intent'] for e in turn if e['event']=='direction')
        last=max(e['at'] for e in turn if e['event']=='segment')
        if args.snapshots:
            await page.evaluate('''()=>{
              const p=h3.player, start=performance.now();
              const shots=window.waitShots=[];
              const times=[1800,2350,2900,3450,4000];
              function shot(t){
                if(t-start>=times[shots.length]){
                  const c=document.createElement('canvas');
                  c.width=p.scene.width;c.height=p.scene.height;
                  c.getContext('2d').drawImage(p.scene,0,0);
                  shots.push({at:t-start,c});
                }
                if(shots.length<times.length)requestAnimationFrame(shot);
              }
              requestAnimationFrame(shot);
            }''')
        await page.evaluate(PROBE)
        begin=time.monotonic()
        delivery=begin+ready+transfer-.035
        await page.evaluate("text=>h3.submit(text)",user['text'])
        assert s.reply_parent==str(path),(s.reply_parent,path)
        payload=dict(frames=124,size=item['size'],prompt='')
        assert handoff.condition(payload,s.reply_parent,'latent')=='latent'
        request=json.loads((src/f'{seq:04d}.attempt0.h3.request.json').read_bytes())
        assert request['_digest']==payload['_digest']
        for event in turn:
            if event['event']=='user':continue
            await asyncio.sleep(max(0,begin+ready+event['at']-last-time.monotonic()))
            data={k:v for k,v in event.items() if k not in ('at','revision','event','profile','tela','health_after','health_before')}
            if event['event']=='segment':
                n=s.sequence=data['sequence']
                shutil.copyfile(src/f'{n:04d}.mp4',s.directory/f'{n:04d}.mp4')
                s.pending[n]=data
                data['url']=f'/media/{s.id}/{n:04d}.mp4'
            s.emit(event['event'],**data)
        await page.wait_for_function("n=>callDiagnostics.marks.some(m=>m.name==='first_frame'&&m.sequence===n)",arg=seq,timeout=9000)
        await asyncio.sleep(.45)
        samples,marks=await page.evaluate("()=>[window.samples,callDiagnostics.marks]")
        row=dict(rev=rev,seq=seq,intent=intent,phone_s=phone,parent=token,sha256=payload['_digest'],**measure(samples,marks,seq))
        clips=[i.get('id') for i in marks if i['name']=='clip_start' and i.get('id')]
        assert clips[-1]==token,clips
        row['tail_error']=await page.evaluate('tailError()')
        row['bridge']=bridge
        if args.stress:
            row['scenario']={404:'head ready at 0.4s',405:'12.35s enqueue + 2.1s transfer',407:'cold direct child'}[rev]
            if rev==405:assert any(m['name']=='wait_released_12s' for m in marks)
            if partial:assert child['id'] not in clips
        row['loop']=any(i['name']=='world_wait_loop' and i.get('parent')==token for i in marks)
        if bridge:
            assert clips[-2]==item['id']
            assert any(i['name']=='world_wait_child' and i['id']==token for i in marks)
        elif not args.baseline:
            assert row['loop'] and row['frozen_samples']>0
            assert sum(i['name']=='world_wait_loop' and i.get('parent')==token for i in marks)==1
        print(row,flush=True)
        results.append(row)
        if seq==709:
            await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='first_frame'&&m.sequence===710)",timeout=9000)
        if args.snapshots:
            shots=await page.evaluate('waitShots.map(({at,c})=>[at,c.toDataURL().split(",")[1]])')
            assert len(shots)==5
            args.snapshots.mkdir(exist_ok=True,parents=True)
            for j,(ms,data) in enumerate(shots):
                (args.snapshots/f'{j}.png').write_bytes(base64.b64decode(data))
            row['samples_ms']=[round(ms) for ms,_ in shots]
        child=None
        await page.evaluate('()=>{window.samples=null;h3.player.stopPlayback();h3.player.releaseCurrent()}')
        await asyncio.sleep(.35)
    args.out.write_text(json.dumps(results,indent=2))
    assert not errors,errors
    if args.baseline:
        assert all(row['stopped_s']>4 for row in results)
    else:
        for row in results:
            assert row['frozen_peak']==0 and row['first_s']<=row['phone_s']+.55 and row['media_s']<.2,row
            assert row['tail_error'] is not None and row['tail_error']<.002,row
            assert row['peak_mae']<.14,row
    await page.close()


async def main(args):
    with tempfile.TemporaryDirectory() as tmp,socket.socket() as sock:
        sandbox(Path(tmp),False)
        # The archived session may use a preset absent from the public checkout.
        if hasattr(args,'session'):
            catalog=args.session.resolve().parents[1]/'characters/characters.json'
            if catalog.is_file():
                shutil.copyfile(catalog,Path(tmp)/'release/characters/characters.json')
        from app import server,engine,timeline
        shutil.copytree(LIVE/'static',server.ROOT/'static')
        shutil.copytree(LIVE/'characters/motion',server.ROOT/'characters/motion',dirs_exist_ok=True)
        engine.activate(dict(engine.load(),width=416,height=416))
        sock.bind(('127.0.0.1',0))
        base=f'http://127.0.0.1:{sock.getsockname()[1]}'
        web=uvicorn.Server(uvicorn.Config(server.app,lifespan='off',log_level='error',timeout_graceful_shutdown=1))
        task=asyncio.create_task(web.serve(sockets=[sock]))
        try:
            while not web.started:await asyncio.sleep(.04)
            with patch.object(server,'reply',AsyncMock()),patch.object(server.lifecycle,'release',AsyncMock()):
                async with async_playwright() as pw:
                    browser=await pw.chromium.launch(channel='chrome',headless=True,args=['--disable-gpu','--autoplay-policy=no-user-gesture-required'])
                    try:await run(browser,server,base,args)
                    finally:await browser.close()
        finally:
            web.should_exit=True
            await task
            timeline.flush()


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('session',type=Path)
    parser.add_argument('out',type=Path)
    parser.add_argument('--snapshots',type=Path,help='Capture the rev 408 waiting canvas only')
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--child',action='store_true')
    mode.add_argument('--stress',action='store_true')
    mode.add_argument('--baseline',action='store_true')
    args=parser.parse_args()
    if args.snapshots and args.stress:parser.error('snapshots require original timing')
    asyncio.run(main(args))
