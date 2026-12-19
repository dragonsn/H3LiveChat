"""Inject a frozen media clock after append in an isolated Chrome replay."""
import argparse
import asyncio
import json
import socket
from pathlib import Path

import uvicorn
from playwright.async_api import async_playwright

from replay_stutter_network import LAB, REPLAY, fixture, server


async def trial(browser, base, mode, baseline):
    page = await browser.new_page()
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    try:
        await page.goto(base)
        await page.evaluate(REPLAY, dict(direct=mode != "web", profile=mode))
        if mode == "limited":
            await page.wait_for_function("probe.marks.some(m=>m.name==='speech_download'&&m.sequence===3)")
            cdp = await page.context.new_cdp_session(page)
            await cdp.send("Network.enable")
            await cdp.send("Network.emulateNetworkConditions", dict(
                offline=False, latency=300, downloadThroughput=125000, uploadThroughput=200000))
        await page.wait_for_function("""() => {
          const {p,marks}=probe;
          return p.current?.item.sequence===2 && p.mediaTime(p.current)>.30 &&
            marks.some(m=>m.name==='speech_download'&&m.sequence===2&&m.stream);
        }""", timeout=16000)
        await page.evaluate("""mode=>{
          const {p}=probe, v=p.current.entry.video;
          probe.injected=performance.now();
          probe.position=p.mediaTime(p.current);
          v.playbackRate=0;
          v.dispatchEvent(new Event('waiting'));
          if(mode==='pending'){
            const stream=p.speechStream, completed=stream.completed;
            stream.completed=1;
            setTimeout(()=>{stream.completed=completed;v.playbackRate=1},2200);
          }
          if(mode==='transient')setTimeout(()=>v.playbackRate=1,350);
          if(mode==='cancel')setTimeout(()=>p.beginRevision(2),350);
        }""", mode)
        if baseline or mode == "cancel":
            await page.wait_for_timeout(3200)
        else:
            await page.wait_for_function(
                "probe.marks.some(m=>m.name==='speech_end'&&m.final_segment)", timeout=26000)
        result = await page.evaluate("""()=>{
          const {p,marks,injected,position}=probe;
          const after=marks.filter(m=>m.at>=injected);
          return {position, finalPosition:p.current.item.sequence?p.mediaTime(p.current):null,
            sequence:p.current.item.sequence,
            elapsed_ms:Math.round(performance.now()-injected),
            fallback:after.filter(m=>m.name==='stream_fallback').map(m=>[m.reason,Math.round(m.at-injected)]),
            diagnostics:after.filter(m=>m.name==='stream_fallback')
                .map(({sequence,source,completed,t,rs,buffered})=>({sequence,source,completed,t,rs,buffered})),
            starts:after.filter(m=>m.name==='clip_start'&&m.kind==='speech')
                .map(m=>[m.sequence,m.media_time,Math.round(m.at-injected)]),
            ends:marks.filter(m=>m.name==='speech_end').map(m=>m.sequence),
            errors:marks.filter(m=>m.name==='player_error').length};
        }""")
        print(mode, json.dumps(result), flush=True)
        assert not errors and not result["errors"], errors
        seq = [row[0] for row in result["starts"]]
        if baseline or mode == "cancel":
            assert not seq and not result["fallback"]
            if baseline:
                assert abs(result["finalPosition"] - result["position"]) < .05
        else:
            assert result["ends"] == [1, 2, 3]
            if mode in ("transient", "pending"):
                assert seq == [3] and not result["fallback"]
            else:
                assert seq == [2, 3] and len(result["fallback"]) == 1
                assert result["fallback"][0][0] == "playback stalled after append"
                info = result["diagnostics"][0]
                assert info["sequence"] == 2 and info["completed"] >= 2 and info["buffered"]
                assert abs(result["starts"][0][1] - result["position"]) < .12
                assert 1450 <= result["starts"][0][2] < (8000 if mode == "limited" else 4000)
    finally:
        await page.close()


async def main(args):
    schedule, paths = fixture(LAB / args.fixture, last=3)
    assert list(paths) == [1, 2, 3]
    schedule = [(.1 + n * .12, item) for n, (_, item) in enumerate(schedule)]
    web = server(args.src, schedule, paths)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        base = "http://127.0.0.1:" + str(sock.getsockname()[1])
        srv = uvicorn.Server(uvicorn.Config(web, access_log=False, log_level="warning",
                                            timeout_graceful_shutdown=1))
        task = asyncio.create_task(srv.serve(sockets=[sock]))
        try:
            while not srv.started:
                await asyncio.sleep(.02)
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(channel="chrome", headless=True, args=[
                    "--mute-audio", "--autoplay-policy=no-user-gesture-required",
                    "--disable-renderer-backgrounding", "--disable-backgrounding-occluded-windows"])
                modes = ["direct"] if args.baseline else ["direct", "web", "transient", "cancel",
                                                         "pending", "limited"]
                await asyncio.gather(*(trial(browser, base, mode, args.baseline) for mode in modes))
                await browser.close()
        finally:
            srv.should_exit = True
            await task
    print("PASS", "baseline freeze" if args.baseline else "resume, transient and cancellation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("src", type=Path)
    parser.add_argument("--fixture", default="net-release")
    parser.add_argument("--baseline", action="store_true")
    asyncio.run(main(parser.parse_args()))
