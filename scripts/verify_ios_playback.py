"""Local Chromium tests: actual H3 latency plus isolated iOS failure simulations.
The iPhone UA case is NOT an iPhone/WebKit hardware test.
"""
import asyncio,json,os,time,wave,sys
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlparse
from playwright.async_api import async_playwright
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'evidence/ios-playback'/datetime.now().strftime('%Y%m%d-%H%M%S');OUT.mkdir(parents=True)
os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(ROOT/'tools/playwright')
LIMIT={'offline':False,'downloadThroughput':125000,'uploadThroughput':62500,'latency':120}
FIXTURE='/media/b671afe79c7e/0001.mp4'
INIT='''
window.dropMediaEvents=['loadeddata'];window.holdReplies=false;window.mediaSourceCalls=0;
const add=HTMLMediaElement.prototype.addEventListener;
HTMLMediaElement.prototype.addEventListener=function(name,...args){if(dropMediaEvents.includes(name))return;return add.call(this,name,...args)};
window.nativeMediaPlay=HTMLMediaElement.prototype.play;
HTMLMediaElement.prototype.play=function(){if(!(holdReplies&&this.h3Entry&&!this.h3Entry.item.kind))nativeMediaPlay.call(this).catch(()=>{});return new Promise(()=>{})};
AudioContext.prototype.createMediaElementSource=function(){mediaSourceCalls++;throw Error('Test: direct playback must never route through WebAudio')};
'''

