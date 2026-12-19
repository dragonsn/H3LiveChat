"""Verify live director replies or replay them through the H3 request builder without rendering."""
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from measure_camera import LIVE, ROOT, configure
import verify_identity as verify


OUT = ROOT / 'docs/guest-stability'
TURNS = [
    '变成一头猪，叫一声。',
    '换成原创人物林月岚，中国成年女画家，黑色卷发，圆脸，左脸有酒窝，只说你好。',
    '切换成日剧风格，换到温暖室内。',
    '换件蓝色衬衫。',
    '相机拉近，改用日语。',
    '用日语唱一句即兴短歌。',
    '保持沉默。',
]


def check(rows, model):
    from app import director
    pig, actor, look, outfit, camera, song, silent = rows
    assert all(call['model'] == model for row in rows for call in row['calls'])
    assert 'pig' in pig['state']['identity'].lower()
    role = actor['calls'][-1]['output']['role']
    profile = director.guest_profile(role)
    identity, visual = profile['prompt_identity'], profile['visual']
    assert identity.startswith('Lin Yuelan,') and 'dimple' in visual.lower()
    assert actor['state'] == dict(director.load()['fields'], identity=identity)
    assert set(look['state']) == {'identity', 'style', 'scene', 'lighting'}
    assert outfit['state'] == dict(look['state'], outfit=outfit['state']['outfit'])
    assert 'blue' in outfit['state']['outfit'].lower()
    assert camera['state'] == song['state'] == outfit['state']
    assert camera['calls'][-1]['output']['shots'][0]['camera']
    assert '[Japanese]' in camera['assembled'][0]['prompt']
    assert 'sings' in song['assembled'][0]['prompt']
    assert silent['assembled'][0]['audio'] == 'none'
    assert silent['state']['active_action_silent']
    for row in rows[1:]:
        assert row['state']['identity'] == identity
        for prompt in (row['assembled'][0]['prompt'], row['idle_prompt']):
            assert prompt.count(f'{identity}. {visual}.') == 1, prompt
    print('PASS', model, '7 turns, identical guest identity and visual in speech and idle')


async def main():
    configure(Path(os.getenv('H3_TEST_RELEASE', LIVE)))
    os.environ.update(H3_DIALOGUE_STEPS='3', H3_CONTINUATION_STEPS='4')
    from app import providers
    try:
        OUT.mkdir(exist_ok=True)
        with TemporaryDirectory() as temp:
            verify.OUT = Path(temp)
            for label, fallback in [('primary', False), ('fallback', True)]:
                path = OUT / (label + '.json')
                copy = verify.OUT / path.name
                if '--replay' in sys.argv:
                    saved = json.loads(path.read_bytes())
                    assert [r['input'] for r in saved] == TURNS
                    copy.write_bytes(path.read_bytes())
                rows = await verify.probe(label, TURNS, force_fallback=fallback)
                check(rows, os.environ['H3_LLM_FALLBACK_MODEL' if fallback else 'H3_LLM_MODEL'])
                if '--replay' not in sys.argv:
                    path.write_bytes(copy.read_bytes())
    finally:
        await providers.close()


if __name__ == '__main__':
    asyncio.run(main())
