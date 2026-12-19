"""3x isolated + 3x real HTTP requests, same input, 124 frames; no tuning here."""
import asyncio,json,time,sys,shutil
from pathlib import Path
import httpx,numpy as np
from app import server,latent,media,native_asr
from app.native_worker import inspect_native
ROOT=Path(__file__).resolve().parents[1]
TEXT='今天阳光很好，我们一起去公园走走，看看花朵。'
INPUT='请原样只回复下面这一句话，不加前后解释：'+TEXT
LABEL=sys.argv[1] if len(sys.argv)>1 else 'before'
E=ROOT/'evidence/stage-profile'/LABEL;E.mkdir(parents=True,exist_ok=True)
def save(name,data):(E/name).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')

async def main():
    isolated={'llm':[],'prompt':[],'render':[],'qc':[],'asr':[],'publish':[],'audio_off':[]}
    async with httpx.AsyncClient(timeout=15,trust_env=False) as client:
        save('health-start.json',(await client.get('http://127.0.0.1:8870/api/health')).json())
    for i in range(3):
        s=server.Session('einstein','');s.last_user=INPUT;s.request_at=time.time()
        await server.reply(s,INPUT)
        candidate=next((e['text'] for e in s.events if e['event']=='reply_candidate'),'')
        isolated['llm'].append({'text':candidate,'matches_control':candidate==TEXT,'trace':s.trace.export()})
        save('isolated.json',isolated);print('llm',i,round(s.trace.export()['elapsed_s'],3),repr(candidate),flush=True)
    for i in range(3):
        t=time.perf_counter();p=latent.request([TEXT],ROOT/'characters/images/einstein.png',subject='man',seed=43)
        latent.validate(p,[TEXT]);isolated['prompt'].append({'wall_s':time.perf_counter()-t})
    # These requests are identical to the normal app's render payload.
    for i in range(3):
        out=E/f'isolated-{i}.mp4';p=latent.request([TEXT],ROOT/'characters/images/einstein.png',subject='man',seed=43)
        log=ROOT/'runtime/tela.stderr.log';offset=log.stat().st_size
        r=await media.render(server.TELA,p,out)
        (E/f'isolated-{i}.log').write_bytes(log.read_bytes()[offset:]);isolated['render'].append(r)
        save('isolated.json',isolated);print('render',i,round(r['http_wall_s'],3),r['job']['tela'],flush=True)
        if r['health_after'].get('residency',{}).get('degraded_reason'):
            raise RuntimeError('Tela degraded after render; stop profiling and revert LLM offload')
    await asyncio.to_thread(native_asr.recognize,np.zeros(16000,dtype=np.float32))
    for i in range(3):
        out=E/f'isolated-{i}.mp4'
        isolated['qc'].append(await asyncio.to_thread(inspect_native,out,1))
        isolated['asr'].append(await native_asr.verify(out,[TEXT]))
        t=time.perf_counter();shutil.copyfile(out,E/f'published-{i}.mp4');isolated['publish'].append({'wall_s':time.perf_counter()-t})
    save('isolated.json',isolated)
    async with httpx.AsyncClient(base_url='http://127.0.0.1:8870',timeout=15,trust_env=False) as client:
        chains=[]
        for i in range(3):
            sid=(await client.post('/api/sessions',json={'character':'einstein'})).json()['id']
            start=time.perf_counter()
            (await client.post(f'/api/sessions/{sid}/messages',json={'text':INPUT,'seed':43})).raise_for_status()
            for _ in range(700):
                d=(await client.get(f'/api/sessions/{sid}')).json()
                if d['drained'] and any(e['event'] in ('segment','error') for e in d['events']):break
                await asyncio.sleep(.15)
            d['client_wall_s']=time.perf_counter()-start;chains.append(d);save('chain.json',chains)
            results=[{k:e.get(k) for k in ['event','message','frames','attempts','request_latency_s']} for e in d['events'] if e['event'] in ('segment','error')]
            print('chain',i,results,flush=True)
            await client.delete(f'/api/sessions/{sid}')
    # Paired audio-off diagnostic. Native audio cost overlaps DiT and decode;
    # this counterfactual delta is NOT a separately additive production stage.
    if LABEL=='before':
        for i in range(3):
            p=latent.request([TEXT],ROOT/'characters/images/einstein.png',subject='man',seed=43);p['audio']='none'
            r=await media.render(server.TELA,p,E/f'audio-off-{i}.mp4');isolated['audio_off'].append(r)
            save('isolated.json',isolated);print('audio-off',i,r['job']['tela'],flush=True)
    print('Saved',E,flush=True)

if __name__=='__main__':asyncio.run(main())
