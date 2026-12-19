"""Four real model + H3 turns. Run explicitly, never as part of the CPU tests."""
import argparse
import asyncio
from datetime import datetime
import hashlib
import json
import os
from unittest.mock import patch

import httpx
if __package__:
    from .director_state_lab import ROOT, stage
else:
    from director_state_lab import ROOT, stage

ACTOR = dict(id='studio', name='小岚', prompt_name='Lan',
             prompt_identity='a fictional adult female performer in blue sportswear and white sneakers in a bright studio',
             h3_subject='woman', image='', persona='你是虚构的成年舞者小岚，自然简短地用中文交流。')
CASES = [('持续开始跳舞', 'ongoing'), ('你好', 'keep'), ('开始跑步', 'ongoing'), ('停下', 'stop')]


async def run(dest):
    from app import conversation, director, idle, latent, server, storage, timeline
    storage.atomic_json(dest/'characters/characters.json', [ACTOR])
    s = server.Session(ACTOR['id'], '')
    server.sessions[s.id] = s
    task = asyncio.create_task(server.worker(s))
    call = conversation.call
    responses = []

    async def capture(*args, **kwargs):
        raw, timing = await call(*args, **kwargs)
        responses.append(raw)
        return raw, timing

    try:
        # No real person's likeness. The opening shot is text-to-video.
        with patch.object(latent, 'portrait_path', return_value=None), patch.object(conversation, 'call', capture):
            for i, (message, expected) in enumerate(CASES, 1):
                async with httpx.AsyncClient(trust_env=False) as client:
                    h = (await client.get(server.TELA+'/health')).json()
                if not h['ready'] or h.get('jobs_queued') or h.get('jobs_in_progress'):
                    raise RuntimeError('Engine busy, no acceptance request submitted')
                responses.clear()
                s.new_revision(s.cid, '')
                s.last_user, s.request_at = message, server.stamp()
                before = director.load()
                await server._reply(s, message)
                if not s.directed_parts:
                    raise RuntimeError([e for e in s.events if e['event']=='error'])
                shot, = [p['shot'] for p in s.directed_parts]
                print(i, message, responses, flush=True)
                assert shot['action_mode'] == expected
                async with asyncio.timeout(125):
                    while s.texts or s.active_render:
                        await asyncio.sleep(.03)
                if i not in s.pending:
                    raise RuntimeError([e for e in s.events if e['event']=='error'])
                record = director.load()
                panel = server.last_prompt(s.id, i)
                stem = s.directory/f'{i:04d}'
                payload = json.loads(stem.with_suffix('.attempt0.h3.request.json').read_text('utf8'))
                job = json.loads(stem.with_suffix('.attempt0.h3.submitted.json').read_text('utf8'))
                assert panel['prompt'] == payload['prompt'] == job['prompt']
                assert panel['state'] == record['fields'] and record['version'] == i
                _, _, successor = idle.idle_request(record, ACTOR, director.tail(record), 'breathe')
                active = record['fields'].get('active_action')
                old = before['fields'].get('active_action')
                if i == 2:
                    assert active == old
                if i == 3:
                    assert shot['conflicts_active'] and active != old
                for prompt in (panel['prompt'], successor['prompt']):
                    if i < 4:
                        assert active and active.rstrip(' .') in prompt
                    if i >= 3:
                        assert old.rstrip(' .') not in prompt
                if i == 4:
                    assert not active and 'Quiet breathing' in successor['prompt']
                source = stem.with_suffix('.attempt0.h3.mp4')
                entry = dict(user=message, model=os.environ['H3_LLM_MODEL'], responses=list(responses),
                             before=before, snapshot=record, panel=panel, successor_prompt=successor['prompt'],
                             job_id=job['job_id'], submitted_at=job['at'], source=source.relative_to(dest).as_posix(),
                             sha256=hashlib.sha256(source.read_bytes()).hexdigest())
                storage.atomic_json(dest/f'{i:02d}.json', entry)
                print('verified', source, flush=True)
                await server.played(s.id, i)
    finally:
        s.closed = True
        await task
        await asyncio.gather(*s.diagnostic_tasks)
        await director.close()
        timeline.flush()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--render', action='store_true', required=True)
    parser.parse_args()
    if not __debug__:
        parser.error('Acceptance requires Python assertions')
    os.environ.update(H3_LLM_URL='http://192.0.2.10:8081/v1', H3_LLM_MODEL='qwen3.8-flash-next-iq3_s',
                      H3_LLM_KEY_FILE=str(ROOT/'.strata_key'), H3_LLM_FALLBACK_URL='',
                      H3_TELA_URL='http://127.0.0.1:8766', H3_EXTERNAL_LLM='1', H3_SUBTITLE_REPAIR='0',
                      H3_WIDTH='320', H3_HEIGHT='512', H3_STEPS='4', H3_HEAD_FRAMES='100',
                      H3_DIALOGUE_STEPS='3', H3_CONTINUATION_STEPS='4')
    dest = ROOT/'evidence'/datetime.now().strftime('director-state-%Y%m%d-%H%M%S')
    print(dest, flush=True)
    stage(dest)
    asyncio.run(run(dest))
