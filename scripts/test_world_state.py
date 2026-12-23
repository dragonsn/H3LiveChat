"""Offline tests of the live release. No GPU or production session access."""
import asyncio
import json
import os
from pathlib import Path
import sys
import unittest
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.getenv('H3_TEST_RELEASE', str(ROOT/'releases/latent-20261214-live')))
from app import conversation, director, idle, latent, refresh
from app.profiling import Trace

HOME = dict(scene='Home studio', style='Watercolor', lighting='Skylight', outfit='Orange coat', identity='Lan')
GAME = dict(op='enter', world='Cloud Circuit game', world_rules='Floating islands, low gravity',
            camera_mode='Side scrolling', scene='Sky bridge', lighting='Sunrise', style='Pixel art', color_grade='Gold')
GUEST = director.guest_profile(dict(name='Lan', identity='Lan', visual='Turquoise hair', persona='Pilot'))


def shot(reply='走吧', **edits):
    return dict(reply=reply, action_mode='keep', action_name='', action='', camera='', reset=False,
                changes=[], conflicts_active=False, vocal='speech') | edits


def beat(line=''):
    return shot(line, action_mode='once', action='Jump across a gap', sound='Wind and footsteps')


def plan(world, *shots):
    return dict(role=dict(target='keep', use_default_language=False),
                language=dict(switch_language=False, target='zh', ui_language='zh', pinned=False, switch_only=False),
                world=dict(world), requested_seconds=0, shots=list(shots) or [shot()])


def enter():
    return conversation.decode(plan(GAME), HOME)[0]['shot']['fields']


