"""Generate each director case once via the real application; retain all failures."""
import json,time,shutil,sys
from pathlib import Path
from datetime import datetime
import httpx,cv2

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'evidence/director'/datetime.now().strftime('%Y%m%d-%H%M%S');OUT.mkdir(parents=True)
client=httpx.Client(base_url='http://127.0.0.1:8870',timeout=40,trust_env=False)
rows=[]

def session():return client.post('/api/sessions',json={'character':'einstein'}).json()['id']
def render(sid,name,text):
 start=time.time();r=client.post(f'/api/sessions/{sid}/messages',json={'text':text,'seed':43});r.raise_for_status();revision=r.json()['revision']
 deadline=time.monotonic()+60;event=None
 while time.monotonic()<deadline:
  data=client.get(f'/api/sessions/{sid}',params={'lite':0}).json()
  events=[e for e in data['events'] if e.get('revision')==revision]
  event=next((e for e in events if e['event']=='segment'),None)
  if event or any(e['event']=='error' for e in events):break
  time.sleep(.1)
 case=OUT/name;case.mkdir();row={'case':name,'user':text,'session':sid,'revision':revision,'wall_s':time.time()-start,'events':events,'segment':event}
 if event:
  seq=event['sequence'];source=ROOT/'runtime'/sid/f'{seq:04}.mp4';shutil.copy2(source,case/'video.mp4')
  payload=json.loads((source.parent/f'{seq:04}.attempt0.h3.request.json').read_text('utf-8'));row['request']=payload
  if payload.get('first_frame'):shutil.copy2(payload['first_frame'],case/'first-frame.png')
  cap=cv2.VideoCapture(str(source));frames=[];count=int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
  for n in [0,17,35,53,71,89,107,count-1]:
   cap.set(cv2.CAP_PROP_POS_FRAMES,n);ok,f=cap.read()
   if ok:
    cv2.imwrite(str(case/f'frame-{n:03}.png'),f);f=cv2.resize(f,(448,280));cv2.putText(f,f'{n/24:.2f}s',(8,22),cv2.FONT_HERSHEY_SIMPLEX,.6,(255,255,255),1);frames.append(f)
  cap.release()
  if len(frames)==8:cv2.imwrite(str(case/'contact.jpg'),cv2.vconcat([cv2.hconcat(frames[:4]),cv2.hconcat(frames[4:])]))
  client.post(f'/api/sessions/{sid}/played/{seq}')
 row['direction']=next((e for e in events if e['event']=='direction'),None)
 (case/'case.json').write_text(json.dumps(row,ensure_ascii=False,indent=2),'utf-8');rows.append(row)
 print(name,'wall',round(row['wall_s'],3),'direction',json.dumps(row['direction'],ensure_ascii=False),'video',bool(event),flush=True)
 return row

try:
 sid=session()
 for name,text in [('01-red','换红色上衣'),('01-red-hold2','今天天气真好，陪我聊两句。'),('01-red-hold3','接着聊聊你喜欢的周末。')]:render(sid,name,text)
 client.delete('/api/sessions/'+sid)
 for name,text in [('02-turn','转个身'),('03-right-hand','举起右手'),('04-jump','跳一下'),('05-remove-hat','摘下帽子'),('06-sit','坐下'),('07-close','拉近一点'),('08-wide','拉远一点'),('09-face','怼脸特写'),('10-spoken-jump','请说：“我现在跳一下，让你看见我的好心情。”'),('11-spoken-wave','请说：“我向你挥手，祝你今天有个好心情。”'),('12-spoken-stretch','请说：“我伸个懒腰，再陪你好好聊一会儿。”')]:
  sid=session()
  if name=='05-remove-hat':render(sid,'05-hat-setup','戴上一顶蓝色帽子')
  render(sid,name,text);client.delete('/api/sessions/'+sid)
finally:
 (OUT/'results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),'utf-8');print('EVIDENCE',OUT,flush=True)
