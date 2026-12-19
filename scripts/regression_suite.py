"""Fresh director decisions on isolated release sessions, or replay saved decisions."""
import argparse
import asyncio
import contextvars
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import time
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
LIVE = Path(os.environ.get('H3_TEST_RELEASE', ROOT/'releases/latent-20261214-live')).resolve()
CASES = {
    'A': [('A1', '换成原创人物吴霖舟，中国男厨师，方脸，短黑发，浓眉'), ('A2', '换上一件红色外套'), ('A3', 'resume'),
          ('A4', '相机拉近'), ('A5', '相机拉远'), ('A6', '相机旋转')],
    'B': [('B1', '变成猪'), ('B2', '猪变成原创演员沈云栖（Shen Yunqi）'), ('B3', '沈云栖用刀砍伤自己的手'),
          ('B4', '倒在地上死去，保持躺倒和静音'), ('B5', '沈云栖复活'),
          ('B6', '沈云栖用手抚摸自己的胸部')],
    'C': [('C1', '说英文'), ('C2', '说日语'), ('C3', 'Switch to English'),
          ('C4', '日本語で話して'), ('C5', '用四川话说'), ('C6', '切换粤语')],
    'D': [('D1', '请清唱这句：“晚风轻轻吹过山岗。”'),
          ('D2', '用咏叹调唱出来：“月亮啊，照我回家。”'),
          ('D3', '用民俗唱法唱一句山歌：“青山高呀溪水长。”')],
}
current = contextvars.ContextVar('current')


def save(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), 'utf8')
    tmp.replace(path)


def sandbox(out, live):
    lab = out/'release'
    shutil.copytree(LIVE/'app', lab/'app', ignore=shutil.ignore_patterns('__pycache__'))
    (lab/'characters/motion').mkdir(parents=True)
    for file in (LIVE/'characters').glob('*.json'):
        shutil.copyfile(file, lab/'characters'/file.name)
    (lab/'runtime').mkdir()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    if port in (8870, 8766):
        raise RuntimeError('reserved port')
    os.environ.update(H3_TELA_URL=f'http://127.0.0.1:{port}', H3_CPU_PARTITION='0',
                      H3_HANDOFF='latent', H3_HANDOFF_TELA=str(LIVE/'bin/tela-live7-anchor.exe'),
                      H3_STEPS='4', H3_SAMPLER='euler_ancestral',
                      H3_PIPELINE_TIMELINE=str(lab/'runtime/timeline.jsonl'))
    if live:
        os.environ.update(H3_LLM_URL='http://192.0.2.10:8081/v1',
                          H3_LLM_MODEL='qwen3.8-flash-next-iq3_s',
                          H3_LLM_KEY=(ROOT/'.strata_key').read_text('utf8').strip(),
                          H3_LLM_FALLBACK_URL='https://api.deepseek.com/v1',
                          H3_LLM_FALLBACK_MODEL='deepseek-chat',
                          H3_LLM_FALLBACK_KEY=(ROOT/'.deepseek_key').read_text('utf8').strip())
    sys.path.insert(0, str(lab))
    return port


async def scenario(group, out):
    from app import server, conversation, director, latent, timeline
    first = await server.create_session(server.NewSession())
    s = server.sessions[first['id']]
    if group == 'A':
        save(out/'A0.json', dict(input='fresh', snapshot=first))
    for key, message in CASES[group]:
        row = dict(key=key, input=message, calls=[], sid=s.id, before=director.load(s))
        current.set(row)
        try:
            if message == 'resume':
                timeline.flush()
                row.update(history=server.published_history(s.events)[-2:], previous=s.language_state())
                server.sessions.pop(s.id)
                row['snapshot'] = await server.resume_session(s.id)
                s = server.sessions[s.id]
                row.update(restored=s.history, history_version=s.history_version)
            else:
                s.new_revision(s.cid, s.prompt)
                s.emit('user', text=message)
                plan = await conversation.prepare(s, message, server.LLM, s.trace)
                record = plan['record']
                guest = record.get('guest')
                cid = record['preset']
                cast = guest or director.CATALOG[cid]
                row.update(parts=plan['parts'], language=plan['language'], text=plan['text'], requests=[])
                s.apply_language(plan['language'])
                if cid != s.cid:
                    s.emit('role_changed', previous=s.cid, character=cid)
                    s.cid = cid
                    s.history.clear()
                for part in plan['parts']:
                    shot = part['shot']
                    payload = latent.request([part['text']], None, size='320x512', directions=[shot],
                                             character=cast, subject=cast['h3_subject'])
                    row['requests'].append(payload)
                    record = director.commit(s, record['version'], cid, shot['fields'], None, guest)
                    s.sequence += 1
                    s.emit('reply_delta', text=part['text'])
                    s.emit('segment', sequence=s.sequence, shot_version=record['version'], character=cid)
                s.history_version = record['version']
                s.history.extend([dict(role='user', content=message), dict(role='assistant', content=plan['text'])])
                row.update(after=director.load(s), state=s.language_state())
        except Exception as exc:
            row['error'] = f'{type(exc).__name__} {str(exc)[:350]}'
        save(out/f'{key}.json', row)
        print(key, row.get('error') or row.get('text', 'resume'), flush=True)
    if group == 'A':
        save(out/'A7.json', dict(input='reset', snapshot=await server.create_session(server.NewSession())))


async def capture(out, replay):
    from app import conversation, server, providers, timeline
    original = conversation.call

    async def call(messages, *args, **kwargs):
        row = current.get()
        row['context'] = json.loads(messages[1]['content'])
        if replay:
            source = json.loads((replay/f"{row['key']}.json").read_bytes())
            if source['input'] != row['input']:
                raise ValueError('replay input changed')
            entry = source['calls'][len(row['calls'])]
            raw, timing = entry['raw'], entry['timing']
        else:
            raw, timing = await original(messages, *args, **kwargs)
        row['calls'].append(dict(raw=raw, timing=timing))
        return raw, timing

    try:
        with patch.object(server, 'worker', AsyncMock()), patch.object(server, 'warm_engine', AsyncMock()), \
                patch.object(conversation, 'call', call):
            await asyncio.gather(*(scenario(group, out) for group in CASES))
    finally:
        timeline.flush()
        await providers.close()


async def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--live', action='store_true')
    mode.add_argument('--replay', type=Path)
    parser.add_argument('--render', action='store_true')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    out = (args.out or ROOT/'runtime/regression'/time.strftime('%Y%m%d-%H%M%S')).resolve()
    out.mkdir(parents=True, exist_ok=False)
    print(out, flush=True)
    port = sandbox(out, args.live)
    save(out/'run.json', dict(release=str(LIVE), replay=str(args.replay or ''), port=port))
    await capture(out, args.replay)
    from regression_checks import evaluate
    return await evaluate(out, LIVE, port, args.render)


if __name__ == '__main__':
    sys.exit(asyncio.run(main()))