class Environment(unittest.IsolatedAsyncioTestCase):
    async def test_reply_only_night_commit_reopen_and_next_director(self):
        with TemporaryDirectory() as tmp:
            s = SimpleNamespace(directory=Path(tmp), revision=1, cid=director.PRESET,
                                history=[], history_version=0, prompt='', closed=False)
            # Pre-environment state with an incompatible location default.
            old = dict(HOME, scene='A sunlit bridge at noon', lighting='Bright daylight',
                       active_action='Drum in place.')
            director.commit(s, 0, s.cid, old, None)
            before = director.load(s)['fields']
            self.assertTrue(before.keys().isdisjoint(director.AMBIENCE))
            raw = json.dumps(plan(dict(op='keep'), shot('天黑了，抓紧我。' * 8)))
            with patch.object(conversation, 'call', AsyncMock(return_value=(raw, {}))):
                parts = (await conversation.prepare(s, '天黑了。', 'unused', Trace()))['parts']
            self.assertGreater(len(parts), 1)
            self.assertEqual(director.intent(parts[0]['shot']), 'scene')
            self.assertEqual(director.load(s)['fields'], before)
            for n, part in enumerate(parts, 1):
                direction = part['shot']
                fields = direction['fields']
                self.assertIn('Nighttime', fields['time_of_day'])
                self.assertEqual(fields['active_action'], old['active_action'])
                # Both a fresh text bootstrap and a reference-based reanchor.
                for ref in (None, 'tail.png'):
                    prompt = latent.request([part['text']], ref, directions=[direction])['prompt']
                    self.assertEqual(prompt.count('Nighttime'), 1)
                    self.assertNotRegex(prompt, 'sunlit|noon|daylight')
                director.commit(s, n, s.cid, fields, None)
            reopened = director.load(SimpleNamespace(directory=Path(tmp)))
            self.assertEqual(reopened['fields'], fields)
            idle_prompt = idle.idle_request(reopened, director.CATALOG[s.cid], 'tail.png', None)[2]['prompt']
            self.assertEqual(idle_prompt.count('Nighttime'), 1)
            follow = AsyncMock(return_value=(json.dumps(plan(dict(op='keep'))), {}))
            with patch.object(conversation, 'call', follow):
                result = await conversation.prepare(s, '你好。', 'unused', Trace())
            current = json.loads(follow.call_args.args[0][1]['content'])['current']
            self.assertEqual(current['time_of_day'], fields['time_of_day'])
            self.assertNotIn('lighting', current)
            self.assertEqual(result['parts'][0]['shot']['fields'], fields)

    def test_travel_recast_idle_and_cache(self):
        fields = dict(HOME, active_action='Spin slowly.')
        for message in ('天黑了。', '下雨了！', '灯灭了。'):
            fields = conversation.decode(plan(dict(op='keep')), fields, message=message)[0]['shot']['fields']
        dock = plan(dict(op='keep'), shot(changes=[dict(field='scene', value='Dock')]))
        fields = conversation.decode(dock, fields)[0]['shot']['fields']
        self.assertEqual(fields['active_action'], 'Spin slowly.')
        for cue in ('Nighttime', 'Rain falling', 'Lights off'):
            self.assertIn(cue, director.describe(fields))
        for decision in (plan(GAME), plan(dict(GAME, world='Island')), plan(dict(op='exit'))):
            direction = conversation.decode(decision, fields)[0]['shot']
            fields = direction['fields']
            self.assertNotIn('active_action', fields)
            prompt = director.describe(fields)
            self.assertNotIn('Camera:', prompt)
            self.assertEqual(director.screen_direction(direction).count('Camera:'), 1)
            self.assertEqual('Sunrise' in prompt, 'world' in fields)
            if 'world' in fields:
                with patch.object(refresh, 'WORLD_CAMERA', 3):
                    previous = refresh.scope('lead', fields)
                self.assertNotEqual(previous, refresh.scope('lead', fields))
                prompt = idle.world_idle_prompt(fields, GUEST)
            for cue in ('Nighttime', 'Rain falling', 'Lights off'):
                self.assertNotIn(cue, prompt)
        fields = dict(fields, time_of_day='Nighttime', weather='Rain falling', ambient_light='Lights off')
        cast = director.recast_fields(fields, GUEST)
        self.assertNotIn('active_action', cast)
        self.assertIn('Nighttime', director.describe(cast, GUEST))
        day = conversation.decode(plan(dict(op='keep')), cast, message='天亮了。')[0]['shot']['fields']
        self.assertNotEqual(refresh.motion_scope('lead', cast), refresh.motion_scope('lead', day))
        self.assertIn('Daytime', director.describe(day))
        self.assertNotIn('Nighttime', director.describe(day))
        self.assertEqual(day['weather'], cast['weather'])
        self.assertEqual(day['ambient_light'], cast['ambient_light'])

    def test_reanchor_uses_current_environment_only(self):
        night = conversation.decode(plan(dict(op='keep')), HOME, message='天黑了。')[0]['shot']
        scope = refresh.motion_scope('lead', night['fields'])
        digest = refresh.digest(b'tail')
        link = refresh.Link('root', digest, 8, True, scope, digest)
        session = SimpleNamespace(refresh_roots={'parent':link}, redraw_pending='reanchor')
        payload = latent.request(['你好。'], None, directions=[night])
        payload.update(_context='parent', _digest=digest)
        with patch.object(refresh, 'active', return_value=True), patch.object(
                refresh, 'verified', return_value=b'tail'), patch('app.handoff.read_tail'):
            refresh.plan(session, payload, scope=scope)
            self.assertEqual(payload.pop('_refresh')['n'], 7)
            self.assertIn('Nighttime', payload['prompt'])
            refresh.plan(session, payload, scope=refresh.motion_scope('lead', HOME))
            self.assertNotIn('_refresh', payload)

    def test_degraded_reply_and_exact_dialogue(self):
        previous = plan(dict(op='keep'))['language']
        parts, _, _ = conversation._fallback_parts(['嗯。'], dict(fields=HOME), previous, False, '天黑了，下雨了。')
        fields = parts[0]['shot']['fields']
        self.assertIn('Nighttime', fields['time_of_day'])
        self.assertEqual(fields['weather'], 'Rain falling')
        exact = conversation.decode(plan(dict(op='keep')), HOME, message='天黑了。', verbatim=True)
        self.assertEqual(exact[0]['shot']['fields'], director.normalize_fields(HOME))
        reset = conversation.decode(plan(dict(op='keep'), shot(reset=True)), fields)
        self.assertEqual(reset[0]['shot']['fields']['weather'], 'Rain falling')

    def test_structured_deltas_and_stream(self):
        raw = json.dumps(plan(dict(op='keep'), shot(), shot()))
        stream = conversation.FirstSegment(dict(fields=HOME), json.loads(raw)['language'], None,
                                           lambda *_: None, '天黑了。')
        stream.feed(raw, raw)
        parts = conversation.decode(raw, HOME, message='天黑了。')
        self.assertEqual(stream.locked, parts[0])
        fields = parts[-1]['shot']['fields']
        for text in ('天亮了吗？', '如果天亮了', '请说“天亮了”', '昨天下雨了。'):
            self.assertEqual(conversation.decode(plan(dict(op='keep')), fields, message=text)[0]['shot']['fields'], fields)
        edits = director.model_changes({'timeOfDay':'Dusk', 'surroundings':'Damp walls', 'weather':'Fog'})
        self.assertEqual(len(edits), 3)
        entered = conversation.decode(plan(GAME, shot(changes=edits, explicit_fields=[e['field'] for e in edits])), fields)[0]['shot']['fields']
        back = conversation.decode(plan(dict(op='exit'), shot(changes=[dict(field='weather', value='Snow')])),
                                   entered)[0]['shot']['fields']
        self.assertEqual(back['time_of_day'], 'Dusk')
        self.assertEqual(back['weather'], 'Snow')
        self.assertIn('Damp walls', director.describe(back))
        self.assertFalse(director.valid_fields(dict(back, weather=['Rain'])))
        self.assertFalse(director.valid_fields(dict(back, weather='Fog || daylight')))