async def run(mode):
 wav=OUT/'silence.wav'
 with wave.open(str(wav),'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(48000);w.writeframes(bytes(192000))
 result={'mode':mode,'started_utc':datetime.now(timezone.utc).isoformat(),'limits':LIMIT,'errors':[],'cases':[]}
 async with async_playwright() as p:
  b=await p.webkit.launch(headless=True) if mode=='webkit' else await p.chromium.launch(channel='chrome',headless=True,args=['--mute-audio','--disable-gpu','--disable-background-networking','--disable-sync','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream',f'--use-file-for-fake-audio-capture={wav}'])
  options={'viewport':{'width':1200,'height':1700},'permissions':['microphone','camera'],'record_video_dir':str(OUT/mode),'record_video_size':{'width':720,'height':1020}}
  if mode=='ios_faults':options['user_agent']='Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1'
  c=await b.new_context(**options)
  async def local_only(r):
   u=urlparse(r.request.url)
   if u.hostname!='127.0.0.1' or u.port not in (8870,8871):return await r.abort()
   await r.continue_()
  await c.route('**/*',local_only)
  if mode!='normal':await c.add_init_script(INIT)
  if mode=='webkit':
   result['limits']=None;result['engine']='Playwright Windows WebKit, not iPhone'
   await c.add_init_script('''navigator.mediaDevices.getUserMedia=async x=>{if(!x.audio)throw new DOMException('No test camera','NotFoundError');const c=new AudioContext(),d=c.createMediaStreamDestination(),o=c.createOscillator(),g=c.createGain();g.gain.value=0;o.connect(g);g.connect(d);o.start();window.testSilentMic={c,o};return d.stream}''')
  page=await c.new_page();page.on('pageerror',lambda e:result['errors'].append(str(e)))
  if mode!='webkit':
   cdp=await c.new_cdp_session(page);await cdp.send('Network.enable');await cdp.send('Network.emulateNetworkConditions',LIMIT)
  try:
   result['entries']={}
   for path in ['/','/static/app.js','/static/pcm-worklet.js']:
    r=await c.request.get('http://127.0.0.1:8870'+path);result['entries'][path]=r.status
   await page.goto('http://127.0.0.1:8870',wait_until='domcontentloaded');await page.wait_for_function('window.h3?.connection.status==="online"'+('' if mode=='webkit' else '&&h3.player.current'),timeout=90000)
   await page.locator('#join').click();await page.wait_for_function('h3.active&&h3.connection.voice==="open"',timeout=15000)
   result['joined']=True;result['build']=await page.evaluate('h3.build')
   if mode=='normal':
    await page.evaluate('h3.player.startRecording()');record_started=time.monotonic()
    for text in ['今天想去湖边走走，你有什么想说的？','午后的阳光很暖，陪我轻松聊一句。','忙完工作后，你会怎样放松心情？']:
     n=await page.evaluate('callDiagnostics.marks.length')
     await page.locator('#input').fill(text);await page.locator('#send').click()
     await page.wait_for_function('(n)=>callDiagnostics.marks.slice(n).some(m=>m.name==="first_sound")',arg=n,timeout=30000)
     a=await page.evaluate('({t:h3.player.current.entry.video.currentTime,muted:h3.player.current.entry.video.muted,state:h3.player.state})');await page.wait_for_timeout(800)
     z=await page.evaluate('({t:h3.player.current.entry.video.currentTime,muted:h3.player.current.entry.video.muted,state:h3.player.state})')
     marks=await page.evaluate('(n)=>callDiagnostics.marks.slice(n)',n);send=next(m for m in marks if m['name']=='input_submit');start=next(m for m in marks if m['name']=='clip_start' and m['kind']=='speech');frame=next(m for m in marks if m['name']=='first_frame');sound=next(m for m in marks if m['name']=='first_sound')
     row={'text':text,'send':send,'speaking':start,'frame':frame,'sound':sound,'speaking_s':(start['at_ms']-send['at_ms'])/1000,'first_frame_s':(frame['at_ms']-send['at_ms'])/1000,'first_sound_s':(sound['at_ms']-send['at_ms'])/1000,'audio_live':not a['muted'] and not z['muted'] and z['t']>a['t']+.5}
     result['cases'].append(row);print(mode,row['speaking_s'],row['first_sound_s'],flush=True)
     await page.screenshot(path=str(OUT/f'normal-{len(result["cases"])}.png'))
     await page.wait_for_function('h3.player.drained&&!h3.player.queue.length&&h3.player.state!=="speech"',timeout=30000)
    result['session']=await page.evaluate('h3.session');result['latency_pass']=all(x['speaking_s']<=5 and x['audio_live'] for x in result['cases'])
    remaining=90-(time.monotonic()-record_started)
    while remaining>0:
     await page.wait_for_timeout(min(remaining,20)*1000);remaining=90-(time.monotonic()-record_started)
    # Capture the live browser audio graph and canvas, without offline audio muxing.
    av=await page.evaluate('''async()=>{const p=h3.player,r=p.recording;await new Promise(done=>{r.recorder.onstop=done;r.recorder.stop()});p.recording=null;const blob=new Blob(r.chunks,{type:r.recorder.mimeType});return await new Promise(done=>{const f=new FileReader();f.onload=()=>done(f.result.split(';base64,')[1]);f.readAsDataURL(blob)})}''')
    import base64
    (OUT/'normal-av.webm').write_bytes(base64.b64decode(av));result['live_av_capture_s']=time.monotonic()-record_started
   else:
    for seq,kind in [(1001,'missing_loadeddata_pending_promise'),(1002,'slow_buffer_16_seconds'),(1003,'timeupdate_only')]:
     if kind=='slow_buffer_16_seconds':await page.evaluate('holdReplies=true')
     if kind=='timeupdate_only':await page.evaluate('dropMediaEvents=["loadeddata","playing","canplay"]')
     item={'url':FIXTURE+'?fixture='+str(seq),'sequence':seq,'revision':seq,'character':'einstein','duration':124/24,'text':'播放器回归素材，不是新生成回复'}
     n=await page.evaluate('callDiagnostics.marks.length')
     await page.evaluate('(item)=>{h3.player.beginRevision(item.revision);h3.player.enqueue(item)}',item)
     row={'case':kind}
     if kind=='slow_buffer_16_seconds':
      await page.wait_for_function('h3.player.buffering&&h3.player.loadingEntry');await page.wait_for_timeout(300)
      before=await page.evaluate('h3.player.scene.toDataURL()');await page.wait_for_timeout(15500)
      row.update(await page.evaluate('({state:h3.player.state,queue:h3.player.queue.map(x=>x.sequence),phase:document.querySelector("#phase").textContent,notice:document.querySelector("#error").textContent,connection:h3.connection.status,video_time:h3.player.loadingEntry.video.currentTime})'))
      row['frame_held']=(await page.evaluate('h3.player.scene.toDataURL()'))==before
      assert row['state']=='buffering' and row['queue']==[seq] and row['connection']=='online' and row['frame_held']
      await page.screenshot(path=str(OUT/'slow-buffer.png'))
      await page.evaluate('()=>{holdReplies=false;h3.player.loadingEntry.video.play()}')
     await page.wait_for_function('(n)=>callDiagnostics.marks.slice(n).some(m=>m.name==="first_frame")',arg=n,timeout=15000)
     a=await page.evaluate('({t:h3.player.current.entry.video.currentTime,muted:h3.player.current.entry.video.muted,element:h3.player.current.entry.video.dataset.mediaId,source_attached:!!h3.player.current.entry.node})');await page.wait_for_timeout(700)
     z=await page.evaluate('({t:h3.player.current.entry.video.currentTime,muted:h3.player.current.entry.video.muted,decoded_audio:h3.player.current.entry.video.webkitAudioDecodedByteCount})')
     row.update(before=a,after=z,progress=z['t']>a['t']+.4,source_calls=await page.evaluate('mediaSourceCalls'))
     assert row['progress'] and not a['muted'] and not z['muted'] and not a['source_attached'] and row['source_calls']==0
     result['cases'].append(row);print(mode,kind,'PASS',flush=True)
     await page.wait_for_function('(seq)=>callDiagnostics.marks.some(m=>m.name==="speech_end"&&m.sequence===seq)',arg=seq,timeout=15000)
    result['persistent_element']=len({x['before']['element'] for x in result['cases']})==1
   result['diagnostics_before_refresh']=await page.evaluate('callDiagnostics')
   result['session']=await page.evaluate('h3.session')
   history=await page.locator('#transcript').inner_text();await page.reload(wait_until='domcontentloaded');await page.wait_for_function('window.h3?.connection.status==="online"'+('' if mode=='webkit' else '&&h3.player.current'),timeout=90000);await page.locator('#join').click();await page.wait_for_function('h3.active&&h3.connection.voice==="open"',timeout=15000)
   result['refresh_joined']=True;result['history_retained']=(await page.locator('#transcript').inner_text())==history
  except Exception as e:result['errors'].append(str(e));print(mode,'FAILED',str(e),flush=True)
  finally:
   try:result['diagnostics']=await page.evaluate('callDiagnostics');await page.screenshot(path=str(OUT/f'{mode}-final.png'))
   except Exception:pass
   result['finished_utc']=datetime.now(timezone.utc).isoformat();(OUT/f'{mode}.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8');v=page.video;await c.close();await v.save_as(str(OUT/f'{mode}.webm'));await b.close();print('EVIDENCE',OUT,flush=True)

async def main():
 for mode in sys.argv[1:] or ['normal','ios_faults']:await run(mode)
if __name__=='__main__':asyncio.run(main())
