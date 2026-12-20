"""Stream four publications on Chrome via the isolated v2 harness, even with smooth=1.

No GPU, LLM, physical mic, production calls, stored clips or live services.
"""
import argparse
import asyncio
import json
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch
from urllib.parse import urlsplit

import test_ui_v2 as ui


# The fixture is a continuous tone. Count silent render quanta between audible
# blocks, excluding initial startup and the time after the last segment.
MONITOR = """async () => {
  const p=h3.player, audio=p.audio;
  const source=`registerProcessor('join-monitor',class extends AudioWorkletProcessor {
    process(inputs,outputs){
      const samples=inputs[0][0];
      if(samples?.some(x=>Math.abs(x)>.01)){
        if(this.end!=null&&currentFrame>this.end)
          this.port.postMessage((currentFrame-this.end)*1000/sampleRate);
        this.end=currentFrame+samples.length;
      }
      return true;
    }
  })`;
  const url=URL.createObjectURL(new Blob([source],{type:'text/javascript'}));
  await audio.audioWorklet.addModule(url);
  URL.revokeObjectURL(url);
  const monitor=new AudioWorkletNode(audio,'join-monitor');
  window.maxSilenceMs=0;
  monitor.port.onmessage=e=>{window.maxSilenceMs=Math.max(window.maxSilenceMs,e.data)};
  monitor.connect(audio.destination);
  const connect=p.connect.bind(p);
  p.connect=entry=>{connect(entry);entry.node.connect(monitor)};
}"""


