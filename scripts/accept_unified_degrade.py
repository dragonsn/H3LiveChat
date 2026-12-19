"""Inject two malformed model outputs; verify one real fallback video, no retry."""
import asyncio,json,os,time,shutil
from pathlib import Path
from unittest.mock import patch
import httpx
from scripts.pipeline_lab import configuration
ROOT=Path(__file__).resolve().parents[1];OUT=ROOT/'evidence/unified-contract/06-degrade'

async def main():
 configuration();OUT.mkdir(parents=True,exist_ok=True);os.environ['H3_PIPELINE_TIMELINE']=str(OUT/'pipeline_timeline.jsonl')
 from app import server,providers,timeline
 sent=[]
 def handle(request):
  sent.append(json.loads(request.content))
  return httpx.Response(200,json={'choices':[{'message':{'content':'injected malformed JSON'}}]})
 new=await server.create_session(server.NewSession(character='einstein'));s=server.sessions[new['id']]
 try:
  async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
   with patch.object(providers,'client',return_value=client):
    await server.message(s.id,server.Message(text='举起右手',seed=43));await s.reply_task
  deadline=time.monotonic()+40
  while time.monotonic()<deadline:
   segments=[e for e in s.events if e['event']=='segment']
   if segments or any(e['event']=='error' for e in s.events):break
   await asyncio.sleep(.02)
  s.closed=True;await s.task
  if s.diagnostic_tasks:await asyncio.gather(*s.diagnostic_tasks)
  if segments:shutil.copy2(s.directory/f"{segments[0]['sequence']:04}.mp4",OUT/'fallback.mp4')
  result={'scope':'fault-injected model HTTP transport, real application worker and real Tela render',
          'session':s.id,'model_requests':sent,'events':s.events,'model_request_count':len(sent),
          'render_attempts':len([e for e in s.events if e['event']=='render_attempt']),
          'segments_published':len(segments)}
  (OUT/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf-8')
  print('requests',len(sent),'render attempts',result['render_attempts'],'published',len(segments),flush=True)
  assert len(sent)==2 and len(segments)==1 and result['render_attempts']==1
  assert not segments[0]['text'].startswith('举')
 finally:
  s.closed=True
  await s.task;await providers.close();await asyncio.to_thread(timeline.flush)

if __name__=='__main__':asyncio.run(main())
