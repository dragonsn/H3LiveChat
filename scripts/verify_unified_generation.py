"""Smoke-test the deployed release in a disposable directory using a dedicated 8870 warm-up session.
Only the test's own attachment is closed. No POSTs to settings or third-party services.
"""
import asyncio
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sys
import time
import httpx

ROOT=Path(__file__).resolve().parents[1]
LIVE=ROOT/'releases/latent-20261214-live'
OUT=ROOT/'docs/unified-generation'
TEST=ROOT/'runtime'/('unified-smoke-'+time.strftime('%Y%m%d-%H%M%S'))
LOG=LIVE/'runtime/tela-current.log'
WEB='http://127.0.0.1:8870'
SPARK=dict(spark='on',spark_min_rows=4096,spark_topk=.2,spark_warmup=.2)
def read(path):
    return json.loads(path.read_bytes())

def stage():
    for f in read(OUT/'files.json')['files']:
        assert hashlib.sha256((LIVE/f['name']).read_bytes()).hexdigest().upper()==f['after']
    TEST.mkdir()
    for folder in ('static','runtime','characters/motion'):
        (TEST/folder).mkdir(parents=True)
    shutil.copytree(LIVE/'app',TEST/'app',ignore=shutil.ignore_patterns('__pycache__','*.bak*'))
    for name in ('characters/characters.json','characters/idle-beats.json','runtime/engine.json'):
        shutil.copyfile(LIVE/name,TEST/name)
    sys.path.insert(0,str(TEST))
    # Attach to the engine owned by Web. This test worker never manages the local listener.
    os.environ.update(H3_EXTERNAL_LLM='1',H3_TELA_URL='http://localhost:8766',H3_HANDOFF='latent',
        H3_SAMPLER='euler_ancestral',H3_HEAD_FRAMES='100',H3_NVML='1',H3_CPU_PARTITION='0',
        H3_POSTPROCESS='1',H3_BINARY_CANVAS='1',H3_EARLY_TAIL='1',H3_SUBTITLE_REPAIR='0')
    logging.basicConfig(level=logging.INFO)
    logging.getLogger('httpx').setLevel(logging.WARNING)

