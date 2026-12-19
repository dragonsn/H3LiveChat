import asyncio,json,time,sys
from pathlib import Path
R=Path(__file__).resolve().parents[1];sys.path.insert(0,str(R))
from app import media
from app.speech import synthesize
from app.utterance import validate
LONG=' Fixed tripod camera, locked composition and constant soft lighting. The same person stays in the same seat. Gentle facial movement only, no large gestures, no cuts, no text. Unchanged background. No colored light spots, particles, floating graphics, overlays or visual effects. Natural Chinese speech, lips precisely synchronized with the provided audio. Start and finish with relaxed closed lips. '
SHORT=' Locked camera, stable lighting and background. Same seated person, subtle gestures. No cuts, text, colored lights or overlays. Match the audio; relaxed closed lips at both ends. '
async def main():
 e=R/'evidence/reply-contract/encode-ab';e.mkdir(parents=True,exist_ok=True);c=json.loads((R/'characters/characters.json').read_text(encoding='utf-8'))[0];a=R/'characters/images'/c['image'];rows=[]
 for trial,expression in enumerate(['Calm attentive expression.','Gentle thoughtful expression.','Friendly relaxed expression.']):
  for variant,suffix in [('long',LONG),('compact',SHORT)]:
   stem=e/f'{trial}-{variant}';text='今天真开心，和你聊聊生活吧。';t=time.perf_counter();audio,spoken=await synthesize(text,c,stem,124/24);tts=time.perf_counter()-t
   prompt=c['visual']+' '+expression+suffix+f'<d>[Chinese] {text}</d>';validate(audio,text,prompt);payload={'first_frame':str(a),'prompt':prompt,'audio_file':str(audio),'size':'512x320','frames':124,'steps':4,'cfg':1,'seed':43}
   result=await media.render('http://127.0.0.1:8766',payload,stem.with_suffix('.raw.mp4'));q0=time.perf_counter();q=media.prepare(stem.with_suffix('.raw.mp4'),a,a,stem.with_suffix('.silent.mp4'));qc=time.perf_counter()-q0;m=time.perf_counter()
   if q['accepted']:await media.finish_video(stem.with_suffix('.silent.mp4'),audio,stem.with_suffix('.mp4'),124/24)
   row={'variant':variant,'trial':trial,'tts_s':tts,'qc_s':qc,'mux_s':time.perf_counter()-m,'total_s':time.perf_counter()-t,'result':result,'quality':q,'prompt':prompt};rows.append(row);(e/'results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8');print(variant,trial,round(row['total_s'],3),result['job']['tela'],q['accepted'],flush=True)
asyncio.run(main())
