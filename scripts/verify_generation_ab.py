"""Hold the reference, prompt, seed, time window and startup settings fixed."""
import asyncio
import hashlib
import json

import httpx
import verify_generation_options as test


async def main():
    test.stage()
    from app import engine, media
    sample=next(r for r in json.loads((test.OUT/'gpu.json').read_bytes()) if r['path']=='reference_idle')
    src=test.ROOT/sample['raw'].replace('.raw.mp4','.request.json')
    payload=json.loads(src.read_bytes())
    base={k:v for k,v in payload.items() if k not in engine.DEBUG_KEYS}
    rows=[]
    async with httpx.AsyncClient(base_url=test.WEB,trust_env=False,timeout=20) as http:
        health=(await http.get('/api/health')).raise_for_status().json()
        assert health['active_sessions']==0 and health['tela'].get('sleeping')
        own=(await http.post('/api/sessions',json={})).raise_for_status().json()
        try:
            async with asyncio.timeout(130):
                while not (await http.get('/api/engine/generation')).raise_for_status().json()['ready']:
                    await asyncio.sleep(.7)
            for name,change in [('base',{}),('repeat',{}),('sampler',dict(sampler='euler_ancestral')),
                                ('reuse',dict(step_cache='reuse')),('ref',dict(ref_cache='on')),
                                ('tea',dict(step_cache='tea'))]:
                assert (await http.get('/api/health')).raise_for_status().json()['active_sessions']==1
                options=engine.generation_options(engine.save({'debug':dict(steps=6,**change)})['debug'])
                start=test.LOG.stat().st_size
                out=test.TEST/'runtime'/(name+'.mp4')
                result=await media.render('http://127.0.0.1:8766',base|options,out)
                with test.LOG.open('rb') as log:
                    log.seek(start)
                    lines=log.read().decode('utf8','replace').splitlines()
                sent=json.loads(out.with_suffix('.submitted.json').read_bytes())
                assert sent['generation']==options
                tail=result['tail_bytes']
                raw=tail[8+int.from_bytes(tail[:8],'little'):]
                row=dict(name=name,submitted=sent,seed=payload['seed'],sha256=hashlib.sha256(raw).hexdigest(),
                         native=[x for x in lines if x.startswith(('[tela:perf]','schedule source=','step_cache '))])
                rows.append(row)
                print(name,row['sha256'],row['native'][-1][:170],flush=True)
                (test.OUT/'ab.json').write_text(json.dumps(rows,indent=2),'utf8')
            assert rows[0]['sha256']==rows[1]['sha256']
            assert all(row['sha256']!=rows[0]['sha256'] for row in rows[2:])
        finally:
            (await http.delete('/api/sessions/'+own['id'],params=dict(attachment=own['attachment']))).raise_for_status()

if __name__=='__main__':
    asyncio.run(main())
