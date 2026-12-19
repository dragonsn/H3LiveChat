import asyncio,json,math,time
from pathlib import Path
import httpx
E=Path(__file__).resolve().parents[1]/'evidence/first-segment'
PROMPTS=['今天有点累，陪我说说话。','你还记得我上次说去哪儿吗？','今天下雨了，你喜欢雨天吗？','我刚刚读完一本小说。','周末想出去走走，有什么想法？','我养的花终于开了。','今晚想做一顿简单的晚饭。','你觉得早起有什么好处？','我想开始每天散步。','最近学吉他有点难。','明天要见很久没见的朋友。','我今天帮同事解决了一个问题。','下班路上看到很漂亮的晚霞。','我想整理一下自己的房间。','睡前适合做些什么？','刚刚听了一首很温柔的歌。','想学一个不用太多材料的小手工。','第一次做蛋糕有点紧张。','今天没什么特别的事，就是想聊聊。','给我一句轻松的晚安祝福。']
async def main():
    results=[]
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8870',timeout=15,trust_env=False) as c:
        for i,text in enumerate(PROMPTS):
            sid=(await c.post('/api/sessions',json={'character':'einstein'})).json()['id']
            (await c.post(f'/api/sessions/{sid}/messages',json={'text':text})).raise_for_status()
            for _ in range(600):
                d=(await c.get(f'/api/sessions/{sid}')).json()
                seg=[e for e in d['events'] if e['event']=='segment']
                diag=[e for e in d['events'] if e['event'] in ('quality_diagnostic','diagnostic_error')]
                if d['drained'] and (seg and len(diag)>=len(seg) or any(e['event']=='error' for e in d['events'])):break
                await asyncio.sleep(.15)
            results.append(d);(E/'ordinary-20.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
            print(i+1,[round(e['request_latency_s'],3) for e in seg],[(e.get('quality',{}).get('reasons')) for e in diag],flush=True)
            await c.delete(f'/api/sessions/{sid}')
    lat=sorted(next(e['request_latency_s'] for e in r['events'] if e['event']=='segment') for r in results if any(e['event']=='segment' for e in r['events']))
    summary={'requests':len(results),'success':len(lat),'p50_s':lat[math.ceil(len(lat)*.5)-1],
             'p90_s':lat[math.ceil(len(lat)*.9)-1],'max_s':max(lat),'quantile':'nearest rank',
             'automatic_retry_events':sum(e['event']=='quality_retry' for r in results for e in r['events']),
             'diagnostic_flagged_requests':sum(any(e['event']=='quality_diagnostic' and e['quality']['reasons'] for e in r['events']) for r in results),
             'first_frames':[next((e['frames'] for e in r['events'] if e['event']=='segment'),None) for r in results]}
    (E/'ordinary-20-summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8');print(summary)
if __name__=='__main__':asyncio.run(main())
