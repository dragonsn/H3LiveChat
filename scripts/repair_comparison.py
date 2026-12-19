"""Regenerate the two reported segments using their original text, seed and PCM."""
import asyncio,json,sys
from pathlib import Path
import cv2
from PIL import Image,ImageDraw
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from app import media
async def main():
 source=ROOT/'runtime/05b46b8234f0';dest=ROOT/'evidence/diagnosis';first=None;rows=[]
 for name in ['0001','0002']:
  old=json.loads((source/f'{name}.request.json').read_text(encoding='utf-8'))
  p={k:v for k,v in old.items() if k not in ('audio','out')}
  anchor=ROOT/'characters/images/einstein.png';p.update(size='512x320',first_frame=str(first or anchor),last_frame=str(anchor),audio_file=str(source/f'{name}.wav'))
  stem=dest/f'repaired-{name}';r=await media.render('http://127.0.0.1:8766',p,stem.with_suffix('.raw.mp4'))
  qc=await asyncio.to_thread(media.prepare,stem.with_suffix('.raw.mp4'),Path(p['first_frame']),anchor,stem.with_suffix('.silent.mp4'))
  if not qc['accepted']:raise RuntimeError(qc['reasons'])
  await media.finish_video(stem.with_suffix('.silent.mp4'),Path(p['audio_file']),stem.with_suffix('.mp4'),124/24)
  first=stem.with_suffix('.silent.tail.png');rows.append({'segment':name,'request':p,'quality':qc,'render':r})
 (dest/'repair-comparison.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
 sheet=Image.new('RGB',(1024,690),'#222');d=ImageDraw.Draw(sheet)
 for i,(name,t) in enumerate([('0001',4.2),('0002',.1)]):
  for j,path in enumerate([source/f'{name}.mp4',dest/f'repaired-{name}.mp4']):
   cap=cv2.VideoCapture(str(path));cap.set(cv2.CAP_PROP_POS_MSEC,t*1000);ok,f=cap.read();cap.release();assert ok
   im=Image.fromarray(cv2.cvtColor(f,cv2.COLOR_BGR2RGB));im.save(dest/f'{"after" if j else "before"}-{name}-{t}s.png');sheet.paste(im.resize((512,320)),(j*512,i*345+25));d.text((j*512+8,i*345+5),f'{"512 repaired" if j else "320 original"} {name} {t}s',fill='white')
 sheet.save(dest/'before-after.jpg')
asyncio.run(main())
