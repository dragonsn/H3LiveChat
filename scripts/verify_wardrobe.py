"""Text-only StraTa verification. The native worker stops before GPU access."""
import asyncio
import json
import os
from pathlib import Path
import verify_identity as probe
from measure_camera import LIVE, ROOT, configure


def check():
    from app import director

    def rows(name):
        data = json.loads((probe.OUT / (name + '.json')).read_bytes())
        assert all(c['model'] == os.environ['H3_LLM_MODEL'] for r in data for c in r['calls'])
        return data

    cast, red, zoom, japanese = rows('cast')
    identity = cast['state']['identity']
    assert identity.startswith('Shen Yunqi,') and 'actress' in identity.lower()
    assert cast['state'] == dict(director.load()['fields'], identity=identity)
    assert 'wearing' not in cast['calls'][-1]['output']['role']['visual'].lower()
    assert red['state'] == zoom['state'] == japanese['state']
    assert 'zoom' in zoom['assembled'][0]['prompt'].lower()
    assert '[Japanese]' in japanese['assembled'][0]['prompt']
    assert 'pig' in rows('pig')[0]['state']['identity'].lower()
    teal, changed = rows('actor')
    assert 'teal' in teal['state']['outfit'].lower()
    assert changed['state']['identity'] == teal['state']['identity']
    for row in (red, zoom, japanese, changed):
        for prompt in (row['assembled'][0]['prompt'], row['idle_prompt']):
            assert prompt.lower().count('red dress') == 1
            assert 'teal' not in prompt.lower() and 'modern outfit' not in prompt.lower()
    print('PASS StraTa cast, styling, camera, language, pig, speech and idle')


async def main():
    configure(Path(os.getenv('H3_TEST_RELEASE', LIVE)))
    os.environ['H3_LLM_FALLBACK_URL'] = ''
    from app import providers
    probe.OUT = ROOT / 'docs/wardrobe'
    probe.OUT.mkdir(exist_ok=True)
    try:
        await probe.probe('cast', ['变成虚构的成年中国女演员沈云栖（Shen Yunqi）', '换成红色连衣裙', '相机拉近', '说日语'])
        await probe.probe('pig', ['变成一头猪'])
        await probe.probe('actor', ['变成虚构的成年中国女演员沈云栖，穿青绿色西装，只说你好。', '换成红色连衣裙'])
        check()
    finally:
        await providers.close()


if __name__ == '__main__':
    asyncio.run(main())
