"""Run StraTa through the Web director and H3 request builder, with rendering disabled."""
import asyncio
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import verify_identity as verify
from measure_camera import configure, LIVE, ROOT
from verify_guest_visual import reconnect

CASES = {
    'preset': ['换成爱因斯坦', '切成日式卡通风格', '换回真人写实',
               'Albert Einstein, switch to Japanese anime style.', 'Switch back to photorealistic live action.'],
    'carry': ['把场景换到图书馆，左侧暖光，水彩风格，低饱和度调色，穿蓝色西装，戴银项链、圆眼镜和黑色礼帽。',
              '保持沉默。', '切换成原创演员沈云栖（Shen Yunqi）', '切成日式动漫风格', '换回真人写实', '变成一条蛇'],
    'combined': ['换成原创演员沈云栖（Shen Yunqi），同时切成日式卡通风格', '换成爱因斯坦，改用水彩画风'],
    'guest': ['换成原创画家林月岚（Lin Yuelan）', '林月岚，切成日式卡通风格', '换回真人写实'],
}


async def check(label, rows):
    from app import director
    assert [r['input'] for r in rows] == CASES[label]
    assert all(c['model'] == os.environ['H3_LLM_MODEL'] for r in rows for c in r['calls'])
    previous = director.load()['fields']
    cast = director.CATALOG['einstein']
    for i, row in enumerate(rows):
        data = row['calls'][-1]['output']
        role, state = data['role'], row['state']
        target = role['target']
        if target != 'keep':
            cast = director.guest_profile(role) if target == 'guest' else director.CATALOG[target]
        assert state['identity'] == director.cast_identity(cast)
        description = director.describe(state, cast)
        for prompt in (row['assembled'][0]['prompt'], row['idle_prompt']):
            assert prompt.count(description) == 1, prompt
        if (label in ('preset', 'guest') and i) or (label == 'carry' and i in (3, 4)):
            assert target == 'keep' and not data['language']['switch_only']
            assert state == dict(previous, style=state['style'])
            assert data['shots'][0]['changes'] == [dict(field='style', value=state['style'])]
            style = state['style'].lower()
            if i % 2:
                assert all(term in style for term in ('japanese', 'anime', 'cel-shading', 'bold outlines'))
            else:
                assert 'photorealistic' in style and 'anime' not in style
        if label == 'carry':
            assert all(state.get(k) for k in director.STYLING_FIELDS)
            if i == 1:
                assert state['active_action_silent'] and row['assembled'][0]['audio'] == 'none'
            if i in (2, 5):
                assert target == 'guest' and state == director.recast_fields(previous, cast)
                assert ('Shen Yunqi' if i == 2 else 'snake') in state['identity']
            if i == 3:
                await reconnect(cast, state)
        if label == 'combined':
            assert target == ('guest' if i == 0 else 'einstein')
            assert ('Shen Yunqi' if i == 0 else 'Albert Einstein') in state['identity']
            assert ('anime' if i == 0 else 'watercolor') in state['style'].lower()
            assert state['scene'] == previous['scene']
        if label in ('preset', 'guest') and not i:
            assert target in (('guest',) if label == 'guest' else ('keep', 'einstein'))
            assert state['identity'].startswith('Lin Yuelan,' if label == 'guest' else 'Albert Einstein,')
        previous = state
    print('PASS', label, len(rows), 'turns', flush=True)


async def main():
    configure(Path(os.getenv('H3_TEST_RELEASE', LIVE)))
    os.environ['H3_LLM_FALLBACK_URL'] = ''
    from app import latent, providers
    out = ROOT / 'docs/role-style'
    out.mkdir(exist_ok=True)
    try:
        # Only the reference slot is needed to assemble the text.
        with patch.object(latent, 'portrait_path', side_effect=lambda path: path):
            for label, turns in CASES.items():
                if len(sys.argv) > 1 and label not in sys.argv and '--replay' not in sys.argv:
                    continue
                with TemporaryDirectory() as tmp:
                    verify.OUT = Path(tmp)
                    path = out / (label + '.json')
                    copy = verify.OUT / path.name
                    if '--replay' in sys.argv:
                        copy.write_bytes(path.read_bytes())
                    rows = await verify.probe(label, turns, default_language=label != 'preset')
                    if '--replay' not in sys.argv:
                        path.write_bytes(copy.read_bytes())
                    await check(label, rows)
    finally:
        await providers.close()


if __name__ == '__main__':
    asyncio.run(main())
