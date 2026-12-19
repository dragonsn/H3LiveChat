"""Opt-in live director probes. No Web session, GPU or user history."""
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/transform'
sys.path.insert(0, os.getenv('H3_TEST_RELEASE', str(ROOT / 'releases/latent-20261214-live')))
if __name__ != '__main__' or '--live' not in sys.argv:
    raise SystemExit('Use --live to call the configured DeepSeek director.')
os.environ.update(H3_LLM_URL='https://api.deepseek.com/v1', H3_LLM_MODEL='deepseek-chat',
                  H3_LLM_KEY_FILE=str(ROOT / '.deepseek_key'))
from app import conversation, director, latent, providers
from app.profiling import Trace


async def probe(label, message, code, expected, forms=()):
    url, model = providers.configuration()
    outputs = []
    call = conversation.call

    async def capture(*args, **kwargs):
        raw, timing = await call(*args, **kwargs)
        outputs.append(dict(raw=raw, timing=timing))
        return raw, timing

    with TemporaryDirectory() as temp, patch.object(conversation, 'call', capture):
        session = SimpleNamespace(directory=Path(temp), cid=director.PRESET, prompt='', revision=0,
                                  history=[], history_version=None, closed=False, language=code,
                                  ui_language=code, preference=code)
        result = await conversation.prepare(session, message, url, Trace())
    plan = json.loads(outputs[-1]['raw'])
    record = result['record']
    cast = record.get('guest') or director.CATALOG[record['preset']]
    prompts = [latent.request([p['text']], None, directions=[p['shot']], character=cast,
                              subject=cast['h3_subject'])['prompt'] for p in result['parts']]
    evidence = dict(model=model, provider=url, user=message, initial_role=session.cid, pinned=code,
                    output=plan, calls=outputs, h3_prompts=prompts)
    OUT.mkdir(exist_ok=True)
    (OUT / f'{label}.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2), 'utf8')
    print(label, len(outputs), plan['role'], result['text'], flush=True)
    assert plan['role']['target'] == expected
    if forms:
        assert any(word in plan['role']['visual'].lower() for word in forms)
        assert not any(s in result['text'].lower() for s in ("can't", 'cannot', '不能', '无法', '不行'))
        assert record['tail'] is None and 'One character.' in prompts[0]
    if label == 'outfit':
        assert result['parts'][0]['shot']['edits']['outfit'] and plan['shots'][0]['camera']
        assert result['language']['target'] == 'ja'


async def main():
    try:
        await probe('pig', '我要你变成猪', 'en', 'guest', ('pig', 'swine', 'hog'))
        await probe('cat', '变成一只猫', 'zh', 'guest', ('cat', 'kitten', 'feline'))
        await probe('english', 'turn me into a pig', 'en', 'guest', ('pig', 'swine', 'hog'))
        await probe('object', '变成一只蓝色茶壶', 'zh', 'guest', ('teapot', 'kettle'))
        await probe('negative', '不要变成猪，保持现在的样子', 'zh', 'keep')
        await probe('outfit', '用日语说你好，换上红色外套，镜头缓慢拉远', 'zh', 'keep')
    finally:
        await providers.close()


asyncio.run(main())
