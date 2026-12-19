"""Rebuild director inputs from saved events and call DeepSeek. No Web server, GPU or playback."""
import argparse, asyncio, hashlib, json, os, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
LIVE = ROOT / 'releases/latent-20261214-live'
parser = argparse.ArgumentParser()
parser.add_argument('--src', type=Path, required=True)
parser.add_argument('--out', type=Path, required=True)
parser.add_argument('--repeat', type=int, default=1)
parser.add_argument('--inject', type=Path, help='Replay a captured first answer, let the model repair it')
args = parser.parse_args()
sys.path.insert(0, str(args.src.resolve()))
url = 'https://api.deepseek.com/v1'
os.environ.update(H3_LLM_URL=url, H3_LLM_MODEL='deepseek-chat', H3_LLM_FALLBACK_URL='',
                  H3_LLM_KEY_FILE=str(ROOT/'.deepseek_key'), H3_CPU_PARTITION='0',
                  H3_TELA_URL='http://127.0.0.1:1', H3_HANDOFF='latent')
from app import conversation, providers, server, timeline
from app.profiling import Trace

with (LIVE/'runtime/cde8f55959ca/events.jsonl').open(encoding='utf8') as file:
    events = [json.loads(line) for line in file if not line.startswith('{"event": "browser"')]

def reconstruct(rev, directory):
    i = next(i for i,e in enumerate(events) if e['event']=='user' and e['revision']==rev)
    prior = events[:i]
    segment = next(e for e in reversed(prior) if e['event']=='segment')
    lang = next(e for e in reversed(prior) if e['event']=='language')
    history = []
    for turn in server.published_history(prior):
        history.extend([dict(role='user',content=turn['user']),dict(role='assistant',content=turn['reply'])])
    record = dict(version=segment['shot_version'], preset=segment['character'],
                  fields=segment['director_prompt']['state'], tail=None)
    (directory/'shot.json').write_text(json.dumps(record, ensure_ascii=False),'utf8')
    return SimpleNamespace(id='isolated', directory=directory, cid=record['preset'], revision=rev, closed=False,
                           prompt=next(e['after']['prompt'] for e in reversed(prior) if e['event']=='settings'),
                           history=history, history_version=record['version'],
                           language=lang['code'], ui_language=lang['ui_language'], preference=lang['pinned']), events[i]['text']

async def run(rev, directory, injected):
    session, message = reconstruct(rev, directory)
    trace = Trace('isolated',rev)
    row = dict(revision=rev, message=message, calls=[])
    original = conversation.call
    async def capture(messages, *a, **kw):
        if injected and not row['calls']:
            raw = injected
            timing = {'usage':{}}
        else:
            raw,timing = await original(messages,*a,**kw)
        usage = timing['usage']
        row['calls'].append(dict(prompt_tokens=usage.get('prompt_tokens'), completion_tokens=usage.get('completion_tokens'),
                                 input_sha256=hashlib.sha256(json.dumps(messages).encode()).hexdigest(),
                                 repair=messages[-1]['content'] if len(messages)>2 else None, raw=raw))
        print(rev, usage.get('prompt_tokens'), usage.get('completion_tokens'), raw, flush=True)
        return raw,timing
    with patch.object(conversation,'call',capture):
        try:
            result = await conversation.prepare(session,message,url,trace)
            shot = result['parts'][0]['shot']
            row.update(text=result['text'], mode=shot['action_mode'], active=shot['fields'].get('active_action'))
        except ValueError as exc:
            row['error'] = repr(exc)
    return row

async def main():
    with tempfile.TemporaryDirectory() as tmp:
        conversation.REJECTION_DIR = Path(tmp)/'diagnostics'
        os.environ['H3_PIPELINE_TIMELINE']=str(Path(tmp)/'trace.jsonl')
        cases = [(rev, None) for rev in [367,338,368]]
        if args.inject:
            cases = [(row['revision'], row['calls'][0]['raw'])
                     for row in json.loads(args.inject.read_text('utf8')) if 'error' in row]
            assert {rev for rev, _ in cases} == {338,367,368}
        rows = []
        try:
            for _ in range(args.repeat):
                for rev, injected in cases:
                    rows.append(await run(rev,Path(tmp),injected))
                    args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=2)+'\n','utf8')
        finally:
            timeline.flush()
            await providers.close()

asyncio.run(main())
