"""Three ordinary, newly generated replies; retain failures and retries."""
import asyncio, json, time
from pathlib import Path
import httpx

ROOT=Path(__file__).resolve().parents[1]
E=ROOT/'evidence/stage-profile/ordinary-q4-full'
PROMPTS=[
    '今天工作有点累，请用二十到二十五个字安慰我，只说一句完整的话。',
    '周末想在家放松，你有什么简单的建议？用二十到二十五个字，只说一句完整的话。',
    '我刚开始学画画，总觉得画得不好。用二十到二十五个字鼓励我，只说一句完整的话。',
]
async def main():
    E.mkdir(parents=True,exist_ok=True);results=[]
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8870',timeout=15,trust_env=False) as c:
        for prompt in PROMPTS:
            sid=(await c.post('/api/sessions',json={'character':'einstein'})).json()['id']
            start=time.perf_counter()
            (await c.post(f'/api/sessions/{sid}/messages',json={'text':prompt,'seed':43})).raise_for_status()
            for _ in range(700):
                d=(await c.get(f'/api/sessions/{sid}')).json()
                if d['drained'] and any(e['event'] in ('segment','error') for e in d['events']):break
                await asyncio.sleep(.15)
            d['client_wall_s']=time.perf_counter()-start;results.append(d)
            (E/'requests.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
            print([{k:e.get(k) for k in ['event','message','text','frames','attempts','request_latency_s']} for e in d['events'] if e['event'] in ('segment','error')],flush=True)
            await c.delete(f'/api/sessions/{sid}')

if __name__=='__main__':asyncio.run(main())