async def exercise(browser, base, client, engine, out):
    from app.media import fragment_mp4
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'motion.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=320x512:r=24',
                        '-f','lavfi','-i','sine=frequency=480:sample_rate=32000','-t','4.958333',
                        '-c:v','libx264','-threads','2','-profile:v','main','-level','2.1',
                        '-g','24','-c:a','aac','-movflags','+faststart',str(path)],check=True,timeout=30)
        mp4, fragments = path.read_bytes(), fragment_mp4(path)
        preview = subprocess.check_output(['ffmpeg','-v','error','-ss','4.9','-i',str(path),
                                           '-frames:v','1','-f','image2pipe','-vcodec','png','-'],timeout=10)
        assert preview
    errors, revision = [], 0
    page = await browser.new_page(viewport={'width':390,'height':844}, is_mobile=True, has_touch=True)
    page.on('pageerror',lambda e:errors.append(str(e)))
    await page.add_init_script("""window.EventSource=class extends EventSource {
        constructor(...args){super(...args);window.fixtureEvents=this}
    }""")
    approved = {}
    async def handle(route):
        nonlocal revision
        req = route.request
        assert req.url.startswith(base+'/'), req.url
        url = urlsplit(req.url)
        if url.path==f'/media/{ui.SID}/0004.tail.png':
            return await route.fulfill(body=preview,content_type='image/png')
        if url.path in ('/loop.mp4',f'/media/{ui.SID}/0004.mp4'):
            return await route.fulfill(body=mp4,content_type='video/mp4')
        if url.path.startswith(ui.VOICE+'/segments/'):
            seq = int(Path(url.path).stem)
            await approved[seq].wait()
            data = fragments if 'fragmented=1' in url.query else mp4
            return await route.fulfill(body=data,content_type='video/mp4',headers={'Content-Length':str(len(data))})
        if url.path=='/api/engine/loras':
            return await route.fulfill(json=dict(count=0,scanned=[],missing=[],source='test',items=[],total=0))
        if url.path.startswith('/api/engine'):
            res = client.get(url.path)
            return await route.fulfill(json=res.json(),status=res.status_code)
        if url.path in (ui.VOICE+'/messages',ui.VOICE+'/cancel'):
            revision += 1
            return await route.fulfill(json=dict(revision=revision))
        if url.path in ('/api/sessions',ui.VOICE,ui.VOICE+'/resume'):
            return await route.fulfill(json=dict(id=ui.SID,revision=revision,preset='einstein',prompt='',
                preview=f'/media/{ui.SID}/0004.tail.png' if args.restore else None,
                attachment='test',cursor=0,turns=[],language='zh',language_revision=revision,drained=False))
        return await route.continue_()
    await page.route('**/*',handle)
    await page.goto(base+'/v2/?smooth=1'+('&speechStream=0' if args.native else ''))
    await page.wait_for_function("window.h3?.connection.status==='online' && h3.player.hasFrame && window.fixtureEvents")
    await page.evaluate((ui.ROOT/'scripts/playback_probe.js').read_text('utf8'))
    await page.evaluate("h3.submit('请讲一个二十秒的故事。')")
    await page.evaluate(MONITOR)
    if args.restore:
        await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='world_wait_loop')")
        await page.evaluate("window.snapshot=h3.player.scene.toDataURL()")
        await asyncio.sleep(.65)
        assert await page.evaluate("snapshot===h3.player.scene.toDataURL()")
        assert await page.evaluate("callDiagnostics.marks.filter(m=>m.name==='world_wait_loop').map(m=>m.frames)")==[1]
    async def event(name, seq, index):
        data = dict(event=name,at=1000+index*9.1,sequence=seq,revision=revision,
                    segment_index=index,segment_count=4,role='head' if index==1 else 'continuation',
                    text='测试片段',character='einstein',duration=119/24,frames=119,
                    continuous_audio=True,final_segment=index==4,
                    url=f'{ui.VOICE}/segments/{seq}.mp4?revision={revision}')
        await page.evaluate("""data=>fixtureEvents.dispatchEvent(new MessageEvent('message',
            {data:JSON.stringify(data)}))""",data)
    for i in range(1,5):
        approved[i] = asyncio.Event()
        await event('generating',i,i)
        await asyncio.sleep(.25 if args.fast else (10.22 if i==1 else 9.1))
        assert not await page.evaluate("n=>callDiagnostics.marks.some(m=>m.name==='first_frame'&&m.sequence===n)",i)
        approved[i].set()
        await event('segment',i,i)
        if i==1:
            await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='first_frame'&&m.sequence===1)",timeout=2000)
        print('published',i,flush=True)
    await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='speech_end' && m.final_segment)",timeout=30000)
    report = await page.evaluate("h3SmoothResult()")
    report['maxSilenceMs'] = await page.evaluate('window.maxSilenceMs')
    print(json.dumps(report,ensure_ascii=False),flush=True)
    if out:
        (out/'smooth.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    assert report['complete'] and report['sequences']==[1,2,3,4]
    assert await page.evaluate("callDiagnostics.marks.filter(m=>m.name==='first_sound').map(m=>m.sequence)")==[1,2,3,4]
    assert not report['failures'] and not errors, errors
    if args.fast:
        assert report['speech']['stops']==0
        assert report['maxSeamMs']<=(200 if args.native else 17)
        assert report['maxSilenceMs']<(200 if args.native else 40)
        if not args.native:
            assert not report['waiting']
            assert report['maxExcessMs']<100
    else:
        assert report['speech']['stops']>=3  # producer intentionally slower than playback
        assert report['maxSilenceMs']>3000
    await page.evaluate("h3.submit('第二次测试')")
    approved[5] = asyncio.Event()
    approved[5].set()
    await event('generating',5,1)
    await event('segment',5,1)
    await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='first_frame' && m.sequence===5)")
    async with page.expect_response(base+ui.VOICE+'/cancel'):
        await page.click('#stop')
    await page.wait_for_function("!h3.player.speechStream && !h3.player.speechDownloads.size && !h3.player.queue.length")
    assert await page.evaluate("h3.player.state!=='speech'")
    async with page.expect_response(base+ui.VOICE+'/cancel'):
        await page.evaluate("h3.submit('缺段测试')")
        approved[6] = asyncio.Event()
        approved[6].set()
        await event('generating',6,1)
        await event('segment',6,1)
        await event('segment',8,3)
    assert not await page.evaluate("h3.player.queue.length || h3.player.speechStream")
    await page.evaluate("h3.submit('挂断测试')")
    approved[9] = asyncio.Event()
    approved[9].set()
    await event('generating',9,1)
    await event('segment',9,1)
    await page.wait_for_function("callDiagnostics.marks.some(m=>m.name==='first_frame' && m.sequence===9)")
    await page.click('#hangup')
    await page.wait_for_function("!h3.session && h3.player.stopped")
    assert not errors, errors
    assert await page.evaluate("!h3.player.speechStream && !h3.player.pool.size && !h3.player.speechDownloads.size")
    await page.close()
    print('PASS first-segment playback, cancellation and hangup',flush=True)


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--fast',action='store_true',help='Shorten simulated production only')
    parser.add_argument('--native',action='store_true',help='Force the non-MSE path')
    parser.add_argument('--restore',action='store_true',help='Reopen a committed tail with no live idle clip')
    parser.add_argument('--out',type=Path)
    args = parser.parse_args()
    if args.out:
        args.out.mkdir(parents=True,exist_ok=True)
    with patch.object(ui,'exercise',exercise):
        asyncio.run(ui.run(ui.ROOT,args.out))
