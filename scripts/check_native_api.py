"""Uncached dialogue and actual LLM path measurements; serialized GPU requests."""
import json,time,httpx
from pathlib import Path
E=Path(__file__).resolve().parents[1]/'evidence/latent-ab'
CASES=[('fresh-verbatim','今天我们一起整理书架，把喜欢的故事放在最上面。窗外的天气渐渐暖和，我们可以坐在阳台上看书。读完之后记下自己的想法，明天再慢慢分享给朋友。',True),
       ('llm','今天心情有点紧张，可以鼓励我一下吗？',False)]
with httpx.Client(base_url='http://127.0.0.1:8870',timeout=10,trust_env=False) as c:
    for name,text,verbatim in CASES:
        sid=c.post('/api/sessions',json={'character':'einstein'}).json()['id']
        start=time.perf_counter()
        c.post(f'/api/sessions/{sid}/messages',json={'text':text,'verbatim':verbatim,'seed':43}).raise_for_status()
        for _ in range(500):
            d=c.get(f'/api/sessions/{sid}').json()
            if d['drained'] and any(e['event'] in ('segment','error') for e in d['events']):break
            time.sleep(.2)
        d['client_wall_s']=time.perf_counter()-start
        (E/f'api-{name}.json').write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8')
        print(name,json.dumps([{k:e.get(k) for k in ('event','message','text','total_s','request_latency_s','attempts','asr_s','qc_s')} for e in d['events'] if e['event'] in ('segment','error')],ensure_ascii=False),flush=True)
        c.delete(f'/api/sessions/{sid}')
