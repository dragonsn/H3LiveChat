"""Exercise isolated settings and workers against the real Web-owned Tela instance.
Run only when 8870 is idle. Never write the production config or director state.
"""
import asyncio
import json
import os
from pathlib import Path
import shutil
import sys
import time
import httpx

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT/'releases/latent-20261214-live'
SRC = Path(os.getenv('H3_TEST_RELEASE', LIVE))
TEST = ROOT/'runtime'/('options-smoke-'+time.strftime('%Y%m%d-%H%M%S'))
OUT = ROOT/'docs/generation-options'
LOG = LIVE/'runtime/tela-current.log'
WEB = 'http://127.0.0.1:8870'
rows = []


def stage():
    for folder in ('static','runtime','characters/motion'):
        (TEST/folder).mkdir(parents=True)
    shutil.copytree(SRC/'app',TEST/'app',ignore=shutil.ignore_patterns('__pycache__','*.bak*'))
    for file in ('characters/characters.json','characters/idle-beats.json','runtime/engine.json'):
        shutil.copyfile(LIVE/file, TEST/file)
    sys.path.insert(0,str(TEST))
    os.environ.update(H3_EXTERNAL_LLM='1', H3_TELA_URL='http://localhost:8766', H3_HANDOFF='latent',
        H3_HEAD_FRAMES='100', H3_NVML='1', H3_CPU_PARTITION='0', H3_POSTPROCESS='1',
        H3_BINARY_CANVAS='1', H3_EARLY_TAIL='1', H3_SUBTITLE_REPAIR='0', H3_WINDOW_MODE='chain124')
    OUT.mkdir(exist_ok=True)
    print(TEST,flush=True)


