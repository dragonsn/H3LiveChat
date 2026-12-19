"""Real director calls and native request capture, with no GPU or live session."""
import asyncio
import os
from pathlib import Path
import verify_identity as verify
from measure_camera import ROOT, LIVE, configure


async def main():
    configure(Path(os.getenv('H3_TEST_RELEASE', LIVE)))
    os.environ.update(H3_DIALOGUE_STEPS='3', H3_CONTINUATION_STEPS='4')
    from app import director, providers
    verify.OUT = ROOT / 'docs/appearance'
    verify.OUT.mkdir(exist_ok=True)
    try:
        turns = ['你好，简单打个招呼。', '切换到日剧风格，温暖室内。', '换一件蓝色衬衫。']
        baseline, styled, changed = await verify.probe('einstein', turns, default_language=True)
        fallback, = await verify.probe('fallback', turns[1:2], force_fallback=True, default_language=True)
        identity = director.CATALOG['einstein']['prompt_identity']
        for row in (baseline, styled, changed, fallback):
            assert row['state']['identity'] == identity
            req = row['assembled'][0]
            for text in [req['prompt'], row['idle_prompt']]:
                assert text.count(identity) == 1 and 'fictional' not in text.lower()
            assert 'einstein' in req['refs'][0]
        for row in (styled, fallback):
            assert all(row['state'].get(k) for k in ('scene', 'lighting', 'style', 'color_grade'))
            assert row['state']['scene'] != baseline['state']['scene']
        assert changed['state']['outfit'] and changed['state'] == dict(styled['state'], outfit=changed['state']['outfit'])
        print('PASS portrait, identity, style, grade, wardrobe, idle and fallback')
        for cid, profile in director.CATALOG.items():
            if cid == 'einstein':
                continue
            row, = await verify.probe(cid, ['换成' + profile['name'].split(' ·')[0] + '，简短问好。'],
                                      default_language=True)
            assert row['state']['identity'] == profile['prompt_identity']
        rows = await verify.probe('continuity', [
            '只切换到日剧风格，保留当前背景。', '换到海边，保留画面风格。',
            '相机拉近，切换成日语，简短问好。', '用日语唱一句你自己编的短歌。', '保持沉默，闭上嘴。',
        ], default_language=True)
        look, beach, camera, song, silent = rows
        assert all(row['state']['identity'] == identity for row in rows)
        assert look['state']['scene'] == baseline['state']['scene'] != beach['state']['scene']
        assert look['state']['style'] == beach['state']['style']
        assert camera['calls'][-1]['output']['shots'][0]['camera']
        assert '[Japanese]' in camera['assembled'][0]['prompt']
        assert 'sings' in song['assembled'][0]['prompt']
        assert silent['assembled'][0]['audio'] == 'none'
        print('PASS style only, scene only, camera, language, singing and silence')
    finally:
        await providers.close()


if __name__ == '__main__':
    asyncio.run(main())
