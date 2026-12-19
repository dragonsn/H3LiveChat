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
from app import conversation, director, idle, latent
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


class Worlds(unittest.IsolatedAsyncioTestCase):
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
        self.assertEqual(part['shot']['fields'], HOME)
        self.assertEqual(latent.request(['你好'], None, directions=[dict(fields=HOME)])['audio'], 'generate')

    def test_incomplete_world_cannot_be_committed(self):
        with TemporaryDirectory() as d:
            s = SimpleNamespace(directory=Path(d))
            for fields in (dict(HOME, camera_mode='Side view'), dict(enter(), world_return={'identity':'other'})):
                with self.assertRaises(ValueError):
                    director.commit(s, 0, GUEST['id'], fields, None, GUEST)
            self.assertFalse((s.directory/'shot.json').exists())

    def test_exit_discards_stale_lens_action_and_trailing_shots(self):
        fields = dict(enter(), pose='Crouching', active_action='Hop in place')
        bad = shot('回来了。', action_mode='ongoing', action='Hover over the bridge',
                   camera='Orbit the arena', changes=[dict(field='style', value='Pixel art')])
        parts = conversation.decode(plan(dict(op='exit'), bad, beat('再来！')), fields)
        self.assertEqual(len(parts), 1)
        direction = parts[0]['shot']
        self.assertTrue(direction['reset'])
        self.assertEqual(direction['fields'], HOME)
        prompt = latent.request(['回来了。'], None, directions=[direction])['prompt']
        self.assertIn(director.CHAT_CAMERA, prompt)
        self.assertIn('Home studio', prompt)
        for value in ('Orbit', 'Hover', 'Hop in place', 'Crouching', 'Pixel art', GAME['camera_mode']):
            self.assertNotIn(value, prompt)
        self.assertFalse(conversation.decode(plan(dict(op='keep')), HOME)[0]['shot']['camera'])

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
        self.assertEqual(restored['fields'], dict(HOME, identity='Lila'))
        self.assertNotIn('Fog Harbor', director.describe(restored['fields'], actor))

    def test_style_only_even_when_model_resets(self):
        fields = dict(enter(), active_action='Wave')
        edit = shot(changes=[dict(field='style', value='3D'), dict(field='scene', value='Unwanted')],
                    camera='Pan', reset=True, action_mode='stop')
        result = conversation.decode(plan(dict(op='style'), edit), fields)[0]['shot']
        self.assertEqual(result['fields'], dict(fields, style='3D'))
        self.assertEqual(result['edits'], {'style':'3D'})
        self.assertFalse(result['camera'])

    def test_commit_reopen_idle_and_long_continuation(self):
        with TemporaryDirectory() as d:
            session = SimpleNamespace(directory=Path(d))
            director.commit(session, 0, GUEST['id'], enter(), None, GUEST)
            record = director.load(session)
            self.assertEqual(record['guest'], GUEST)
            parts = conversation.decode(plan(dict(op='keep'), shot('我们穿过长长的走廊，发现了尽头的宝箱。'*5,
                                        camera='Track right')), record['fields'])
            self.assertGreater(len(parts), 1)
            prompts = [idle.idle_request(dict(record, tail='old'), GUEST, 'tail.png', None)[2]['prompt']]
            for p in parts:
                prompts.append(latent.request([p['text']], None, character=GUEST, directions=[p['shot']])['prompt'])
            self.assertIn('Track right', prompts[1])
            for i, prompt in enumerate(prompts):
                for key in ('world', 'world_rules', 'camera_mode', 'scene', 'style'):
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