async def probe(http, restart):
    from app import server, director, native_worker, idle, engine, media, dialogue, lifecycle, postprocess, timeline
    assert not lifecycle.LOCAL and server.ROOT==TEST and engine.CONF==TEST/'runtime/engine.json'
    engine.activate(engine.load())
    guest=director.guest_profile(dict(name='Rin',persona='A friendly fictional adult botanist.',
        identity='Rin, a fictional adult botanist',visual='An oval face, brown eyes and short curly brown hair.'))
    fields=dict(director.initial_fields(guest),outfit='A green linen jacket.',scene='Sunlit greenhouse, medium close-up.')
    s=server.Session(guest['id'],'')
    director.commit(s,0,s.cid,fields,None,guest)
    server.sessions[s.id]=s
    original=media.render
    custom=dict(steps=5,sampler='euler_ancestral',step_cache='reuse',ref_cache='on',crf=23,swiglu_quant='off')

    async def capture(*a,**kw):
        health=(await http.get('/api/health')).raise_for_status().json()
        if health['active_sessions']!=1:
            raise RuntimeError('Another session is active, yielding')
        payload,out=a[1:3]
        start=LOG.stat().st_size
        result=await original(*a,**kw)
        with LOG.open('rb') as log:
            log.seek(start)
            lines=log.read().decode('utf8','replace').splitlines()
        native=[line for line in lines if line.startswith(('schedule source=', 'inpaint mode=', 'render ·','[tela:perf]','cache ','step_cache '))]
        sent=json.loads(out.with_suffix('.submitted.json').read_bytes())
        assert sent['generation']==engine.generation_options(s.debug)
        assert sent['attention']==engine.active_spark
        assert sent['job_id']==result['job']['id']
        assert any(f"steps={sent['steps']} " in x for x in native),native
        assert all(x['steps']==sent['steps'] for x in result['job']['tela']['attention_steps'])
        row=dict(path=label,submitted=sent,native_log=native,raw_bytes=out.stat().st_size,
                 raw=out.relative_to(ROOT).as_posix(),job=result['job'])
        rows.append(row)
        print(label, sent['job_id'],sent['generation'],row['raw_bytes'],flush=True)
        return result

    async def render(name,options,text='你好，很高兴见到你。'):
        nonlocal label
        label=name
        if options is not None:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app),base_url='http://test') as api:
                resp=(await api.post('/api/engine/config',json={'debug':options})).raise_for_status().json()
                assert s.debug==resp['config']['debug']==engine.validate_debug(options)
        else:
            assert s.debug==custom,s.debug
        if name in ('idle','reference_idle'):
            for _ in range(15):
                await asyncio.sleep(.45)
                event=await idle.api_idle_runner(s,dict(version=director.load(s)['version'],beat='breathe'))
                if isinstance(event,dict):break
            else:raise RuntimeError((idle.CACHE/'events.jsonl').read_text('utf8')[-1100:])
            final=idle.CACHE/s.cid/(event['id']+'.mp4')
        else:
            s.new_revision(s.cid,'')
            s.request_at=server.stamp()
            s.seed=49
            s.shot_record=director.load(s)
            shot=dialogue.continuation(s.shot_record['fields'])
            if not text:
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
            event=next(e for e in reversed(s.events) if e['event']=='segment')
            final=s.directory/Path(event['url']).name
            await server.played(s.id,s.sequence)
        assert event['crf']==rows[-1]['submitted']['generation']['crf']
        rows[-1].update(final=final.relative_to(ROOT).as_posix(),final_bytes=final.stat().st_size,
                        published_crf=event['crf'],frames=event['frames'],duration=event['duration'])
        (OUT/'gpu.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),'utf8')

    label=''
    media.render=capture
    postprocess.start()
    task=asyncio.create_task(native_worker.worker(s))
    try:
        if restart:
            await render('after_restart',None)
            await render('cleared',dict.fromkeys(custom,''))
        else:
            await render('default',{})
            await render('overrides',custom)
            await render('idle',dict(steps=4,sampler='euler',step_cache='tea',ref_cache='on',crf=20,swiglu_quant='on'))
            await render('silence',{'steps':4,'crf':24,'cfg':1.2,'prompt-neg':'blurry, faded colors'},'')
            # Bootstrap with the test guest's own still, without a latent sidecar.
            path=TEST/'characters/idle-beats.json'
            path.write_text(json.dumps({s.cid:[dict(id='breathe',visual='Quiet breathing, soft blinks.',audible=False)]}),'utf8')
            record=director.load(s)
            folder=idle.CACHE/s.cid
            folder.mkdir(exist_ok=True)
            shutil.copyfile(director.tail(record),folder/f'fallback-{engine.size()}-breathe.png')
            director.commit(s,record['version'],s.cid,fields,None,guest)
            await render('reference_idle',custom)
    finally:
        task.cancel()
        await asyncio.gather(task,*s.diagnostic_tasks,return_exceptions=True)
        media.render=original
        postprocess.stop()
        timeline.flush()
        server.sessions.pop(s.id,None)


async def main():
    stage()
    async with httpx.AsyncClient(base_url=WEB,trust_env=False,timeout=25) as http:
        for restart in (False,True):
            h=(await http.get('/api/health')).raise_for_status().json()
            assert h['active_sessions']==0 and h['tela'].get('sleeping'),h['active_sessions']
            own=(await http.post('/api/sessions',json={})).raise_for_status().json()
            try:
                async with asyncio.timeout(135):
                    while True:
                        status=(await http.get('/api/engine/generation')).raise_for_status().json()
                        if status['ready']:break
                        await asyncio.sleep(.7)
                pid=(await http.get('/api/engine')).raise_for_status().json()['pid']
                if restart:assert pid!=previous
                previous=pid
                print('8870 ready',pid,status,flush=True)
                await probe(http,restart)
            finally:
                res=await http.delete('/api/sessions/'+own['id'],params=dict(attachment=own['attachment']))
                print('test attachment closed',res.raise_for_status().json(),flush=True)

if __name__=='__main__':
    asyncio.run(main())
