"""Run the configured LAN director against isolated sessions. No GPU or live writes."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import tempfile
import time
from unittest.mock import AsyncMock, patch

from regression_suite import ROOT, sandbox, save


CASES = {
    'journey': [('enter', '进入街霸'), ('goal', '去打 Boss'), ('style', '把这个游戏改成 3D 渲染'),
                ('resume', ''), ('exit', '你又回到了正常的生活里面'), ('chat', '今天过得怎么样？')],
    'fighter': [('enter', '进入街霸'), ('goal', '去打 Boss'), ('style', '把这个游戏改成 3D 渲染'),
                ('resume', ''), ('outfit', '换上橙色外套'), ('scene', '把场景改成雨后的天台'),
                ('cast', '换成一位叫莱拉的成年女飞行员'), ('exit', '离开游戏')],
    'platform': [('enter_goal', '去马里奥世界，去城堡救公主'), ('goal', '去神庙')],
    'city': [('enter_goal', '进入 GTA，去抢车')],
    'film': [('enter', '进入《泰坦尼克号》'), ('goal', '去一等舱找一封信'), ('exit', '回到现实')],
    'switch': [('enter_goal', '进入街霸，去打 Boss'), ('enter', '进入 GTA'), ('exit', '回到现实')],
    'spoken': [('enter', '进入《街霸》你进入了《街霸》里面'), ('exit', '你又回到了正常的生活里面'),
               ('enter', '你穿越到了《街霸2》的世界里'), ('exit', '你从这把游戏里面退出来了'),
               ('enter', '你跑进了《侏罗纪公园3》这个电影里面'), ('exit', '你退出了这个世界')],
    'short': [('enter', '进入《泰坦尼克号》'), ('exit', '你退出这个世界'),
              ('enter', '进入 GTA'), ('exit', '回到正常生活')],
    'ordinary': [('chat', '你听说过街霸这个游戏吗？'), ('chat', '不要进入这个游戏。'),
                 ('chat', '说日语'), ('chat', '相机拉远'), ('chat', '换上绿色风衣')],
}
CASES['islands'] = [('enter_goal', '穿越到马里奥的游戏世界，跑跳去山顶神庙。'
                      '用一个全新的空中浮岛关卡，只有你自己，不出现其他角色。'
                      '沿途是紫水晶平台和白色风车，收集蓝色星砂，不要水管、砖块或金币。')]
CASES['materials'] = [('enter', '进入街霸，在一座全新的海边露台迎战一位原创的紫甲巨人。只摆好架势，先别开打。'),
                      ('style', '把这个游戏改成 3D 渲染，人物和场景都用电影级写实的三维建模，'
                                '能看到真实皮肤、织物纹理、金属反射和立体光影。保持原来的侧视机位。'),
                      ('resume', ''), ('exit', '离开游戏')]


# Semantic expectations for the archived decisions, never used by the director.
# A nonempty world name alone does not prove that the camera or physics changed.
FIXTURE_FEATURES = {
    'fighter': {'world': ('street fighter',), 'camera_mode': ('side view', 'full bodies'),
                'world_rules': ('jump', 'recoil', 'one plane'), 'style': ('2d', 'arcade')},
    'platform': {'world': ('mario',), 'camera_mode': ('side-scrolling',),
                 'world_rules': ('jump', 'gaps', 'stomp')},
    'city': {'world': ('grand theft auto',), 'camera_mode': ('third-person',),
             'world_rules': ('open world', 'vehicle', 'collision')},
    'film': {'world': ('titanic',), 'camera_mode': ('cinematic', 'tracking'),
             'world_rules': ('ship', 'stairs')},
}


async def run(group, out, replay):
    from app import server, conversation, director, idle, latent, timeline
    session = await server.create_session(server.NewSession())
    s = server.sessions[session['id']]
    guest = director.guest_profile(dict(name='岚', identity='Lan, adult courier', persona='敏捷果断，话很少。',
                                        visual='Angular face, bright green eyes, short turquoise bob, athletic build.'))
    s.cid = guest['id']
    s.role_name = guest['prompt_name']
    fields = dict(identity=guest['prompt_identity'], outfit='Orange jacket', scene='Quiet loft', style='Watercolor')
    if group == 'journey':
        fields.pop('style')
    director.commit(s, 0, s.cid, fields, None, guest)
    original = conversation.call
    rows = []
    source = json.loads((replay/(group+'.json')).read_bytes()) if replay else None
    for expected, message in CASES[group]:
        before = director.load(s)
        previous = before['fields']
        row = dict(test=expected, message=message, calls=[])
        rows.append(row)

        async def capture(*args, **kwargs):
            if source is not None:
                recorded = source[len(rows)-1]
                assert recorded['message'] == message and recorded['test'] == expected
                call = recorded['calls'][len(row['calls'])]
                row['calls'].append(call)
                return json.dumps(call['output'], ensure_ascii=False), {}
            for attempt in range(3):
                try:
                    raw, timing = await original(*args, **kwargs)
                    break
                except TimeoutError:
                    row.setdefault('timeouts', []).append(attempt + 1)
                    print(group, message, 'LAN timeout', attempt + 1, flush=True)
                    if attempt == 2:
                        raise
            row['calls'].append(dict(output=json.loads(raw), seconds=round(timing['total_s'], 2)))
            return raw, timing

        try:
            if expected == 'resume':
                timeline.flush()
                server.sessions.pop(s.id)
                snapshot = await server.resume_session(s.id)
                s = server.sessions[s.id]
                assert director.load(s) == before and snapshot['fields'] == previous
                row['fields'] = snapshot['fields']
                print(group, 'resume OK', flush=True)
                continue
            s.new_revision(s.cid, s.prompt)
            s.emit('user', text=message)
            started = time.perf_counter()
            with patch.object(conversation, 'call', capture):
                plan = await conversation.prepare(s, message, server.LLM, s.trace)
            entry = expected in ('enter', 'enter_goal') and not previous.get('world')
            if entry:
                row.update(entry_seconds=plan['timing']['requested_seconds'],
                           director_s=round(time.perf_counter()-started, 3) if not replay else None)
                assert row['entry_seconds'] == s.debug.get('world_cutscene_seconds', 30)
                assert len(plan['parts']) == (row['entry_seconds'] + 4) // 5
                assert all(p['shot']['cutscene'] for p in plan['parts'])
                frames = sum(p['shot']['entry_frames'] for p in plan['parts'])
                assert (row['entry_seconds']-.55)*24 <= frames <= row['entry_seconds']*24 <= 1440
            record = plan['record']
            cast = record.get('guest') or director.CATALOG[record['preset']]
            if s.cid != record['preset']:
                s.emit('role_changed', previous=s.cid, character=record['preset'])
                s.cid = record['preset']
                s.history.clear()
            s.apply_language(plan['language'])
            row.update(requests=[], guest=record.get('guest'))
            for part in plan['parts']:
                shot = part['shot']
                payload = latent.request([part['text']], None, directions=[shot], character=cast,
                                         subject=cast['h3_subject'], debug=s.debug)
                row['requests'].append(dict(prompt=payload['prompt'], audio=payload['audio'], frames=payload['frames']))
                record = director.commit(s, record['version'], s.cid, shot['fields'], None, record.get('guest'))
                s.sequence += 1
                s.emit('reply_delta', text=part['text'])
                s.emit('segment', sequence=s.sequence, shot_version=record['version'], character=s.cid)
            s.history_version = record['version']
            s.history.extend([dict(role='user', content=message), dict(role='assistant', content=plan['text'])])
            after = director.load(s)['fields']
            row['fields'] = after
            if source is not None:
                assert after == source[len(rows)-1]['fields']
            row['idle'] = idle.idle_request(dict(record, tail='fixture'), cast, 'tail.png', None)[2]['prompt']
            print(group, message, len(plan['parts']), after.get('world'), flush=True)
            if expected != 'cast':
                assert record['guest'] == before['guest'] and after['identity'] == previous['identity']
            if expected in ('enter', 'enter_goal'):
                assert after['world'] != previous.get('world') and after['style'] and after['scene']
                if source is not None:
                    for field, terms in FIXTURE_FEATURES.get(group, {}).items():
                        assert all(t in after[field].lower() for t in terms), (group, field, after[field])
            elif expected in ('exit', 'chat'):
                assert not set(director.WORLD_FIELDS).intersection(after)
                if expected == 'exit':
                    assert after['scene'] == fields['scene'] and after.get('style') == fields.get('style')
                    first = plan['parts'][0]['shot']
                    assert first['reset'] and first['camera'] == director.CHAT_CAMERA
                    assert director.CHAT_CAMERA in row['requests'][0]['prompt']
                    assert previous['camera_mode'] not in row['idle']
                    assert previous['camera_mode'] not in row['requests'][0]['prompt']
            else:
                assert all(after[k] == previous[k] for k in director.WORLD_FIELDS)
            if not entry and expected in ('goal', 'enter_goal'):
                assert 2 <= len(plan['parts']) <= 5 and sum(x['frames'] for x in row['requests']) <= 720
                assert all(p['shot'].get('cutscene') for p in plan['parts'])
            if expected == 'style':
                assert '3d' in after['style'].lower() and after == dict(previous, style=after['style'])
            if expected == 'cast':
                assert after['identity'] != previous['identity'] and record['guest'] != before['guest']
            if expected in ('scene', 'outfit'):
                assert after[expected] != previous.get(expected)
            for prompt in [row['idle'], *[x['prompt'] for x in row['requests']]]:
                if record.get('guest'):
                    assert record['guest']['visual'].rstrip(' .') in prompt
                if after.get('world'):
                    for key in ('world', 'camera_mode', 'world_rules', 'style', 'identity'):
                        assert after[key].rstrip(' .') in prompt, key
        finally:
            save(out/(group+'.json'), rows)


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', type=Path, default=ROOT/'runtime/world-verification')
    parser.add_argument('--replay', type=Path)
    parser.add_argument('--seconds', type=int, choices=range(5,61), default=30)
    parser.add_argument('--entries', action='store_true')
    parser.add_argument('groups', nargs='*')
    args = parser.parse_args()
    if args.entries:
        entries = {
            'arcade': [('enter', '你穿越到了《街霸2》的世界里')],
            'isles': [('enter_goal', '穿越到马里奥的游戏世界，去新的空中花园收集蓝色星砂。只有你自己，沿途是紫色水晶浮岛和白色风车，不要水管、砖块、金币。')],
            'roads': [('enter_goal', '进入 GTA，开一辆蓝色小车去海边看日落。')],
            'liner': [('enter_goal', '进入《泰坦尼克号》，穿过船上的温室，去找一盆盛开的蓝色兰花。')],
            'park': [('enter', '你跑进了《侏罗纪公园3》这个电影里面')],
        }
        CASES.update(entries)
        args.groups = args.groups or list(entries)
    args.groups = args.groups or list(CASES)
    if args.replay and args.replay.resolve() == args.out.resolve():
        parser.error('Replay output must use a separate directory.')
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT/'runtime') as tmp:
        sandbox(Path(tmp), False)
        if not args.replay:
            os.environ.update(H3_LLM_URL='http://192.0.2.10:8081/v1', H3_LLM_MODEL='qwen3.8-flash-next-iq3_s',
                              H3_LLM_KEY=(ROOT/'.strata_key').read_text('utf8').strip(), H3_LLM_FALLBACK_URL='')
        from app import server, providers, timeline, engine
        if args.seconds != 30:
            engine.save(dict(debug=dict(world_cutscene_seconds=args.seconds)))
        failed = []
        try:
            with patch.object(server, 'worker', AsyncMock()), patch.object(server, 'warm_engine', AsyncMock()):
                for group in args.groups:
                    try:
                        await run(group, args.out, args.replay)
                    except Exception as exc:
                        import traceback
                        traceback.print_exc()
                        failed.append(group)
        finally:
            timeline.flush()
            await providers.close()
        if failed:
            raise SystemExit(f'Failed groups: {failed}')


if __name__ == '__main__':
    asyncio.run(main())
