"""Replay the LAN director's original-avatar plans through a private H3 worker."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import httpx
from regression_suite import ROOT, LIVE, sandbox, save

DEPLOYED = ROOT / 'releases/latent-20261214-live'


async def render(plans, out, seed):
    from app import conversation, director, server, timeline, postprocess, native_asr, idle
    guest = plans[0]['guest']
    session = server.Session(guest['id'], '')
    session.role_name = guest['prompt_name']
    native_asr.ROOT = DEPLOYED
    home = dict(plans[0]['fields']['world_return'], identity=guest['prompt_identity'], outfit='Orange jacket')
    director.commit(session, 0, session.cid, home, None, guest)
    session.task = asyncio.create_task(server.worker(session))
    rows = []
    postprocess.start()
    try:
        for row in plans:
            label = row['test']
            if label == 'resume':
                before = director.load(session)
                session.closed = True
                await session.task
                await asyncio.gather(*session.diagnostic_tasks)
                server.sessions.pop(session.id, None)
                timeline.flush()
                snapshot = await server.resume_session(session.id)
                session = server.sessions[snapshot['id']]
                assert snapshot['fields'] == before['fields'] and director.load(session) == before
                save(out/'resume.json', dict(fields=snapshot['fields'], version=snapshot['version'],
                                             guest=before['guest'], sequence=session.sequence))
                print('cold resume', snapshot['version'], snapshot['fields']['world'], flush=True)
                continue
            if label == 'idle':
                record = director.load(session)
                before = record['fields']
                for _ in range(6):
                    await asyncio.sleep(.6)
                    item = await idle.api_idle_runner(session, dict(version=record['version'],
                                                     parent=f'speech:{session.sequence}', beat='breathe'))
                    if isinstance(item, dict):
                        break
                assert isinstance(item, dict) and not item['audible'], item
                assert item['director_prompt']['state'] == before and director.load(session) == record
                shutil.copyfile(server.RUN/item['url'].removeprefix('/media/'), out/'idle.mp4')
                save(out/'idle.json', item)
                print('idle', item['continuity'], item['duration'], flush=True)
                await idle.set_anchor(session, item['id'], None)
                continue
            session.new_revision(session.cid, '')
            session.last_user = row['message']
            session.seed = seed
            session.request_at = server.stamp()
            session.emit('user', text=session.last_user)
            record = director.load(session)
            parts = conversation.decode(row['calls'][-1]['output'], record['fields'],
                                        entry_seconds=row.get('entry_seconds'))
            session.directed_parts, session.shot_record = parts, record
            session.texts.append((session.revision, ''))
            while session.texts or session.active_render:
                await asyncio.sleep(.1)
                if session.task.done():
                    await session.task
                    raise RuntimeError('Worker quit')
            events = [e for e in session.events if e['revision'] == session.revision]
            errors = [e for e in events if e['event'] == 'error']
            if errors:
                raise RuntimeError(errors)
            clips = [e for e in events if e['event'] == 'segment']
            assert len(clips) == len(parts) and clips[-1]['final_segment']
            state = director.load(session)
            assert state['guest'] == guest and state['fields']['identity'] == home['identity']
            if row.get('entry_seconds'):
                duration = sum(c['frames'] for c in clips) / 24
                assert row['entry_seconds'] - .55 <= duration <= row['entry_seconds'] <= 60
            elif label in ('goal', 'enter_goal'):
                assert len(clips) >= 2 and sum(c['duration'] for c in clips) <= 30
            if label == 'exit':
                assert clips[0]['handoff_input'] == 'bootstrap' and not state['fields'].get('world')
                # Return the set, without undoing the current wardrobe.
                restored = {k:v for k,v in record['fields'].items()
                            if k in director.STYLING_FIELDS and k not in director.ENVIRONMENT}
                restored.update(record['fields']['world_return'], identity=home['identity'])
                assert state['fields'] == restored
                assert director.CHAT_CAMERA in clips[0]['director_prompt']['prompt']
            if label == 'style':
                assert state['fields'] == dict(record['fields'], style=state['fields']['style'])
                assert state['fields']['style'] != record['fields'].get('style')
            for i, c in enumerate(clips, 1):
                stem = session.directory/f"{c['sequence']:04d}"
                name = f'{label}-{i}.mp4'
                shutil.copyfile(stem.with_suffix('.mp4'), out/name)
                request = json.loads(stem.with_suffix('.attempt0.h3.request.json').read_bytes())
                check = await native_asr.read_audio(out/name)
                assert not check['audio_empty']
                samples = check['samples']
                rows.append(dict(input=row['message'], file=name, guest=guest,
                                 rms=float((samples**2).mean()**.5), prompt=request['prompt'],
                                 state=c['director_prompt']['state'], text=c['text'],
                                 settings={k:request[k] for k in ('size','steps','spark','audio','seed')},
                                 **{k:c[k] for k in ('duration','frames','render_s','handoff_input','shot_version')}))
                save(out/'render.json', rows)
                print(name, c['duration'], c['handoff_input'], c['text'], flush=True)
        await asyncio.gather(*session.diagnostic_tasks)
    finally:
        session.closed = True
        session.task.cancel()
        await asyncio.gather(session.task, return_exceptions=True)
        postprocess.stop()
        timeline.flush()


async def main(args):
    plans = json.loads(args.plans.read_bytes())
    tests = {p['test']:p for p in plans}
    tests['idle'] = dict(test='idle')
    rows = [tests[k] for k in args.steps]
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/'runtime') as tmp:
        port = sandbox(Path(tmp), False)
        shutil.copyfile(DEPLOYED/'runtime/engine.json', Path(tmp)/'release/runtime/engine.json')
        os.environ.update(H3_HANDOFF_TELA=str(DEPLOYED/'bin/tela-live7-anchor.exe'),
                          H3_NVML='1', H3_BINARY_CANVAS='1', H3_EXTERNAL_LLM='1',
                          H3_EARLY_TAIL='1', H3_SUBTITLE_REPAIR='0')
        from app import engine
        engine.PORT = port
        async with httpx.AsyncClient(trust_env=False, timeout=8) as api:
            async def check_idle():
                h = (await api.get('http://127.0.0.1:8870/api/health')).raise_for_status().json()
                if h['active_sessions'] or not h['tela'].get('sleeping'):
                    raise RuntimeError('Production busy')
            await check_idle()
            print(LIVE, engine.size(), port, flush=True)
            proc = engine.launch()
            task = None
            try:
                async with asyncio.timeout(350):
                    while not (await asyncio.to_thread(engine.health, 1) or {}).get('ready'):
                        if proc.poll() is not None:
                            raise RuntimeError(engine.LOG.read_text('utf8', errors='replace')[-1000:])
                        await check_idle()
                        await asyncio.sleep(1)
                    task = asyncio.create_task(render(rows, args.out, args.seed))
                    while not task.done():
                        await check_idle()
                        await asyncio.wait([task], timeout=1)
                    await task
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait(timeout=15)
                if task and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
    clips = [Path(c['file']) for c in json.loads((args.out/'render.json').read_bytes())
             if c['file'].startswith(('goal-', 'enter_goal-')) or
             (len(rows) == 1 and c['file'].startswith('enter-'))]
    if clips:
        (args.out/'clips.txt').write_text(''.join(f'file {x.name}\n' for x in clips))
        name = 'cutscene.mp4' if len(rows)==1 and rows[0].get('entry_seconds') else 'boss.mp4'
        subprocess.run(['ffmpeg','-loglevel','error','-y','-f','concat','-i','clips.txt',
                        '-c','copy','-movflags','+faststart',name], cwd=args.out, check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--plans', type=Path, default=ROOT/'docs/world-state/verified/fighter.json')
    parser.add_argument('--out', type=Path, default=ROOT/'runtime/world-render')
    parser.add_argument('--steps', nargs='+', default=['enter','goal','style','exit'])
    parser.add_argument('--seed', type=int, default=1356)
    asyncio.run(main(parser.parse_args()))
