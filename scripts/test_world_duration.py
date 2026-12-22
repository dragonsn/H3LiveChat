"""World entry budgets against the release, with isolated state and no GPU."""
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from scripts.test_world_state import GAME, GUEST, HOME, beat, enter, plan, shot
from app import conversation, director, engine, idle, latent, native_worker, server, timeline
from jsonschema import ValidationError


class WorldDuration(unittest.IsolatedAsyncioTestCase):
    def test_all_seconds_and_both_entry_modes(self):
        for op in ('enter', 'enter_goal'):
            for seconds in range(5, 61):
                raw = plan(dict(GAME, op=op), beat(), beat())
                parts = conversation.decode(raw, HOME, entry_seconds=seconds)
                self.assertEqual(len(parts), (seconds + 4)//5)
                frames = sum(p['shot']['entry_frames'] for p in parts)
                self.assertTrue((seconds-.5)*24 <= frames <= seconds*24 <= 1440)
                self.assertEqual([p['shot']['reset'] for p in parts], [True]+[False]*(len(parts)-1))
                self.assertTrue(all(p['shot']['cutscene'] and p['shot']['fields']==enter() for p in parts))
                self.assertTrue(all(p['shot']['entry_frames'] <= 119 for p in parts))

    def test_ceiling_even_with_all_new_scenes(self):
        changes = [beat() | dict(changes=[dict(field='scene', value=f'Pier {i}')]) for i in range(12)]
        parts = conversation.decode(plan(GAME, *changes), HOME, entry_seconds=60)
        self.assertTrue(all(p['shot']['changed'] for p in parts))
        self.assertEqual(sum(p['shot']['entry_frames'] for p in parts), 1428)
        with self.assertRaises(ValidationError):
            conversation.decode(plan(GAME, *changes, beat()), HOME, entry_seconds=60)
        with self.assertRaises(ValueError):
            conversation.decode(plan(GAME, beat('故事。'*50)), HOME, entry_seconds=30)
        for n in (4, 61, False, 5.5):
            with self.assertRaises(ValueError):
                conversation.decode(plan(GAME), HOME, entry_seconds=n)

    def test_no_goal_short_plan_camera_effects_and_silence_reset(self):
        raw = json.dumps(plan(GAME, shot('', camera='Track the clouds')))
        parts = conversation.decode(raw, HOME, entry_seconds=30)
        self.assertEqual(len(parts), 6)
        self.assertEqual(parts[0]['shot']['camera'], 'Track horizontally with the lead at the same scale on the side axis.')
        self.assertFalse(parts[0]['shot']['action'])
        self.assertEqual(len({p['shot']['action'] for p in parts[1:]}), 5)
        for p in parts:
            req = latent.request([''], None, directions=[p['shot']])
            self.assertEqual(req['audio'], 'generate')
            self.assertNotIn('<d>', req['prompt'])
        silent = dict(HOME, active_action_silent=True, active_action='Remain silent.')
        for p in conversation.decode(raw, silent, entry_seconds=30):
            self.assertEqual(latent.request([''], None, directions=[p['shot']])['audio'], 'generate')
        quiet = plan(GAME, shot('', action_mode='silence', user_action=True))
        for p in conversation.decode(quiet, silent, entry_seconds=30):
            self.assertEqual(latent.request([''], None, directions=[p['shot']])['audio'], 'none')

    def test_only_first_entry_gets_budget(self):
        active = enter()
        for raw, fields in [
            (plan(dict(op='keep')), HOME),
            (plan(dict(op='goal'), beat(), beat()), active),
            (plan(dict(op='style'), shot(changes=[dict(field='style', value='3D')])), active),
            (plan(dict(GAME, world='Another game')), active),
            (plan(dict(GAME, world='Another game', op='enter_goal'), beat(), beat()), active),
            (plan(dict(op='exit')), active),
        ]:
            original = json.dumps(raw)
            self.assertEqual(conversation.decode(original, fields, entry_seconds=60),
                             conversation.decode(original, fields))

    async def test_save_while_directing_applies_only_to_next_entry(self):
        with TemporaryDirectory() as tmp, patch.object(server, 'sessions', {}), \
                patch.object(server, 'RUN', Path(tmp)), patch.object(timeline, 'append'), \
                patch.object(engine, 'CONF', Path(tmp)/'engine.json'):
            s = server.Session(GUEST['id'], '')
            server.sessions[s.id] = s
            s.language = s.ui_language = 'zh'
            s.preference = None
            director.commit(s, 0, s.cid, HOME, None, GUEST)
            budgets = []

            async def respond(messages, *args, **kw):
                budgets.append(json.loads(messages[1]['content'])['entry_budget'])
                await server.save_options(dict(debug=dict(world_cutscene_seconds=60)))
                return json.dumps(plan(GAME, beat())), {}

            with patch.object(conversation, 'call', respond):
                for seconds, count in [(30, 6), (60, 12)]:
                    result = await conversation.prepare(s, '进入游戏', 'unused', s.trace)
                    self.assertEqual(budgets[-1], dict(seconds=seconds, shots=count))
                    self.assertEqual(len(result['parts']), count)
                    self.assertEqual(result['timing']['requested_seconds'], seconds)
                    self.assertNotIn('world_cutscene_seconds', engine.generation_options(s.debug))
            self.assertEqual(engine.load()['debug']['world_cutscene_seconds'], 60)
            self.assertEqual(len(budgets), 2)

    async def test_new_input_cancels_pending_render_and_remaining_shots(self):
        started = asyncio.Event()
        async def render(*args, cancelled, **kwargs):
            started.set()
            while not cancelled():
                await asyncio.sleep(.01)
            raise native_worker.media.Superseded()

        with TemporaryDirectory() as tmp, patch.object(server, 'sessions', {}), \
                patch.object(server, 'RUN', Path(tmp)), patch.object(timeline, 'append'), \
                patch.object(timeline, 'emit'), patch.object(idle, 'interrupt'), \
                patch.object(idle, 'set_anchor', AsyncMock()), patch.object(server, 'reply', AsyncMock()), \
                patch.object(native_worker.guard, 'ensure', AsyncMock(return_value={})), \
                patch.object(native_worker.media, 'render', AsyncMock(side_effect=render)) as gpu:
            s = server.Session(GUEST['id'], '')
            server.sessions[s.id] = s
            s.new_revision(s.cid, '')
            original = director.commit(s, 0, s.cid, HOME, None, GUEST)
            s.shot_record = original
            s.directed_parts = conversation.decode(plan(GAME), HOME, entry_seconds=60)
            s.texts.append((s.revision, ''))
            task = asyncio.create_task(native_worker.worker(s))
            try:
                async with asyncio.timeout(4):
                    await started.wait()
                    await server.message(s.id, server.Message(text='回到现实'))
                    await s.reply_task
                    while s.active_render:
                        await asyncio.sleep(.01)
                self.assertEqual(gpu.await_count, 1)
                self.assertFalse(s.pending or s.pipeline_outstanding)
                self.assertEqual(director.load(s), original)
                server.reply.assert_awaited_once_with(s, '回到现实', False)
            finally:
                s.closed = True
                await task
