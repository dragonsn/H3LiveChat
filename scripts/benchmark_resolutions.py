"""Three repeated uncached segments per resolution, including CPU QC and mux."""
import asyncio,json,sys,time,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from app import media
from app.speech import synthesize

async def main():
 out=ROOT/'evidence/resolution-benchmark';out.mkdir(exist_ok=True)
 c=json.loads((ROOT/'characters/characters.json').read_text(encoding='utf-8'))[0]
 source=ROOT/'runtime/05b46b8234f0';old=json.loads((source/'0001.request.json').read_text(encoding='utf-8'))
 rows=[]
 for size in ['320x192','512x320','640x384']:
  for i in range(3):
   stem=out/f'{size}-{i}';start=time.perf_counter()
   audio,_=await synthesize('小猫在月光下蜷缩，仰头数着天上的星星。',c,stem,124/24)
   p={k:v for k,v in old.items() if k not in ('audio','out')};p.update(size=size,seed=20261213+i,audio_file=str(audio),last_frame=old['first_frame'])
   result=await media.render('http://127.0.0.1:8766',p,stem.with_suffix('.raw.mp4'))
   qc=await asyncio.to_thread(media.prepare,stem.with_suffix('.raw.mp4'),Path(p['first_frame']),Path(p['first_frame']),stem.with_suffix('.silent.mp4'))
   if qc['accepted']:await media.finish_video(stem.with_suffix('.silent.mp4'),audio,stem.with_suffix('.mp4'),124/24)
   row={'size':size,'trial':i,'seed':p['seed'],'http_s':result['http_wall_s'],'total_s':time.perf_counter()-start,'accepted':qc['accepted'],'reasons':qc['reasons'],'quality':qc,'job':result['job']}
   rows.append(row);(out/'measurements.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
   print(size,i,round(row['total_s'],3),row['accepted'],row['reasons'],flush=True)
 table=[]
 for size in ['320x192','512x320','640x384']:
  r=[x for x in rows if x['size']==size]
  table.append({'resolution':size,'n':3,'clip_s':124/24,'median_http_s':statistics.median(x['http_s'] for x in r),'median_total_s':statistics.median(x['total_s'] for x in r),'rtf':statistics.median(x['total_s'] for x in r)/(124/24),'qc_passed':sum(x['accepted'] for x in r)})
 (out/'summary.json').write_text(json.dumps(table,indent=2));print(table,flush=True)
asyncio.run(main())
