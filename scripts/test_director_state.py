"""Offline contract, prompt and publication tests. No network or GPU."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from jsonschema import ValidationError
# Exercise the same application as the world tests, never a historical
# release patched into a second, incompatible protocol.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import conversation, director, handoff, idle, latent, native_asr, pipeline, server
from app.profiling import Trace


def shot(mode='keep', action='', conflict=False, **kw):
    return dict(reply='好。', action_mode=mode, conflicts_active=conflict,
                action_name='', action=action, camera='', reset=False, changes=[]) | kw


def decode(*shots, before=None, greeting=False):
    return conversation.decode(json.dumps(dict(shots=shots)), before or {}, greeting=greeting)


def prompt(part):
    return latent.request([part['text']], None, directions=[part['shot']])


ACTOR = dict(id='studio', prompt_name='Lan', prompt_identity='an adult performer')
HELD = dict(active_action='Move in a circle.', outfit='Blue shirt.')


class DirectorTests(unittest.TestCase):
    def test_multi_shot_and_one_shot_overlay(self):
        parts = decode(shot('ongoing', 'Move in a circle.'), shot('once', 'Wave once.'), shot())
        batch = latent.request([p['text'] for p in parts], None, directions=[p['shot'] for p in parts])
        for i, text in enumerate(batch['prompt'].split(' || ')):
            self.assertEqual(text.count(HELD['active_action']), 1)
            self.assertEqual('Wave once.' in text, i == 1)
            self.assertNotIn('Wave', json.dumps(parts[i]['shot']['fields']))
        self.assertEqual(decode(shot('once', 'Wave once.'))[0]['shot']['fields'], {})

    def test_incompatible_once_does_not_resurrect(self):
        first, second = decode(shot('once', 'Sit down once.', True), shot(), before=HELD)
        for part in (first, second):
            self.assertEqual(part['shot']['fields'], dict(outfit='Blue shirt.', framing=director.FULL_VIEW))
            self.assertNotIn(HELD['active_action'], prompt(part)['prompt'])
        self.assertNotIn('Sit down', prompt(second)['prompt'])

    def test_supplement_and_replacement(self):
        pose = dict(field='pose', value='Left hand on hip.')
        first, second = decode(shot(changes=[pose]), shot('ongoing', 'Walk forward.'), before=HELD)
        self.assertIn(pose['value'], prompt(first)['prompt'])
        self.assertIn(HELD['active_action'], prompt(first)['prompt'])
        self.assertEqual(second['shot']['fields'], dict(outfit='Blue shirt.', active_action='Walk forward.', framing=director.FULL_VIEW))

    def test_greeting_stop_reset_and_identity(self):
        self.assertEqual(decode(shot('stop'), before=HELD, greeting=True)[0]['shot']['fields'], HELD)
        self.assertEqual(decode(shot('stop'), before=HELD)[0]['shot']['fields'], dict(outfit='Blue shirt.'))
        self.assertEqual(decode(shot(reset=True), before=HELD)[0]['shot']['fields'], {})
        actor = director.CATALOG[director.PRESET]
        new = director.recast_fields(dict(HELD, scene='Studio.'), actor)
        self.assertEqual(new, dict(scene='Studio.', outfit='Blue shirt.', identity=director.cast_identity(actor)))
        with self.assertRaises(ValidationError):
            decode(shot(changes=[dict(field='identity', value='a dancer')]), before=HELD)

    def test_invalid_model_decisions(self):
        bad = [shot('ongoing'), shot('stop', 'Walk.'), shot(conflict=True), shot('unknown'),
               shot(conflict='false'), shot(changes=[dict(field='active_action', value='Walk.')]),
               shot(reply=''), shot('once', 'Move || Jump')]
        for key in ('action_mode', 'conflicts_active'):
            item = shot()
            del item[key]
            bad.append(item)
        for item in bad:
            with self.subTest(item=item), self.assertRaises((ValueError, ValidationError)):
                decode(item, before=HELD)

    def test_silence_suppresses_dialogue_until_stopped(self):
        first, second, third = decode(shot('silence', reply=''), shot(), shot('stop'))
        for part in (first, second):
            req = prompt(part)
            self.assertEqual(req['audio'], 'none')
            self.assertEqual(part['text'], '')
            self.assertNotIn('<d>', req['prompt'])
            self.assertIn(part['shot']['fields']['active_action'], req['prompt'])
        self.assertEqual(third['shot']['fields'], {})
        self.assertEqual(prompt(third)['audio'], 'generate')
        self.assertIn('<d>', prompt(third)['prompt'])

    def test_idle_with_and_without_tail(self):
        for tail in (None, 'prev.png'):
            _, audible, payload = idle.idle_request(dict(fields=HELD, tail=tail), ACTOR, 'ref.png', 'hum')
            self.assertFalse(audible)
            self.assertEqual(payload['audio'], 'none')
            self.assertEqual(payload['prompt'].count(HELD['active_action']), 1)
            self.assertNotIn('Quiet breathing', payload['prompt'])

    def test_stop_without_spoken_reply_is_not_persistent_silence(self):
        stop, chat = decode(shot('stop', reply=''), shot(), before=HELD)
        self.assertEqual(stop['shot']['fields'], dict(outfit='Blue shirt.'))
        self.assertEqual(prompt(stop)['audio'], 'none')
        self.assertIn(director.REST, prompt(stop)['prompt'])
        self.assertEqual(prompt(chat)['audio'], 'generate')

    def test_legacy_prompt_does_not_claim_latest_state(self):
        with TemporaryDirectory() as tmp:
            session = SimpleNamespace(directory=Path(tmp), events=[])
            (session.directory/'0001.attempt0.h3.request.json').write_text('{"prompt":"Old."}', 'utf8')
            with patch.object(server, 'get_session', return_value=session), \
                 patch.object(director, 'load', return_value={'fields':HELD}):
                info = server.last_prompt('lab', 1)
                self.assertEqual(info['prompt'], 'Old.')
                self.assertIsNone(info['state'])

    def test_panel_uses_published_snapshot(self):
        events = []
        for i, part in enumerate(decode(shot(), shot('stop'), before=HELD), 1):
            plan = part['shot']
            info = director.prompt_info(prompt(part), plan['fields'], i, 'continuation', plan)
            events.append(dict(event='segment', sequence=i, director_prompt=info))
        with patch.object(server, 'get_session', return_value=SimpleNamespace(events=events)):
            self.assertEqual(server.last_prompt('lab', 1)['state'], HELD)
            self.assertEqual(server.last_prompt('lab', 1)['action_source'], 'inherited')
            self.assertEqual(server.last_prompt('lab')['action_source'], 'none')


class PublishingTests(unittest.IsolatedAsyncioTestCase):
    async def test_cached_idle_has_prompt_without_rendering(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        cache = root/'runtime/einstein-idle'
        cache.mkdir(parents=True)
        (root/'runtime/anchor.png').write_bytes(b'test cache key')
        record = dict(version=1, preset=director.PRESET, fields=HELD, tail='anchor.png')
        session = SimpleNamespace(id='lab', cid=director.PRESET, revision=1, closed=False, debug={})
        with patch.object(director, 'ROOT', root), patch.object(idle, 'CACHE', cache), \
             patch.object(handoff, 'mode', return_value='off'), \
             patch.object(idle.lifecycle, 'ensure', AsyncMock()), \
             patch.object(director, 'load', return_value=record), \
             patch.object(idle, 'cached', side_effect=[None, dict(id='cached', session=session.id,
                 shot_scope=idle.refresh.scope(session.cid, HELD))]), \
             patch.object(idle, 'log'):
            item = await idle.api_idle_runner(session, dict(beat='breathe'))
        debug = item['director_prompt']
        self.assertEqual(debug['action_source'], 'inherited')
        self.assertIn(HELD['active_action'], debug['prompt'])

    async def test_audio_check_only_skipped_for_silence(self):
        session = SimpleNamespace(closed=False, revision=1)
        with patch.object(native_asr, 'read_audio', new=AsyncMock(return_value={'audio_empty':True})) as read, \
             patch.object(pipeline, 'cpu', new=AsyncMock(return_value={})):
            await pipeline.publish(session, Trace(), 1, 1, None, None, silent=True)
            read.assert_not_awaited()
            with self.assertRaises(pipeline.EmptyAudio):
                await pipeline.publish(session, Trace(), 2, 1, None, None)


if __name__ == '__main__':
    unittest.main()
