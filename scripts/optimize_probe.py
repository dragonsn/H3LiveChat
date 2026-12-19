import asyncio,json,time,sys,statistics
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from app import media
from app.speech import synthesize
import httpx
async def main():
 tag=sys.argv[1];folder=ROOT/'evidence/optimization'/tag;folder.mkdir(parents=True,exist_ok=True)
 c=json.loads((ROOT/'characters/characters.json').read_text(encoding='utf-8'))[0];anchor=ROOT/'characters/images'/c['image'];rows=[]
 async with httpx.AsyncClient(trust_env=False) as client:
  while not (await client.get('http://127.0.0.1:8766/health')).json().get('ready'):await asyncio.sleep(.5)
  (folder/'health-before.json').write_text(json.dumps((await client.get('http://127.0.0.1:8766/health')).json(),indent=2))
 for i,(name,dual,sound) in enumerate([('first-cold',False,True),('first-hit',False,True),('dual-cold',True,True),('first-again',False,True),('dual-again',True,True),('silent',False,False),('audio-miss',False,True),('text-miss',False,True)]):
  stem=folder/name;start=time.perf_counter();audio,_=await synthesize('今天真开心，和你聊聊生活吧。',c,stem,124/24);tts=time.perf_counter()-start
  p={'first_frame':str(anchor),'size':'512x320','frames':124,'steps':4,'cfg':1,'seed':43,'prompt':'A woman speaks calmly to the camera. Fixed framing and lighting. Small natural facial motions. <d>[Chinese] 今天真开心，和你聊聊生活吧。</d>'}
  if dual:p['last_frame']=str(anchor)
  if sound:p['audio_file']=str(audio)
  if name=='text-miss':p['prompt']+=' She looks thoughtful.'
  log=ROOT/'runtime/tela.stderr.log';offset=log.stat().st_size
  r=await media.render('http://127.0.0.1:8766',p,stem.with_suffix('.raw.mp4'))
  q0=time.perf_counter();qc=await asyncio.to_thread(media.prepare,stem.with_suffix('.raw.mp4'),anchor,anchor,stem.with_suffix('.silent.mp4'));q=time.perf_counter()-q0
  m0=time.perf_counter()
  if qc['accepted']:await media.finish_video(stem.with_suffix('.silent.mp4'),audio if sound else None,stem.with_suffix('.mp4'),124/24)
  row={'name':name,'seed':43,'dual':dual,'sound':sound,'tts_s':tts,'qc_and_encode_s':q,'mux_s':time.perf_counter()-m0,'total_s':time.perf_counter()-start,'result':r,'quality':qc,'request':p}
  rows.append(row);(folder/'results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8');(folder/f'{name}.log').write_bytes(log.read_bytes()[offset:]);print(tag,name,round(row['total_s'],3),r['job'].get('tela'),qc['accepted'],flush=True)
asyncio.run(main())
