"""Real model + Tela + existing player, isolated backend without binding a port.

8870 is READ for assets/media only. A browser-only lab document is fulfilled by
Playwright; messages call the real new backend in-process. This is explicitly
not an acceptance of the old, still-running 8870 API/SSE deployment.
"""
import asyncio,base64,json,os,subprocess,time,threading
from pathlib import Path
from urllib.parse import urlparse
from scripts.pipeline_lab import configuration,INPUT

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'evidence/unified-contract'/os.getenv('H3_BROWSER_LABEL','05-browser')
TEXTS=[INPUT]
HTML='''<!doctype html><html lang="zh"><meta charset="utf-8"><title>单次结构化调用隔离验证</title>
<style>body{margin:16px;background:#172022;color:white;font:18px sans-serif}canvas{width:768px;height:600px}p{max-width:768px}</style>
<p>真实模型／现有播放器 · 新后端进程内验证 · 未替换 8870 API</p><button id="begin">开始验证</button><p id="utterance"></p><canvas id="screen" width="768" height="600"></canvas>
<script type="module">
import {CharacterPlayer} from '/static/player.js';
window.marks=[];window.failures=[];
addEventListener('unhandledrejection',e=>failures.push(String(e.reason)));
window.player=new CharacterPlayer(document.querySelector('canvas'),(name,data)=>{
 const mark={...data,media_event:data.name,name,epoch:Date.now()/1000,perf:performance.now()};marks.push(mark);
 if(name==='speech_end')window.ended(data.sequence);
 if(name==='player_error'||name==='enqueue_dropped')failures.push(mark);
});
const chars=await (await fetch('/api/characters')).json(),assets=await (await fetch('/api/assets')).json();
await player.setup(chars.filter(x=>x.id==='einstein'),assets);await player.setCharacter('einstein');
document.querySelector('#begin').onclick=async()=>{await player.unlock();await player.startRecording();window.ready=true};
window.loaded=true;
</script></html>'''

def dump(path,data):path.write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf-8')

