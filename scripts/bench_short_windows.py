"""Isolate window scheduling: fixed real text, seed and portrait, no model API."""
import asyncio,json,os,time
from pathlib import Path
from scripts.pipeline_lab import configuration,INPUT
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'evidence/provider-split/02-windows'

async def main():
 configuration();OUT.mkdir(parents=True,exist_ok=True);os.environ['H3_PIPELINE_TIMELINE']=str(OUT/'pipeline_timeline.jsonl')
 from app import server,latent,timeline,media
 rows=[]
 # Rotate order, three observations per size. No retries or discarded samples.
 for rep in range(3):
  modes=['legacy226','chain124','continuation175'];modes=modes[rep:]+modes[:rep]
  for mode in modes:
   os.environ['H3_WINDOW_MODE']=mode
   s=server.Session('einstein','');server.sessions[s.id]=s;s.new_revision(s.cid,s.prompt);s.seed=43;s.request_at=time.time()
   text=INPUT.split('：',1)[1];texts=latent.plan(text)['texts'];s.texts.append((s.revision,text));s.directed_parts=[{'text':t,'actions':[]} for t in texts];s.direction_windows=[[] for _ in texts]
   task=asyncio.create_task(server.worker(s));played=set();play_end=0.;play_starts=[];deadline=time.monotonic()+65
   while time.monotonic()<deadline:
    for seq,e in list(s.pending.items()):
     if seq not in played:
      start=max(e['segment_ready_at'],play_end);play_end=start+e['duration'];play_starts.append({'sequence':seq,'start':start,'end':play_end,'ready':e['segment_ready_at']});played.add(seq)
    for item in play_starts:
     if item['sequence'] in s.pending and time.time()>=item['end']:await server.played(s.id,item['sequence'])
    if any(e['event']=='error' for e in s.events) or (s.sequence and not s.active_render and not s.texts):break
    await asyncio.sleep(.01)
   s.closed=True;await task
   if s.diagnostic_tasks:await asyncio.gather(*s.diagnostic_tasks)
   segments=[e for e in s.events if e['event']=='segment'];raw=[];internal=[];prev=None;asr=[]
   for e in segments:
    stem=s.directory/f"{e['sequence']:04}";frames=await asyncio.to_thread(media.frames_from,stem.with_suffix('.mp4'))
    if prev is not None:raw.append(media.mae(prev,frames[0]))
    prev=frames[-1];q=json.loads(stem.with_suffix('.quality.json').read_text('utf-8'))[0];internal.extend(q['quality'].get('seams',[]));asr.append(q['asr'])
   row={'mode':mode,'repeat':rep+1,'session':s.id,'input':text,'segments':segments,'events':s.events,'raw_seam_mae':raw,'internal_seams':internal,'asr':asr,
        'predicted_playback':play_starts,'playback_note':'modelled immediate playback, not browser measurement','render_sum_s':sum(e['render_s'] for e in segments),'wall_to_last_ready_s':segments[-1]['request_latency_s'] if segments else None}
   rows.append(row);(OUT/'results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),'utf-8')
   print(rep+1,mode,'frames',[e['frames'] for e in segments],'render',round(row['render_sum_s'],3),'seams',raw,'errors',[e.get('message') for e in s.events if e['event']=='error'],flush=True)
 await asyncio.to_thread(timeline.flush)

if __name__=='__main__':asyncio.run(main())
