import asyncio,json,time,shutil
from pathlib import Path
from unittest.mock import patch
from app import server,media
from app.speech import synthesize_bounded
async def main():
 s=server.Session('einstein','');s.sequence=1;s.done=True;stem=s.directory/'0001';c=server.character(s.cid);v=await synthesize_bounded('你好，今天过得怎么样。',c,stem,124)
 manifest=stem.with_suffix('.transcript.json');d=json.loads(manifest.read_text(encoding='utf-8'));d['text']='被错误改写';manifest.write_text(json.dumps(d),encoding='utf-8')
 s.prepared.append({'revision':0,'sequence':1,'cid':s.cid,'prompt':'','visual':'','tts_s':0,**v});calls=[]
 async def render(tela,payload,out,on_health=None):
  calls.append(payload);shutil.copy2('evidence/reply-contract/encode-ab/2-long.raw.mp4',out)
  return {'http_wall_s':0,'job':{'tela':{}},'health_before':{},'health_after':{}}
 with patch.object(media,'render',render):
  task=asyncio.create_task(server.worker(s))
  for _ in range(200):
   if any(e['event'] in ('segment','error') for e in s.events):break
   await asyncio.sleep(.02)
  s.closed=True;task.cancel()
  try:await task
  except asyncio.CancelledError:pass
 retries=[e for e in s.events if e['event']=='consistency_retry'];assert len(retries)==1,retries;assert len(calls)==1;assert any(e['event']=='segment' for e in s.events),s.events
 Path('evidence/reply-contract/retry-unit.json').write_text(json.dumps({'method':'unit test; mocked GPU render, real TTS reconstruction and validator','retry_events':retries,'render_calls_after_validation':len(calls)},ensure_ascii=False,indent=2),encoding='utf-8');print('corrupted transcript rebuilt before render')
asyncio.run(main())
