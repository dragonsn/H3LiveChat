"""New backend in an isolated process, actual model/Tela, no service restart."""
import asyncio,json,os,time,shutil
from pathlib import Path
from scripts.pipeline_lab import configuration
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'evidence/unified-contract'/os.getenv('H3_ACTION_LABEL','04-actions')
CASES=[('01-red','换红色上衣'),('02-turn','转个身'),('03-right-hand','举起右手'),
 ('04-jump','跳一下'),('05-remove-hat','摘下帽子'),('06-sit','坐下'),('07-close','拉近一点'),
 ('08-wide','拉远一点'),('09-face','怼脸特写'),('10-spoken-jump','请说：“我现在跳一下，让你看见我的好心情。”'),
 ('11-spoken-wave','请说：“我向你挥手，祝你今天有个好心情。”'),
 ('12-spoken-stretch','请说：“我伸个懒腰，再陪你好好聊一会儿。”')]

def extract(video,folder):
 import cv2
 cap=cv2.VideoCapture(str(video));count=int(cap.get(cv2.CAP_PROP_FRAME_COUNT));frames=[]
 for n in [round(i*(count-1)/7) for i in range(8)]:
  cap.set(cv2.CAP_PROP_POS_FRAMES,n);ok,f=cap.read()
  if not ok:continue
  cv2.imwrite(str(folder/f'frame-{n:03}.png'),f)
  cv2.putText(f,f'{n/24:.2f}s',(8,22),cv2.FONT_HERSHEY_SIMPLEX,.6,(255,255,255),1);frames.append(f)
 cap.release()
 if len(frames)==8:cv2.imwrite(str(folder/'contact.jpg'),cv2.vconcat([cv2.hconcat(frames[:4]),cv2.hconcat(frames[4:])]))

async def main():
 configuration();OUT.mkdir(parents=True,exist_ok=False);os.environ['H3_PIPELINE_TIMELINE']=str(OUT/'pipeline_timeline.jsonl')
 from app import server,providers,timeline,native_asr
 import numpy as np
 await asyncio.to_thread(native_asr.recognize,np.zeros(16000,dtype=np.float32))
 watch=asyncio.create_task(server.guard.watch());rows=[];sessions=[]
 async def render(s,name,text):
  folder=OUT/name;folder.mkdir(exist_ok=True);start=time.time()
  response=await server.message(s.id,server.Message(text=text,seed=43));rev=response['revision'];deadline=time.monotonic()+50
  while time.monotonic()<deadline:
   events=[e for e in s.events if e['revision']==rev]
   seg=[e for e in events if e['event']=='segment']
   if seg or any(e['event']=='error' for e in events):break
   await asyncio.sleep(.02)
  row={'case':name,'user':text,'session':s.id,'revision':rev,'wall_s':time.time()-start,'events':events,'segment':seg[0] if seg else None}
  if seg:
   e=seg[0];stem=s.directory/f"{e['sequence']:04}";source=stem.with_suffix('.mp4')
   shutil.copy2(source,folder/'video.mp4');payload=json.loads(stem.with_suffix('.attempt0.h3.request.json').read_text('utf-8'));row['request']=payload
   shutil.copy2(payload['first_frame'],folder/'first-frame.png');await asyncio.to_thread(extract,source,folder)
   await server.played(s.id,e['sequence'])
  row['joint']=next((e for e in events if e['event']=='unified_contract'),None)
  (folder/'case.json').write_text(json.dumps(row,ensure_ascii=False,indent=2),'utf-8');rows.append(row)
  (OUT/'results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),'utf-8')
  print(name,round(row['wall_s'],3),'video',bool(seg),'calls',row['joint']['model_calls'] if row['joint'] else None,flush=True)
  # No render retry. Wait for the worker to finish this turn before another turn.
  while s.active_render:await asyncio.sleep(.02)
  return row
 try:
  selected=os.getenv('H3_CASES','').split(',')
  for name,text in CASES:
   if selected!=[''] and name not in selected:continue
   new=await server.create_session(server.NewSession(character='einstein'));s=server.sessions[new['id']];sessions.append(s)
   if name=='05-remove-hat':await render(s,'05-hat-setup','戴上一顶蓝色帽子')
   await render(s,name,text)
   if name=='01-red':
    await render(s,'01-red-hold2','今天天气真好，陪我聊两句。')
    await render(s,'01-red-hold3','接着聊聊你喜欢的周末。')
   s.closed=True;await s.task
   if s.diagnostic_tasks:await asyncio.gather(*s.diagnostic_tasks)
 finally:
  for s in sessions:
   s.closed=True
   if s.task:await s.task
  watch.cancel()
  try:await watch
  except asyncio.CancelledError:pass
  await providers.close();await asyncio.to_thread(timeline.flush)

if __name__=='__main__':asyncio.run(main())
