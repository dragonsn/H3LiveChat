"""Exercise single malformed fields through live LLM validation on an isolated copy."""
import asyncio, copy, json, os, sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, os.environ['H3_TEST_RELEASE'])
from app import conversation, director

base = json.loads(json.loads((root/'docs/reply-fail-20261218/after.json').read_bytes())[0]['calls'][0]['raw'])
base['shots'][0]['changes'] = [{'field':'hat','value':'Blue cap'}]
values = (None, False, True, 0, 1, -1, 1.5, [], {}, {'k':[]}, ['ok', 1], '', '无效', 'Bad | label', ' <d>', 'X' * 510)

def cases():
    for path in [(), ('role',), ('world',), ('language',), ('shots',0), ('shots',0,'changes',0)]:
        for value in values:
            data = copy.deepcopy(base)
            at = data
            for key in path:
                at = at[key]
            for key in at:
                old, at[key] = at[key], value
                yield path+(key,), value, json.dumps(data,ensure_ascii=False)
                at[key] = old

class Trace:
    def __init__(self):
        self.stages = []
    def add(self, stage, *args, **kw):
        self.stages.append(kw.get('recovery',stage))

async def run():
    tally, errors = Counter(), []
    session = SimpleNamespace(cid=director.PRESET, history=[],history_version=0,language='zh',ui_language='zh',
                              preference='zh',closed=False,prompt='',revision=1)
    record = director.load()
    baseline = copy.deepcopy(record)
    async def provide(*a, **kw):
        return raw, {}
    with patch.object(conversation, 'call', provide), patch.object(director, 'load', return_value=record):
        for path, value, raw in cases():
            trace = Trace()
            try:
                p = await conversation.prepare(session, '你持续放大招', 'unused', trace)
                assert p['parts'] and p['timing']['model_calls'] <= 2
                assert record == baseline and not session.api_waiting
                for item in p['parts']:
                    assert director.valid_fields(item['shot']['fields'])
                tally[trace.stages[-1] if trace.stages else 'direct'] += 1
            except Exception as exc:
                errors.append((path, repr(value)[:30], repr(exc)[:150]))
    print('plans', sum(tally.values()), 'failures', len(errors), dict(tally))
    if errors:
        print(*errors[:12], sep='\n')
        raise SystemExit(1)

asyncio.run(run())
