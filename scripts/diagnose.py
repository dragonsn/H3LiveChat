"""Controlled raw H3 experiments; never substitute these for browser evidence."""
import asyncio,json,sys,time
from pathlib import Path
import cv2
from PIL import Image,ImageDraw
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from app import media

async def main():
    tag=sys.argv[1] if len(sys.argv)>1 else 'baseline'
    source=ROOT/'runtime/05b46b8234f0'
    old=json.loads((source/'0001.request.json').read_text(encoding='utf-8'))
    payload={k:v for k,v in old.items() if k not in ('audio','out')}
    payload['audio_file']=str(source/'0001.wav')
    dest=ROOT/'evidence/diagnosis';dest.mkdir(exist_ok=True)
    cases=[('320','320x192',False,True),('512','512x320',False,True),('640','640x384',False,True),('320-anchor','320x192',True,True),('320-silent','320x192',False,False)] if tag=='baseline' else [('320','320x192',False,True),('512','512x320',False,True),('640','640x384',False,True)]
    rows=[]
    if tag in ('fp16enc','bf16dec'):cases=cases[:1]
    for name,size,anchor,audio in cases:
        p=dict(payload,size=size)
        if anchor:p['last_frame']=p['first_frame']
        if not audio:p.pop('audio_file')
        out=dest/f'{tag}-{name}.mp4'
        (dest/f'{tag}-{name}.request.json').write_text(json.dumps(p,ensure_ascii=False,indent=2),encoding='utf-8')
        start=time.perf_counter();result=await media.render('http://127.0.0.1:8766',p,out)
        elapsed=time.perf_counter()-start
        frames=media.frames_from(out);stats=media.inspect(frames)
        row={'name':name,'size':size,'wall_s':elapsed,'rtf':elapsed/(len(frames)/24),'frames':len(frames),'job':result['job'],'frame_diff_peak':stats['frame_diff_peak']}
        rows.append(row);print(tag,name,round(elapsed,3),flush=True)
        (dest/f'{tag}.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
    sheet=Image.new('RGB',(1536,len(rows)*345),'#222');d=ImageDraw.Draw(sheet)
    for i,row in enumerate(rows):
        frames=media.frames_from(dest/f'{tag}-{row["name"]}.mp4')
        for j,t in enumerate([.1,2.5,4.2]):
            im=Image.fromarray(cv2.cvtColor(frames[min(int(t*24),len(frames)-1)],cv2.COLOR_BGR2RGB))
            im.save(dest/f'{tag}-{row["name"]}-{t}.png');sheet.paste(im.resize((512,320)),(j*512,i*345+25));d.text((j*512+8,i*345+5),f'{tag}-{row["name"]} @ {t}s',fill='white')
    sheet.save(dest/f'{tag}-sheet.jpg')

if __name__=='__main__':asyncio.run(main())
