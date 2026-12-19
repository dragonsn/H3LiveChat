"""Record real director JSON and H3 text, stopping before media generation."""
import argparse
import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from measure_camera import LIVE, ROOT, configure
import verify_identity as verify

CASES = {
    '原创画家林月岚（Lin Yuelan）': ('Lin Yuelan', None),
    '原创厨师吴霖舟（Wu Linzhou）': ('Wu Linzhou', None),
    '爱因斯坦': ('Albert Einstein', 'einstein'),
}


async def main(args):
    configure(Path(os.getenv('H3_TEST_RELEASE', LIVE)))
    os.environ.update(H3_DIALOGUE_STEPS='3', H3_CONTINUATION_STEPS='4')
    from app import director, providers
    verify.OUT = (args.output_dir or ROOT / 'docs/guest-visual') / args.phase / args.route
    verify.OUT.mkdir(parents=True, exist_ok=True)
    fallback = args.route == 'fallback'
    model = os.environ['H3_LLM_FALLBACK_MODEL' if fallback else 'H3_LLM_MODEL']
    failures = []
    try:
        for name, (english, preset) in CASES.items():
            if args.names and name not in args.names:
                continue
            if (args.phase == 'catalog') != bool(preset):
                continue
            turns = ['变成一头猪，叫一声。', f'换成{name}。']
            if args.phase != 'before':
                turns += ['切换成日剧风格，换到温暖室内。', '换件蓝色衬衫。']
            try:
                label = english.replace(' ', '-')
                with TemporaryDirectory() as tmp:
                    path = verify.OUT / (label + '.json')
                    with patch.object(verify, 'OUT', Path(tmp)):
                        copy = verify.OUT / path.name
                        if args.replay:
                            copy.write_bytes(path.read_bytes())
                            data = json.loads(copy.read_bytes())
                            assert [r['input'] for r in data] == turns
                            assert all(r['simulated_primary_outage'] == fallback for r in data)
                        rows = await verify.probe(label, turns, force_fallback=fallback)
                        if not args.replay:
                            path.write_bytes(copy.read_bytes())
                assert all(c['model'] == model for row in rows for c in row['calls']), 'wrong provider'
                assert 'pig' in rows[0]['state']['identity'].lower()
                role = rows[1]['calls'][-1]['output']['role']
                if args.phase == 'catalog':
                    assert role['target'] == preset, role
                    prefix = director.CATALOG[preset]['prompt_identity'] + '.'
                else:
                    assert role['target'] == 'guest', role
                    guest = director.guest_profile(role)
                    assert guest['prompt_identity'].startswith(english + ','), role
                    assert guest['visual'], role
                    if args.phase == 'final':
                        assert role['identity'].strip(' .') == guest['prompt_identity'], role
                        assert role['visual'].strip(' .') == guest['visual'], role
                        assert all(r['calls'][-1]['output']['role']['target'] == 'keep' for r in rows[2:])
                    prefix = guest['prompt_identity'] + '. ' + guest['visual'] + '.'
                for row in rows[1:]:
                    assert row['state']['identity'] == rows[1]['state']['identity']
                    for prompt in (row['assembled'][0]['prompt'], row['idle_prompt']):
                        assert prompt.count(prefix) == 1, prompt
                if args.phase != 'before':
                    look, shirt = (row['state'] for row in rows[2:])
                    assert 'japan' in look['style'].lower() and 'warm' in str(look).lower(), look
                    assert look['scene'] and 'blue' in shirt['outfit'].lower(), shirt
                    assert shirt == dict(look, outfit=shirt['outfit']), shirt
                    if args.replay:
                        for stored, actual in zip(data, rows):
                            assert stored['assembled'][0]['prompt'] == actual['assembled'][0]['prompt']
                            assert stored['idle_prompt'] == actual['idle_prompt']
                        if args.phase == 'final':
                            await reconnect(guest, shirt)
                print('PASS', args.route, name, flush=True)
            except Exception as exc:
                failures.append(name)
                print('FAIL', name, type(exc).__name__, str(exc)[:500], flush=True)
    finally:
        await providers.close()
    if failures:
        raise SystemExit(str(failures))


async def reconnect(guest, fields):
    from app import director, engine, server
    with TemporaryDirectory() as tmp, patch.object(server, 'RUN', Path(tmp)/'runtime'), \
            patch.object(engine, 'ROOT', Path(tmp)), patch.object(director, 'ROOT', Path(tmp)), \
            patch.object(server, 'warm_engine'), patch.object(server, 'worker'), \
            patch.object(server.lifecycle, 'release'):
        server.RUN.mkdir()
        sid = (await server.create_session(server.NewSession(prompt='')))['id']
        session = server.sessions[sid]
        session.cid = guest['id']
        session.apply_language(dict(switch_language=True, target='ja', ui_language='ja', pinned=True))
        state = dict(fields, active_action='Remain silent.', active_action_silent=True)
        director.commit(session, 0, session.cid, state, None, guest)
        await server.close(sid)
        try:
            reopened = await server.resume_session(sid)
            assert reopened['fields'] == state and reopened['language'] == 'ja'
            assert director.load(server.sessions[sid])['guest'] == guest
        finally:
            await server.close(sid)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=['before', 'final', 'catalog'])
    parser.add_argument('route', choices=['primary', 'fallback'])
    parser.add_argument('names', nargs='*')
    parser.add_argument('--replay', action='store_true')
    parser.add_argument('--output-dir', type=Path, help='Keep a new run separate from prior evidence')
    asyncio.run(main(parser.parse_args()))
