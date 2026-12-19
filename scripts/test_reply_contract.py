import json,time,csv
from pathlib import Path
import httpx
from app.utterance import bounded_text,validate
R=Path('.');E=R/'evidence/reply-contract';E.mkdir(exist_ok=True)
assert bounded_text('甲。'*60)==('甲。'*50,True)
assert bounded_text('a'*101)==('',True)
c=httpx.Client(base_url='http://127.0.0.1:8870',trust_env=False,timeout=20)
sid=c.post('/api/sessions',json={'character':'einstein'}).json()['id'];base='/api/sessions/'+sid
text='今天的阳光很温暖，我们去花园散步。小鸟在树上唱歌，微风轻轻吹过。远处的山坡上，开满漂亮的小花。我们坐在树荫下，一起聊聊天。每一个平凡的日子，都有小小的快乐。今天的故事讲完了，谢谢你的陪伴。'+ '我们下次再见，祝你天天开心。'*8
c.post(base+'/messages',json={'text':text,'verbatim':True,'seed':43}).raise_for_status();seen=set();start=time.perf_counter()
try:
 while time.perf_counter()-start<180:
  s=c.get(base).json()
  for e in s['events']:
   if e['event']=='error':raise RuntimeError(e)
   if e['event']=='segment' and e['sequence'] not in seen:
    seen.add(e['sequence']);c.post(base+'/played/'+str(e['sequence']),json={});print('segment',e['sequence'],e['text'],e['frames'],round(e['total_s'],3),flush=True)
  if s['drained'] and seen:break
  time.sleep(.1)
 else:raise TimeoutError(s)
finally:c.delete(base)
segments=[e for e in s['events'] if e['event']=='segment'];assert sum(e['duration'] for e in segments)<=15;assert len(''.join(e['text'] for e in segments))<=100
for e in segments:
 p=R/'runtime'/sid/(f"{e['sequence']:04d}.wav");request=json.loads(p.with_suffix('.attempt0.request.json').read_text(encoding='utf-8'));validate(p,e['text'],request['prompt']);assert (e['frames']-5)%17==0
 try:validate(p,e['text']+'错字',request['prompt'])
 except ValueError:pass
 else:raise AssertionError('mismatch was not blocked')
assert any(e['event']=='truncated' for e in s['events'])
(E/'api-test.json').write_text(json.dumps(s,ensure_ascii=False,indent=2),encoding='utf-8');print('passed total duration',sum(e['duration'] for e in segments),'chars',sum(len(e['text']) for e in segments))
