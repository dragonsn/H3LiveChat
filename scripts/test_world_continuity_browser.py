"""Mobile loopback check using existing published clips, with no inference on the live server."""
import argparse
import asyncio
import json
import shutil
import socket
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import uvicorn
from playwright.async_api import async_playwright
from regression_suite import LIVE, sandbox


async def exercise(browser, server, base, source, reply, delay, route):
    from app import director, engine, idle, handoff
    from test_reanchor import blob
    from test_world_state import GAME
    page=await browser.new_page(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    await page.route('**/idle/next',lambda r:r.fulfill(status=204))
    await page.goto(base+route)
    await page.wait_for_function("window.h3?.session&&h3.connection.status==='online'")
    s=server.sessions[await page.evaluate('h3.session')]
    await page.evaluate("h3.player.unlock()")
    tok='f205fb9ee9064be7d5166748'
    fields=director.initial_fields(director.CATALOG[s.cid])
    director.transition(fields,dict(GAME,camera_mode='Behind the player'))
    director.commit(s,0,s.cid,fields,None)
    folder=idle.CACHE/s.cid
    folder.mkdir(exist_ok=True)
    url=f'/media/einstein-idle/{s.cid}/{tok}.mp4'
    item=dict(id=tok,character=s.cid,version=1,session=s.id,size=engine.size(),kind='h3idle',audible=False,
              continuous=True,shot_version=1,world_shot=True,url=url,duration=85/16)
    shutil.copyfile(source,folder/(tok+'.mp4'))
    (folder/(tok+'.json')).write_text(json.dumps(item))
    path=folder/(tok+'.tail.png')
    path.write_bytes(b'png')
    handoff.save(path,'latent',None,dict(tail_bytes=blob(2)),engine.size(),world_scope=idle.worldcam.scope(s.cid,fields))
    await page.evaluate("item=>h3.player.play(item,'idle',true)",item)
    await page.wait_for_function("h3.player.current.entry.video.currentTime>.45")
    await page.evaluate("""async()=>{const p=h3.player;window.idleVideo=p.current.entry.video;
         window.endSeen=false;idleVideo.addEventListener('ended',()=>window.endSeen=true);
         p.dynamicIdle={...p.current.item,id:'b'.repeat(24),parent:p.lastEndpoint,url:'/unused.mp4'};
         await h3.submit('你开始一直跳舞')}""")
    assert s.reply_parent==str(path),s.reply_parent
    assert await page.evaluate('!h3.player.dynamicIdle')
    s.sequence=1
    event=dict(sequence=1,character=s.cid,role='head',segment_index=1,segment_count=1,text='继续。')
    s.emit('generating',**event,continuous_audio=False)
    await asyncio.sleep(delay)
    shutil.copyfile(reply,s.directory/'0001.mp4')
    s.pending[1]=event
    s.emit('segment',**event,world_shot=True,idle_parent=tok,duration=119/24,frames=119,shot_version=2,
           hold_visual=True,quiet_lead_s=.95,final_segment=True)
    await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='first_frame'&&m.sequence===1)",timeout=13000)
    row=await page.evaluate("""()=>{
        const marks=callDiagnostics.marks,first=marks.find(m=>m.name==='first_frame'&&m.sequence===1);
        const start=marks.find(m=>m.name==='clip_start'&&m.id==='f205fb9ee9064be7d5166748');
        return {ended:window.endSeen,delta:(first.at_ms-start.at_ms)/1000,
          media:first.media_time,clips:marks.filter(m=>m.name==='clip_start').map(m=>m.id||m.sequence||m.motion),
          errors:marks.filter(m=>m.name==='player_error'||m.name==='backend_failure')}
    }""")
    print(route,delay,row,errors,flush=True)
    assert row['ended'] and not errors and not row['errors'] and row['delta']>=5.25 and row['media']<.22
    assert 'b'*24 not in row['clips'] and row['clips'][-1]==1
    await page.close()

async def main(args):
    with tempfile.TemporaryDirectory() as tmp,socket.socket() as sock:
        sandbox(Path(tmp),False)
        from app import server, engine, timeline
        shutil.copytree(LIVE/'static',server.ROOT/'static')
        shutil.copytree(LIVE/'characters/motion',server.ROOT/'characters/motion',dirs_exist_ok=True)
        engine.activate(dict(engine.load(),width=384,height=640))
        sock.bind(('127.0.0.1',0))
        base=f'http://127.0.0.1:{sock.getsockname()[1]}'
        web=uvicorn.Server(uvicorn.Config(server.app,lifespan='off',log_level='error',timeout_graceful_shutdown=1))
        task=asyncio.create_task(web.serve(sockets=[sock]))
        try:
            while not web.started:await asyncio.sleep(.04)
            with patch.object(server,'reply',AsyncMock()),patch.object(server.lifecycle,'release',AsyncMock()):
                async with async_playwright() as pw:
                    browser=await pw.chromium.launch(channel='chrome',headless=True,args=['--disable-gpu','--autoplay-policy=no-user-gesture-required'])
                    try:
                        for route,delay in [('/v2/?speechStream=1',.15),('/v2/?speechStream=0',5.35),('/?speechStream=0',.15)]:
                            await exercise(browser,server,base,args.parent,args.reply,delay,route)
                    finally:await browser.close()
        finally:
            web.should_exit=True
            await task
            timeline.flush()

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('parent',type=Path)
    parser.add_argument('reply',type=Path)
    asyncio.run(main(parser.parse_args()))