async def probe(http):
    from app import server, director, native_worker, idle, engine, media, dialogue, lifecycle, postprocess, timeline
    assert not lifecycle.LOCAL and server.ROOT==TEST and engine.active_spark==SPARK
    assert engine.size()=='384x640'
    guest=director.guest_profile(dict(name='Rin',persona='A friendly fictional adult botanist.',
        identity='Rin, a fictional adult botanist',visual='An oval face, brown eyes and short curly brown hair.'))
    fields=dict(director.initial_fields(guest),outfit='A green linen jacket.',scene='Sunlit greenhouse, medium close-up.')
    s=server.Session(guest['id'],'')
    s.seed=49
    assert s.debug['steps']==8 and not set(SPARK)&s.debug.keys()
    director.commit(s,0,s.cid,fields,None,guest)
    server.sessions[s.id]=s
    rows=[]
    original=media.render

    async def capture(*a,**kw):
        health=(await http.get('/api/health')).raise_for_status().json()
        if health['active_sessions']!=1:
            raise RuntimeError('Another session is active, yielding')
        payload,out=a[1:3]
        label=labels.pop(0)
        req={k:payload.get(k) for k in ('steps','frames','size','audio','sampler',*SPARK)}
        start=LOG.stat().st_size
        result=await original(*a,**kw)
        with LOG.open('rb') as log:
            log.seek(start)
            lines=log.read().decode('utf8','replace').splitlines()
        native=[line for line in lines if line.startswith(('schedule source=', 'inpaint mode=', 'render ·','[tela:perf]'))]
        sent=read(out.with_suffix('.submitted.json'))
        detail=result['job']['tela']
        samples=detail['attention_steps']
        row=dict(path=label,request=req,submitted=sent,native_log=native,attention=detail['attention'],samples=samples)
        rows.append(row)
        (OUT/'gpu.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),'utf8')
        print(label,sent['job_id'],req,'sparse',detail['attention']['sparse_steps'],flush=True)
        assert req['steps']==sent['steps']==8 and req['size']=='384x640'
        assert sent['attention']==SPARK and all(req[k]==v for k,v in SPARK.items())
        assert sent['job_id']==result['job']['id'] and any(re.search(r'\bsteps=8\b',x) for x in native)
        assert samples and any(x['sparse'] for x in samples)
        assert all(x['steps']==8 and x['min_rows']==4096 and abs(x['topk']-.2)<1e-5
                   and abs(x['warmup']-.2)<1e-5 for x in samples)
        return result

    async def speak(text,silent=False):
        s.new_revision(s.cid,'')
        s.request_at=server.stamp()
        s.shot_record=director.load(s)
        shot=dialogue.continuation(s.shot_record['fields'])
        if silent:
            shot.update(action_mode='silence')
            shot['fields'].update(active_action='Remain silent with relaxed closed lips.',active_action_silent=True)
        s.directed_parts=[dict(text=text,shot=shot)]
        s.texts.append((s.revision,text))
        async with asyncio.timeout(120):
            while s.texts or s.active_render:
                await asyncio.sleep(.05)
                if task.done():await task
        for event in s.events:
            if event['event']=='error':raise RuntimeError(event)
        assert s.sequence in s.pending
        await server.played(s.id,s.sequence)

    async def rest():
        for _ in range(12):
            await asyncio.sleep(.45)
            result=await idle.api_idle_runner(s,dict(version=director.load(s)['version'],beat='breathe'))
            if isinstance(result,dict):
                assert result['director_prompt']['steps']==8
                return
            if not labels or labels[0] not in ('idle','idle_continuation'):break
        raise RuntimeError('Idle not published, see '+str(idle.CACHE/'events.jsonl'))

    labels=['dialogue','dialogue_continuation','idle_continuation','silence','idle']
    postprocess.start()
    media.render=capture
    task=asyncio.create_task(native_worker.worker(s))
    try:
        await speak('你好，很高兴见到你。')
        await speak('今天的阳光很温暖。')
        await rest()
        await speak('',True)
        # Supply an initial beat and fallback still for this test-only guest.
        # Use its own unprocessed frame, without a latent sidecar.
        path=TEST/'characters/idle-beats.json'
        path.write_text(json.dumps({s.cid:[dict(id='breathe',visual='Quiet breathing, soft blinks.',audible=False)]}),'utf8')
        record=director.load(s)
        folder=idle.CACHE/s.cid
        folder.mkdir(exist_ok=True)
        shutil.copyfile(director.tail(record),folder/f'fallback-{engine.size()}-breathe.png')
        director.commit(s,record['version'],s.cid,fields,None,guest)
        await rest()
        assert not labels and [r['submitted']['canvas'] for r in rows]==[False,True,True,True,False]
        assert [r['request']['audio'] for r in rows]==['generate','generate','none','none','generate']
        print('PASS dialogue, chained dialogue, continued idle, silence and initial idle')
    finally:
        task.cancel()
        await asyncio.gather(task,*s.diagnostic_tasks,return_exceptions=True)
        postprocess.stop()
        timeline.flush()

async def main():
    async with httpx.AsyncClient(base_url=WEB,trust_env=False,timeout=15) as http:
        h=(await http.get('/api/health')).raise_for_status().json()
        assert h['active_sessions']==0 and h['tela'].get('sleeping')
        stage()
        start=LOG.stat().st_size
        own=(await http.post('/api/sessions',json={})).raise_for_status().json()
        try:
            async with asyncio.timeout(135):
                while True:
                    status=(await http.get('/api/engine/generation')).raise_for_status().json()
                    if status['ready']:break
                    await asyncio.sleep(.6)
            print('8870',status,flush=True)
            assert status['spark']==dict(source='startup',values=SPARK,pending=False)
            debug=(await http.get('/api/sessions/'+own['id']+'/debug')).raise_for_status().json()
            assert debug['applied']['steps']==8 and not debug['applied'].keys()&SPARK.keys()
            await probe(http)
        finally:
            res=await http.delete('/api/sessions/'+own['id'],params=dict(attachment=own['attachment']))
            print('test attachment closed',res.raise_for_status().json(),flush=True)
            with LOG.open('rb') as log:
                log.seek(start)
                lines=log.read().decode('utf8','replace').splitlines()
            excerpt=[line for line in lines if re.search(r'attention\s+Spark fidelity|^schedule source=|^inpaint mode=|^render ·',line)]
            (OUT/'tela.txt').write_text('\n'.join(excerpt)+'\n','utf8')
        banner=next(line for line in excerpt if re.search(r'attention\s+Spark fidelity',line))
        print('PASS Tela banner',banner)

if __name__=='__main__':
    asyncio.run(main())
