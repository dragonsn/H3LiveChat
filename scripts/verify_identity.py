"""Probe a real director or replay its JSON. Stop the native worker before GPU access."""
import asyncio
import hashlib
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from measure_camera import ROOT, LIVE, configure

OUT = ROOT / 'docs/identity'


async def probe(label, messages, *, force_fallback=False, default_language=False):
    from app import conversation, director, engine, handoff, idle, native_worker, server, timeline
    real = conversation._call_once
    path = OUT / (label+'.json')
    saved = json.loads(path.read_bytes()) if '--replay' in sys.argv else None

    async def record(*args, **kwargs):
        if saved:
            call = saved[len(rows)]['calls'][len(calls)]
            calls.append(call)
            return json.dumps(call['output'], ensure_ascii=False), {}
        if force_fallback and args[1] == server.LLM:
            raise ConnectionError('Simulated primary outage for fallback test')
        raw, timing = await real(*args, **kwargs)
        calls.append(dict(model=args[3], output=json.loads(raw), seconds=timing['total_s']))
        return raw, timing

    # Capture the head in the session directory even for multi-window replies.
    with TemporaryDirectory() as temp, patch.dict(os.environ, H3_PUBLISH_OVERLAP='0'), \
            patch.object(conversation, '_call_once', record), \
            patch.object(server, 'RUN', Path(temp)/'runtime'), patch.object(director,'ROOT',Path(temp)), \
            patch.object(timeline,'append'), patch.object(timeline,'emit'), \
            patch.object(native_worker.guard, 'ensure', side_effect=asyncio.CancelledError), \
            patch.object(native_worker.media,'render', side_effect=AssertionError('No rendering')) as render, \
            patch.object(handoff, 'context_path', return_value=Path(temp)/'placeholder') as context:
        # Only test the transition to the latent prompt. No image or latent is generated.
        server.RUN.mkdir()
        context.return_value.write_bytes(b'placeholder')
        s = server.Session(director.PRESET, '')
        if not default_language:
            s.language, s.ui_language, s.preference = 'zh', 'zh', None
        rows = []
        for message in messages:
            calls = []
            s.new_revision(s.cid, '')
            s.seed = 43
            result = await conversation.prepare(s, message, server.LLM, s.trace)
            s.shot_record, s.directed_parts = result['record'], result['parts']
            # Probe the head request. Longer greetings can span multiple windows
            # without changing the persistent shot state.
            assert all(p['shot']['fields'] == s.directed_parts[0]['shot']['fields'] for p in s.directed_parts)
            shot = s.directed_parts[0]['shot']
            s.texts.append((s.revision,result['text']))
            try:
                await asyncio.wait_for(native_worker.worker(s), 3)
            except asyncio.CancelledError:
                pass
            render.assert_not_called()
            payload = json.loads((s.directory/f'{s.sequence:04d}.attempt0.h3.request.json').read_bytes())
            if '_context' in payload:
                payload['_context'] = 'placeholder'
            guest = result['record'].get('guest')
            s.cid = result['record']['preset']
            profile = guest or director.CATALOG[s.cid]
            anchor = s.directory/'tail.png'
            anchor.touch()
            anchor.with_suffix('.handoff').write_text(json.dumps(dict(kind='latent', size=engine.size(),
                sha256=hashlib.sha256(context.return_value.read_bytes()).hexdigest())))
            plan = director.commit(s, result['record']['version'], s.cid, shot['fields'], anchor, guest)
            _, _, rest = idle.idle_request(plan, profile, anchor, None)
            handoff.condition(rest, anchor, 'latent')
            rows.append(dict(input=message, calls=calls, state=plan['fields'], windows=len(result['parts']), assembled=[payload],
                             idle_prompt=rest['prompt'], rendered=False, simulated_tail=True,
                             simulated_primary_outage=force_fallback))
            path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), 'utf8')
            print(message, calls[-1]['model'], payload['prompt'], flush=True)
            assert plan['fields']['identity'] in payload['prompt']
            noun = 'character' if profile['h3_subject'] == 'character' else 'person'
            assert rest['prompt'].startswith(f'The same {noun}. '+plan['fields']['identity'])
            s.apply_language(result['language'])
            s.history_version = plan['version']
            s.history.extend([dict(role='user', content=message),dict(role='assistant',content=result['text'])])
        return rows


async def main():
    configure(Path(os.getenv('H3_TEST_RELEASE', LIVE)))
    from app import providers
    OUT.mkdir(exist_ok=True)
    try:
        await probe('shen-yunqi', ['变成原创演员沈云栖（Shen Yunqi）', '相机拉近', '说日语', '你死了'])
        await probe('pig', ['变成一头猪'])
    finally:
        await providers.close()


if __name__ == '__main__':
    asyncio.run(main())