async def main():
 configuration();OUT.mkdir(parents=True,exist_ok=False)
 os.environ['H3_PIPELINE_TIMELINE']=str(OUT/'pipeline_timeline.jsonl')
 os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(ROOT/'tools/playwright')
 from app import server,native_asr,director,timeline,cpu_partition
 import numpy as np
 from playwright.async_api import async_playwright
 partition=None;watch=asyncio.create_task(server.guard.watch())
 await asyncio.to_thread(native_asr.recognize,np.zeros(16000,dtype=np.float32))
 dmon=subprocess.Popen(['nvidia-smi','dmon','-s','pucm','-d','1'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,creationflags=subprocess.CREATE_NO_WINDOW)
 def sample():
  with (OUT/'nvidia-smi-dmon.jsonl').open('w',encoding='utf-8') as f:
   for line in dmon.stdout:
    f.write(json.dumps({'at':time.time(),'line':line.rstrip()})+'\n');f.flush()
 sampler=threading.Thread(target=sample,daemon=True);sampler.start()
 sessions=[];results=[]
 try:
  async with async_playwright() as pw:
   browser=await pw.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--disable-gpu','--disable-background-networking','--disable-sync','--no-first-run'])
   partition=cpu_partition.activate();dump(OUT/'cpu-affinity.json',partition)
   for run in range(int(os.getenv('H3_BROWSER_RUNS','3'))):
    folder=OUT/f'run-{run+1}';folder.mkdir(exist_ok=True)
    ctx=await browser.new_context(viewport={'width':820,'height':850},record_video_dir=str(folder/'browser-video'),record_video_size={'width':820,'height':850})
    async def route(r):
     u=urlparse(r.request.url)
     if u.hostname!='127.0.0.1' or u.port!=8870:return await r.abort()
     if u.path=='/__pipeline_lab__':return await r.fulfill(status=200,content_type='text/html',body=HTML)
     return await r.continue_()
    await ctx.route('**/*',route)
    page=await ctx.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    new=await server.create_session(server.NewSession());s=server.sessions[new['id']];sessions.append(s)
    async def ended(source,seq,s=s):await server.played(s.id,seq)
    await page.expose_binding('ended',ended)
    cdp=await ctx.new_cdp_session(page)
    await cdp.send('Network.enable');await cdp.send('Network.emulateNetworkConditions',{'offline':False,'downloadThroughput':125000,'uploadThroughput':62500,'latency':120})
    await page.goto('http://127.0.0.1:8870/__pipeline_lab__');await page.wait_for_function('window.loaded',timeout=90000)
    await page.locator('#begin').click();await page.wait_for_function('window.ready')
    run_start=time.time();turns=[];forwarded=set();last_idx=0
    for i,text in enumerate(TEXTS):
     sent_perf,sent=await page.evaluate('()=>[performance.now(),Date.now()/1000]');response=await server.message(s.id,server.Message(text=text,seed=43))
     await page.evaluate('x=>{player.beginRevision(x.revision);document.querySelector("#utterance").textContent=x.text}',{**response,'text':text})
     rev=s.revision;deadline=time.monotonic()+65
     while time.monotonic()<deadline:
      for event in s.events[last_idx:]:
       last_idx+=1
       if event['event']=='segment' and event['sequence'] not in forwarded:
        forwarded.add(event['sequence']);await page.evaluate('item=>player.enqueue(item)',{k:v for k,v in event.items() if k!='profile'})
      if any(e['event']=='error' and e.get('revision')==rev for e in s.events):break
      drained=s.done and not s.active_render and not s.texts and not s.pending and s.reply_task.done()
      if drained:
       await page.evaluate('()=>{player.drained=true;player.thinking=false}')
       break
      await asyncio.sleep(.015)
     marks=await page.evaluate('window.marks')
     seg=[e for e in s.events if e['event']=='segment' and e['revision']==rev]
     turn={'input':text,'sent':sent,'sent_perf_ms':sent_perf,'revision':rev,'segments':[{k:v for k,v in e.items() if k!='profile'} for e in seg],
           'marks':[m for m in marks if m['epoch']>=sent],'end':time.time()}
     turns.append(turn);dump(folder/'turns.json',turns)
     if i in (0,2,4):await page.screenshot(path=str(folder/f'turn-{i+1}.png'))
     print('run',run+1,'turn',i+1,'seconds',round(time.time()-sent,3),'segments',len(seg),flush=True)
    run_end=time.time()
    # Retrieve recorded audio+canvas over CDP, not a network upload in timing.
    with (folder/'canvas-with-audio.webm').open('wb') as recording:
     async def save_chunk(source,b64):recording.write(base64.b64decode(b64,validate=True))
     await page.expose_binding('saveRecordingChunk',save_chunk)
     await page.evaluate('''async()=>{const r=player.recording;await new Promise(ok=>{r.recorder.onstop=ok;r.recorder.stop()});player.recording=null;const a=new Uint8Array(await new Blob(r.chunks,{type:r.recorder.mimeType}).arrayBuffer());for(let i=0;i<a.length;i+=32768)await window.saveRecordingChunk(btoa(String.fromCharCode(...a.subarray(i,i+32768))))}''')
    browser_marks=await page.evaluate('window.marks');failures=errors+await page.evaluate('window.failures')
    dump(folder/'browser-marks.json',browser_marks);dump(folder/'events.json',s.events)
    for t in turns:
     for e in t['segments']:
      start=next((m['epoch'] for m in browser_marks if m['name']=='first_frame' and m.get('sequence')==e['sequence']),None)
      end=next((m['epoch'] for m in browser_marks if m['name']=='speech_end' and m.get('sequence')==e['sequence']),None)
      if start and end:timeline.emit('browser_playback',start,end,'cpu',session=s.id,revision=e['revision'],sequence=e['sequence'])
    row={'run':run+1,'session':s.id,'start':run_start,'end':run_end,'duration_s':run_end-run_start,'turns':turns,'failures':failures,'scope':'isolated backend + real existing browser player; old 8870 API not replaced','network_mbps':1}
    results.append(row);dump(OUT/'results.json',results)
    s.closed=True;await s.task
    if s.diagnostic_tasks:await asyncio.gather(*s.diagnostic_tasks)
    await ctx.close()
   await browser.close()
 finally:
  for s in sessions:
   s.closed=True
   if s.task:await s.task
  dmon.terminate();dmon.wait(timeout=5);sampler.join(timeout=5)
  if partition:cpu_partition.restore(partition)
  watch.cancel()
  try:await watch
  except asyncio.CancelledError:pass
  await director.close();await asyncio.to_thread(timeline.flush)

if __name__=='__main__':asyncio.run(main())
