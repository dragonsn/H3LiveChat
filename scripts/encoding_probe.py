"""One-variable text-encoder comparison and audio-only cache-miss probe."""
import asyncio,json,time,sys,wave
from pathlib import Path
import numpy as np,httpx
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from app import media
from app.speech import synthesize
async def main():
 tag=sys.argv[1];folder=ROOT/'evidence/optimization'/tag;folder.mkdir(parents=True,exist_ok=True)
 c=json.loads((ROOT/'characters/characters.json').read_text(encoding='utf-8'))[0];anchor=ROOT/'characters/images'/c['image'];rows=[]
 async with httpx.AsyncClient(trust_env=False) as client:
  for _ in range(240):
   try:
    h=(await client.get('http://127.0.0.1:8766/health')).json()
    if h.get('ready'):break
   except httpx.HTTPError:pass
   await asyncio.sleep(.5)
  else:raise TimeoutError('Tela not ready')
  (folder/'health-before.json').write_text(json.dumps(h,indent=2))
 a0=time.perf_counter();audio,_=await synthesize('窗外的微风带来了花香。',c,folder/'voice',124/24);tts=time.perf_counter()-a0
 with wave.open(str(audio),'rb') as w:params=w.getparams();pcm=np.frombuffer(w.readframes(w.getnframes()),np.int16)
 altered=folder/'altered.wav'
 with wave.open(str(altered),'wb') as w:w.setparams(params);w.writeframes((pcm.astype(float)*.99).astype(np.int16).tobytes())
 base='A woman speaks gently to the camera in soft daylight. Fixed framing. Her head remains steady. <d>[Chinese] 窗外的微风带来了花香。</d>'
 suffixes=[' Her eyes convey quiet curiosity about a spring garden.',' Her expression conveys appreciation for a handwritten letter.',' Her expression conveys gentle anticipation of a peaceful afternoon.']
 cases=[(f'new-text-{i}',base+s, audio) for i,s in enumerate(suffixes)]+[('all-hit',base+suffixes[-1],audio),('audio-only-miss',base+suffixes[-1],altered),('audio-hit',base+suffixes[-1],altered)]
 for name,prompt,sound in cases:
  p={'first_frame':str(anchor),'size':'512x320','frames':124,'steps':4,'cfg':1,'seed':43,'prompt':prompt,'audio_file':str(sound)}
  stem=folder/name;log=ROOT/'runtime/tela.stderr.log';offset=log.stat().st_size;start=time.perf_counter()
  r=await media.render('http://127.0.0.1:8766',p,stem.with_suffix('.raw.mp4'))
  q0=time.perf_counter();q=await asyncio.to_thread(media.prepare,stem.with_suffix('.raw.mp4'),anchor,anchor,stem.with_suffix('.silent.mp4'));qc=time.perf_counter()-q0
  m0=time.perf_counter()
  if q['accepted']:await media.finish_video(stem.with_suffix('.silent.mp4'),sound,stem.with_suffix('.mp4'),124/24)
  row={'name':name,'request':p,'tts_s':tts,'total_s':time.perf_counter()-start+tts,'qc_and_encode_s':qc,'mux_s':time.perf_counter()-m0,'result':r,'quality':q}
  rows.append(row);(folder/'results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8');(folder/f'{name}.log').write_bytes(log.read_bytes()[offset:]);print(tag,name,round(row['total_s'],3),r['job']['tela'],q['accepted'],flush=True)
asyncio.run(main())
