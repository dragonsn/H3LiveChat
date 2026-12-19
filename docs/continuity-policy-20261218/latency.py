"""Replay conversation.prepare with fixed responses. No provider requests or GPU access."""
import asyncio, hashlib, json, sys, tempfile, time
from pathlib import Path
from unittest.mock import patch
import numpy as np

root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'scripts'))
from regression_suite import sandbox

async def run(folder):
    sandbox(folder,False)
    from app import director, conversation, server
    from test_world_state import GAME, shot, plan
    s=server.Session(director.PRESET,'')
    s.language=s.ui_language='zh'
    fields=director.initial_fields(director.CATALOG[s.cid])
    director.transition(fields,GAME)
    director.commit(s,0,s.cid,fields,None)
    calls={}
    cases=[('你好呀',shot()),('你开始一直跳舞',shot(action_mode='ongoing',action='Dance.')),
           ('坐下',shot(action_mode='once',action='Sit down.',changes=[dict(field='pose',value='Seated.')])),
           ('镜头往左',shot(camera='Pan left.')),('换一件外套',shot(changes=[dict(field='outfit',value='Green coat.')])),
           ('维持画风',shot(changes=[dict(field='style',value=GAME['style'])]))]
    results=[]
    async def call(messages,url,trace,**kwargs):
        assert len(messages)==2,(message,messages[-1])
        if message not in calls:
            raw=json.dumps([messages,kwargs.get('schema',conversation.SCHEMA)],ensure_ascii=False).encode()
            calls[message]=dict(sha256=hashlib.sha256(raw).hexdigest(),bytes=len(raw))
        return response,{}
    with patch.object(conversation,'call',call):
        for i in range(110):
            for message,cmd in cases:
                response=json.dumps(plan(dict(op='keep'),cmd))
                start=time.perf_counter()
                result=await conversation.prepare(s,message,'offline',None)
                ms=(time.perf_counter()-start)*1000
                assert result['timing']['model_calls']==1
                if i>=10:results.append(ms)
    summary=dict(n=len(results),p50_ms=round(float(np.median(results)),4),
                 p95_ms=round(float(np.percentile(results,95)),4),calls_per_turn=1,requests=calls)
    Path(sys.argv[1]).write_text(json.dumps(summary,indent=2,ensure_ascii=False),encoding='utf8')
    print(summary['n'],summary['p50_ms'],summary['p95_ms'])

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:asyncio.run(run(Path(tmp)))