class Worlds(unittest.IsolatedAsyncioTestCase):
    async def test_action_expires_on_streaming_travel_goals_reopen_and_idle(self):
        action = 'The lead drums in place.'
        game = dict(GAME, camera_mode='Third-person follow view behind the visible player at full-body scale, tracking turns and movement.',
                    world_rules='The player walks mountain paths and temple grounds.')
        walk = shot('', action_mode='ongoing', action='Walk forward continuously.')
        data = plan(game, walk, beat() | dict(conflicts_active=True), beat())
        record = dict(version=1, fields=dict(HOME, active_action=action), preset=GUEST['id'], guest=GUEST)
        session = SimpleNamespace(revision=1, cid=GUEST['id'], history=[], history_version=1, prompt='', closed=False)
        raw = json.dumps(data)
        call = AsyncMock(return_value=(raw, {}))
        with patch.object(director, 'load', return_value=record), patch.object(conversation, 'call', call):
            parts = (await conversation.prepare(session, '进入山谷', 'unused', Trace()))['parts']
        context = json.loads(call.await_args.args[0][1]['content'])
        self.assertEqual(context['current']['active_action'], action)
        first = conversation.FirstSegment(record, context['current_language'], 30, lambda *_: None)
        first.feed(raw, raw)
        self.assertEqual(first.locked, parts[0])
        self.assertEqual(len(parts), 6)
        self.assertEqual([p['shot']['action'] for p in parts[:3]],
                         ['Walk forward continuously.', 'Jump across a gap', 'Jump across a gap'])
        self.assertTrue(all(p['shot']['action'] for p in parts[3:]))
        fields = parts[-1]['shot']['fields']
        self.assertNotIn('active_action', fields['world_return'])
        for decision in (plan(dict(op='goal'), beat(), beat()),
                         plan(dict(game, world='Harbor'), walk),
                         plan(dict(op='keep'), shot('我们穿过长长的走廊，发现了尽头的宝箱。'*5))):
            more = conversation.decode(decision, fields)
            parts.extend(more)
            fields = more[-1]['shot']['fields']
        with TemporaryDirectory() as tmp:
            s = SimpleNamespace(directory=Path(tmp))
            director.commit(s, 0, GUEST['id'], fields, None, GUEST)
            reopened = director.load(s)
        self.assertEqual(reopened['fields']['world_rules'], game['world_rules'])
        follow = AsyncMock(return_value=(json.dumps(plan(dict(op='keep'))), {}))
        with patch.object(director, 'load', return_value=reopened), patch.object(conversation, 'call', follow):
            await conversation.prepare(session, '你好', 'unused', Trace())
        current = json.loads(follow.call_args.args[0][1]['content'])['current']
        self.assertEqual(current['world_rules'], game['world_rules'])
        self.assertNotIn('active_action', current)
        self.assertNotIn('world_return', current)
        prompts = [idle.idle_request(reopened, GUEST, None, None)[2]['prompt']]
        for p in parts:
            direction = p['shot']
            req = latent.request([p['text']], None, character=GUEST, directions=[direction])
            info = director.prompt_info(req, direction['fields'], 1, 'head', direction)
            self.assertNotIn('active_action', info['state'])
            prompts.append(info['prompt'])
        for prompt in prompts:
            self.assertEqual(prompt.count('Camera:'), 1)
            self.assertNotIn(action, prompt)
            for cue in ('player walks', 'tracking turns and movement'):
                self.assertNotIn(cue, prompt)
        back, = conversation.decode(plan(dict(op='exit')), reopened['fields'])
        self.assertEqual(back['shot']['fields'], director.normalize_fields(HOME))

    def test_explicit_action_change_during_travel_and_after_exit(self):
        held = dict(HOME, active_action='Drum in place.')
        replace = shot('', action_mode='ongoing', action='Sway in place.', user_action=True)
        parts = conversation.decode(plan(GAME, beat(), replace, beat()), held, entry_seconds=20)
        self.assertEqual([p['shot']['fields'].get('active_action') for p in parts],
                         [None] + ['Sway in place.']*3)
        fields = parts[-1]['shot']['fields']
        back, = conversation.decode(plan(dict(op='exit')), fields)
        self.assertEqual(back['shot']['fields']['active_action'], 'Sway in place.')
        stopped, = conversation.decode(plan(dict(op='exit'), shot(action_mode='stop')), fields)
        self.assertNotIn('active_action', stopped['shot']['fields'])
        parts = conversation.decode(plan(dict(op='goal'), beat(), replace), fields)
        self.assertEqual(parts[-1]['shot']['action_mode'], 'ongoing')
        parts = conversation.decode(plan(dict(op='goal'), beat(), shot(action_mode='stop')), fields)
        self.assertNotIn('active_action', parts[-1]['shot']['fields'])
        parts = conversation.decode(plan(dict(GAME, op='enter_goal'), beat(), beat()), fields)
        self.assertTrue(all('active_action' not in p['shot']['fields'] for p in parts))
        stopped, = conversation.decode(plan(dict(op='keep'), shot(action_mode='stop')), fields)
        idle_text = idle.idle_request(dict(fields=stopped['shot']['fields']), GUEST, None, None)[2]['prompt']
        self.assertNotIn('Sway', idle_text)
        self.assertIn('stays in place', idle_text)
        self.assertEqual(idle_text.count('Camera:'), 1)

    def test_plain_location_edit_and_silent_world_switch(self):
        held = dict(HOME, active_action='Drum in place.')
        walk = shot(action_mode='ongoing', action='Walk down the road.',
                    changes=[dict(field='scene', value='A garden')])
        part, = conversation.decode(plan(dict(op='keep'), walk), held)
        self.assertEqual(part['shot']['fields']['active_action'], held['active_action'])
        self.assertFalse(part['shot']['action'])
        fields = dict(held, active_action='Stay silent.', active_action_silent=True)
        for world in (GAME, dict(GAME, world='Harbor'), dict(op='exit')):
            part, = conversation.decode(plan(world, beat()), fields, entry_seconds=5)
            fields = part['shot']['fields']
            self.assertNotIn('active_action_silent', fields)
            self.assertNotIn('active_action', fields)

    async def test_spoken_exits_reach_the_director_not_call_controls(self):
        from app import server, timeline
        messages = ('离开游戏', '回到现实', '你退出这个世界', '你退出了这个世界',
                    '回到正常生活', '你又回到了正常的生活里面', '你从这把游戏里面退出来了')
        with TemporaryDirectory() as d, patch.object(server, 'RUN', Path(d)), \
                patch.object(server, 'sessions', {}), patch.object(server, 'reply', AsyncMock()), \
                patch.object(timeline, 'append'), patch.object(idle, 'interrupt'), \
                patch.object(idle, 'set_anchor', AsyncMock()):
            s = server.Session(GUEST['id'], '')
            server.sessions[s.id] = s
            director.commit(s, 0, s.cid, enter(), None, GUEST)
            for message in messages:
                response = await server.message(s.id, server.Message(text=message))
                self.assertNotIn('control', response, message)
                await s.reply_task
                server.reply.assert_awaited_with(s, message, False)
                self.assertFalse(s.closed)

    async def test_unpublished_world_change_is_not_durable(self):
        from app import native_worker, server, timeline
        with TemporaryDirectory() as d, patch.object(server, 'RUN', Path(d)), \
                patch.object(timeline, 'append'), patch.object(timeline, 'emit'), \
                patch.object(native_worker.guard, 'ensure', AsyncMock(return_value={})), \
                patch.object(native_worker.media, 'render', AsyncMock(side_effect=RuntimeError('fixture failure'))):
            for fields, instruction in [(HOME, GAME), (enter(), dict(op='exit'))]:
                s = server.Session(GUEST['id'], '')
                original = director.commit(s, 0, s.cid, fields, None, GUEST)
                s.new_revision(s.cid, '')
                s.shot_record = original
                s.directed_parts = conversation.decode(plan(instruction), fields)
                s.texts.append((s.revision, '走吧'))
                task = asyncio.create_task(native_worker.worker(s))
                try:
                    async with asyncio.timeout(4):
                        while s.texts or s.active_render:
                            await asyncio.sleep(.01)
                    errors = [e['message'] for e in s.events if e['event'] == 'error']
                    self.assertEqual(errors, ['fixture failure'])
                    self.assertEqual(director.load(s), original)
                    self.assertFalse(s.pending)
                finally:
                    s.closed = True
                    await task

    def test_quiet_exit_cuts_once_and_does_not_latch(self):
        part, = conversation.decode(plan(dict(op='exit'), shot('')), enter())
        req = latent.request([''], None, directions=[part['shot']])
        self.assertEqual(req['audio'], 'none')
        self.assertIn(director.CHAT_CAMERA, req['prompt'])
        self.assertEqual(part['shot']['fields'], director.normalize_fields(HOME))
        self.assertEqual(latent.request(['你好'], None, directions=[dict(fields=HOME)])['audio'], 'generate')

    def test_incomplete_world_cannot_be_committed(self):
        with TemporaryDirectory() as d:
            s = SimpleNamespace(directory=Path(d))
            for fields in (dict(HOME, camera_mode='Side view'), dict(enter(), world_return={'identity':'other'})):
                with self.assertRaises(ValueError):
                    director.commit(s, 0, GUEST['id'], fields, None, GUEST)
            self.assertFalse((s.directory/'shot.json').exists())

    def test_exit_keeps_live_action_discards_stale_lens_and_trailing_shots(self):
        fields = dict(enter(), pose='Crouching', active_action='Hop in place')
        bad = shot('回来了。', action_mode='ongoing', action='Hover over the bridge',
                   camera='Orbit the arena', changes=[dict(field='style', value='Pixel art')])
        parts = conversation.decode(plan(dict(op='exit'), bad, beat('再来！')), fields)
        self.assertEqual(len(parts), 1)
        direction = parts[0]['shot']
        self.assertTrue(direction['reset'])
        self.assertEqual(direction['fields'], dict(director.normalize_fields(HOME), active_action='Hop in place'))
        prompt = latent.request(['回来了。'], None, directions=[direction])['prompt']
        self.assertIn(director.CHAT_CAMERA, prompt)
        self.assertNotIn(director.FULL_VIEW, prompt)
        self.assertIn('Home studio', prompt)
        self.assertIn('Hop in place', prompt)
        for value in ('Orbit', 'Hover', 'Crouching', 'Pixel art', GAME['camera_mode']):
            self.assertNotIn(value, prompt)
        self.assertFalse(director.lens.directed(conversation.decode(plan(dict(op='keep')), HOME)[0]['shot']))

    def test_legacy_normal_plan_is_unchanged_and_world_is_session_local(self):
        normal = plan(dict(op='keep'), shot(camera='Track left'))
        old = {k:v for k,v in normal.items() if k != 'world'}
        self.assertEqual(conversation.decode(json.dumps(old), HOME), conversation.decode(normal, HOME))
        self.assertEqual(director.describe(HOME), 'Lan. Orange coat. Home studio. Skylight. Watercolor.')
        with TemporaryDirectory() as a, TemporaryDirectory() as b:
            director.commit(SimpleNamespace(directory=Path(a)), 0, GUEST['id'], enter(), None, GUEST)
            self.assertNotIn('world', director.load(SimpleNamespace(directory=Path(b)))['fields'])

    def test_stage_replacement_cast_and_restoration(self):
        fields = enter()
        self.assertEqual(fields['world_return'], {k:HOME[k] for k in director.ENVIRONMENT if k in HOME})
        self.assertEqual(fields['identity'], HOME['identity'])
        movie = dict(GAME, world='Fog Harbor movie', scene='Dock', camera_mode='Crane shot', style='Noir')
        switched = conversation.decode(plan(movie), fields)[0]['shot']
        self.assertTrue(switched['changed'] and switched['reset'])
        actor = director.guest_profile(dict(name='Lila', identity='Lila', visual='Red hair', persona='Singer'))
        cast = director.recast_fields(switched['fields'], actor)
        self.assertEqual(cast, dict(switched['fields'], identity='Lila'))
        exit_shot = shot(changes=[dict(field='scene', value='Dock')], reset=True)
        restored = conversation.decode(plan(dict(op='exit'), exit_shot), cast)[0]['shot']
        self.assertTrue(restored['reset'])
        self.assertEqual(restored['fields'], dict(director.normalize_fields(HOME), identity='Lila'))
        self.assertNotIn('Fog Harbor', director.describe(restored['fields'], actor))

    def test_style_only_even_when_model_resets(self):
        fields = dict(enter(), active_action='Wave')
        edit = shot(changes=[dict(field='style', value='3D'), dict(field='scene', value='Unwanted')],
                    camera='Pan', reset=True, action_mode='stop')
        result = conversation.decode(plan(dict(op='style'), edit), fields)[0]['shot']
        self.assertEqual(result['fields'], dict(fields, style='3D'))
        self.assertEqual(result['edits'], {'style':'3D'})
        self.assertFalse(director.lens.directed(result))

    def test_commit_reopen_idle_and_long_continuation(self):
        with TemporaryDirectory() as d:
            session = SimpleNamespace(directory=Path(d))
            director.commit(session, 0, GUEST['id'], enter(), None, GUEST)
            record = director.load(session)
            self.assertEqual(record['guest'], GUEST)
            parts = conversation.decode(plan(dict(op='keep'), shot('我们穿过长长的走廊，发现了尽头的宝箱。'*5,
                                        camera='Track right', camera_source='Track right')), record['fields'], message='Track right')
            self.assertGreater(len(parts), 1)
            prompts = [idle.idle_request(dict(record, tail='old'), GUEST, 'tail.png', None)[2]['prompt']]
            for p in parts:
                prompts.append(latent.request([p['text']], None, character=GUEST, directions=[p['shot']])['prompt'])
            self.assertIn('Track right', prompts[1])
            self.assertEqual(record['fields']['world_rules'], GAME['world_rules'])
            for i, prompt in enumerate(prompts):
                for key in ('world', 'style'):
                    self.assertIn(GAME[key], prompt)
                for key in ('camera_mode', 'scene'):
                    if i == 0 and key == 'scene':
                        self.assertNotIn(GAME[key], prompt)
                        self.assertIn('Camera: Side scrolling.', prompt)
                    else:
                        self.assertIn(GAME[key], prompt)
                self.assertIn('Turquoise hair', prompt)
                self.assertNotIn(HOME['scene'], prompt)
                if i != 1:
                    self.assertNotIn('Track right', prompt)
            with self.assertRaises(ValueError):
                director.commit(session, 0, GUEST['id'], HOME, None, GUEST)
            self.assertEqual(director.load(session), record)

    def test_window_budget_after_dialogue_splitting(self):
        for n in (1, 2, 3, 4, 5, 6, 8):
            raw = plan(dict(GAME, op='enter_goal'), *(beat() for _ in range(n)))
            if 2 <= n <= 5:
                parts = conversation.decode(raw, HOME)
                self.assertEqual(len(parts), n)
                self.assertLessEqual(len(parts)*latent.WINDOW, 30*24)
            else:
                with self.assertRaises(ValueError):
                    conversation.decode(raw, HOME)
        with self.assertRaises(ValueError):
            conversation.decode(plan(dict(op='goal'), beat('太长。'*30), beat()), enter())

    def test_wordless_audio_is_explicit_and_never_latches(self):
        parts = conversation.decode(plan(dict(op='goal'), beat(), beat('冲啊！'), beat()), enter())
        for p in parts:
            req = latent.request([p['text']], None, directions=[p['shot']])
            self.assertEqual(req['audio'], 'generate')
            self.assertIn('Wind and footsteps', req['prompt'])
            self.assertEqual('<d>' in req['prompt'], bool(p['text']))
            self.assertEqual(p['shot']['fields'], enter())
            if not p['text']:
                with self.assertRaises(ValueError):
                    latent.validate(req, [''])
        with self.assertRaises(ValueError):
            latent.request([''], None, directions=[dict(fields=enter())])
        with self.assertRaises(ValueError):
            conversation.decode(plan(dict(op='goal'), beat(), beat() | dict(sound='bad || <d>')), enter())
        with self.assertRaises(ValueError):
            conversation.decode(plan(dict(GAME, camera_mode='bad || <d>')), HOME)
        silent = dict(enter(), active_action_silent=True, active_action='Remain silent.')
        for p in conversation.decode(plan(dict(op='goal'), beat(), beat('冲啊！')), silent):
            self.assertEqual(latent.request([p['text']], None, directions=[p['shot']])['audio'], 'none')

    async def test_retry_cannot_drop_world_or_recast_title_character(self):
        initial = plan(dict(GAME, op='enter_goal'), beat())
        repaired = plan(dict(op='keep'), beat(), beat('来了。'))
        for data in (initial, repaired):
            data['role'] = dict(target='guest', name='Stranger', identity='Stranger', visual='Red hair', persona='Host')
        record = dict(version=1, fields=HOME, preset=GUEST['id'], guest=GUEST)
        s = SimpleNamespace(revision=1, cid=GUEST['id'], history=[], history_version=1, prompt='', closed=False)
        call = AsyncMock(side_effect=[(json.dumps(d), {}) for d in (initial, repaired)])
        with patch.object(director, 'load', return_value=record), patch.object(conversation, 'call', call):
            result = await conversation.prepare(s, 'Start the race', 'unused', Trace())
        self.assertEqual(call.await_count, 2)
        self.assertEqual(result['record'], record)
        for p in result['parts']:
            self.assertEqual(p['shot']['fields'], enter())
            self.assertTrue(p['shot']['cutscene'])


if __name__ == '__main__':
    unittest.main()
