"""Interrupt real MP4 playback at different lifecycle points, with no live session."""
import argparse
import asyncio
import socket
from pathlib import Path
import uvicorn
from playwright.async_api import async_playwright

from replay_stutter_network import LAB, REPLAY, fixture, server


async def controls(browser, base, action, direct):
    page=await browser.new_page()
    errors=[]
    page.on('pageerror',lambda e:errors.append(str(e)))
    try:
        await page.goto(base)
        await page.evaluate(REPLAY,dict(direct=direct,profile=action+str(direct)))
        if action=='cancelFetch':
            await page.wait_for_function('probe.p.speechStream?.requests.size')
        else:
            await page.wait_for_function("probe.p.current?.item.sequence===1&&probe.p.queue.length>0")
        await page.evaluate("""action=>{
            const {p}=probe;
            probe.old=p.speechStream;
            if(action==='hangup')p.hangup();
            if(action==='disconnect')p.setDisconnected(true);
            if(action==='revision'||action==='cancelFetch')p.beginRevision(2);
            if(action==='stop'){p.beginRevision(2);p.stopPlayback()}
            probe.after=probe.marks.length;
        }""",action)
        await page.wait_for_timeout(1100)
        result=await page.evaluate("""()=>{
          const {p,old,marks,after}=probe;
          return {cancelled:old.cancelled,aborted:old.controller.signal.aborted,
            pending:old.requests.size+p.speechDownloads.size,queue:p.queue.length,
            stale:marks.slice(after).filter(m=>m.name==='clip_start'&&m.kind==='speech').length,
            playing:[...document.querySelectorAll('video')].filter(v=>v.h3Entry&&!v.paused&&!v.muted).length,
            pool:p.pool.size};
        }""")
        assert not errors, errors
        assert result['cancelled'] and result['aborted'], result
        assert not any(result[k] for k in ('pending','queue','stale','playing')), result
        if action=='hangup':assert not result['pool'],result
        print('PASS',action,'direct' if direct else 'web')
    finally:
        await page.close()


async def main(args):
    schedule,paths=fixture(LAB/args.fixture)
    # Four publications in under a second for cancellation stress.
    schedule=[(.1+n*.12,item) for n,(_,item) in enumerate(schedule)]
    web=server(args.src,schedule,paths)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        base='http://127.0.0.1:'+str(sock.getsockname()[1])
        srv=uvicorn.Server(uvicorn.Config(web,access_log=False,log_level='warning',timeout_graceful_shutdown=1))
        task=asyncio.create_task(srv.serve(sockets=[sock]))
        while not srv.started:await asyncio.sleep(.02)
        try:
            async with async_playwright() as pw:
                browser=await pw.chromium.launch(channel='chrome',headless=True,args=[
                    '--mute-audio','--autoplay-policy=no-user-gesture-required'])
                for direct in (True,False):
                    for action in ('cancelFetch','revision','stop','disconnect','hangup'):
                        await controls(browser,base,action,direct)
                await browser.close()
        finally:
            srv.should_exit=True
            await task


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('src',type=Path)
    ap.add_argument('--fixture',default='net-base')
    asyncio.run(main(ap.parse_args()))
