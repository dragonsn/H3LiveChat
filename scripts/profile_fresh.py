"""Three fresh 124-frame live replies; keep cache misses/retries in the bill."""
import asyncio,json,sys,time
from pathlib import Path
import httpx
ROOT=Path(__file__).resolve().parents[1]
E=ROOT/'evidence/stage-profile'/sys.argv[1];E.mkdir(parents=True,exist_ok=True)
TEXTS=['今天的晚风十分温柔，我们一起看看远处的灯火吧。','刚泡好的茶还冒着热气，坐下来慢慢说说你的故事。','窗边的花又开了几朵，愿你今天也有一个好心情。']
async def main():
    results=[]
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8870',timeout=15,trust_env=False) as c:
        for text in TEXTS:
            sid=(await c.post('/api/sessions',json={'character':'einstein'})).json()['id']
            start=time.perf_counter()
            (await c.post(f'/api/sessions/{sid}/messages',json={'text':'请原样只回复下面这一句话，不加前后解释：'+text,'seed':43})).raise_for_status()
            for _ in range(700):
                d=(await c.get(f'/api/sessions/{sid}')).json()
                if d['drained'] and any(e['event'] in ('segment','error') for e in d['events']):break
                await asyncio.sleep(.15)
            d['client_wall_s']=time.perf_counter()-start;results.append(d)
            (E/'fresh.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
            print([{k:e.get(k) for k in ['event','message','frames','attempts','request_latency_s','tela']} for e in d['events'] if e['event'] in ('segment','error')],flush=True)
            await c.delete(f'/api/sessions/{sid}')
if __name__=='__main__':asyncio.run(main())
