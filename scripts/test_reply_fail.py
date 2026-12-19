"""Offline director replay through the release reply queue. No GPU or provider."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from jsonschema import ValidationError

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT/'docs/reply-fail-20261218'
sys.path.insert(0, os.getenv('H3_TEST_RELEASE', str(ROOT/'releases/latent-20261214-live')))
from app import conversation, director, engine, idle, latent, server, timeline


def samples(name):
    return json.loads((FIXTURES/f'{name}.json').read_bytes())


class SustainedMotion(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(server, 'RUN', self.tmp))
        self.enterContext(patch.object(engine, 'CONF', self.tmp/'engine.json'))
        self.enterContext(patch.object(conversation, 'REJECTION_DIR', self.tmp/'diagnostics'))
        self.enterContext(patch.dict(os.environ, H3_PIPELINE_TIMELINE=str(self.tmp/'trace.jsonl')))
        self.addCleanup(timeline.flush)

    async def submit(self, row, responses, **state):
        s = server.Session(director.PRESET, '')
        s.language = s.preference = s.ui_language = 'zh'
        s.new_revision(s.cid, '')
        fields = dict(director.load(s)['fields'], world='Arena', world_rules='Combat on foot',
                      camera_mode='Third-person tracking', scene='Arena floor', world_return={}, **state)
        director.commit(s, 0, s.cid, fields, None)
        original = director.load(s)
        call = AsyncMock(side_effect=[raw if isinstance(raw, Exception) else (raw, {}) for raw in responses])
        with patch.object(conversation, 'call', call):
            await server._reply(s, row['message'])
        timeline.flush()
        self.assertEqual(call.await_count, len(responses))
        self.assertFalse(s.api_waiting)
        self.assertEqual(director.load(s), original)  # Publication owns the commit.
        return s, call

    def check_performance(self, s):
        self.assertTrue(s.texts and s.texts[0][1].strip(), s.events)
        parts = s.directed_parts
        self.assertEqual(parts[0]['shot']['action_mode'], 'ongoing')
        active = parts[0]['shot']['fields']['active_action']
        self.assertTrue(active.strip() and active.isascii())
        for part in parts:
            shot = part['shot']
            self.assertEqual(shot['fields']['active_action'], active)
            self.assertEqual(shot['fields']['world'], 'Arena')
            request = latent.request([part['text']], None, directions=[shot])
            self.assertIn(active.rstrip(' .'), request['prompt'])
            self.assertIn(part['text'], request['prompt'])
        actor = director.CATALOG[s.cid]
        record = dict(s.shot_record, fields=parts[-1]['shot']['fields'])
        self.assertIn(active, idle.idle_request(record, actor, None, None)[2]['prompt'])

    async def test_fresh_director_answers(self):
        for row in samples('after'):
            with self.subTest(revision=row['revision']):
                s, _ = await self.submit(row, [row['calls'][0]['raw']])
                self.check_performance(s)
                self.assertFalse((conversation.REJECTION_DIR/f'{s.id}.jsonl').exists())

    async def test_local_label_repair_or_translation_of_real_rejections(self):
        for row in samples('repair'):
            with self.subTest(revision=row['revision']):
                bad, good = (c['raw'] for c in row['calls'])
                action = json.loads(bad)['shots'][0]['action']
                s, call = await self.submit(row, [bad] if action.isascii() else [bad, good])
                self.check_performance(s)
                if action.isascii():
                    self.assertEqual(s.directed_parts[0]['shot']['fields']['active_action'], action)
                    self.assertFalse((conversation.REJECTION_DIR/f'{s.id}.jsonl').exists())
                    self.assertTrue(any(t['stage']=='director_normalized' for t in s.trace.spans))
                    continue
                messages = call.await_args.args[0]
                self.assertEqual(messages[-2]['content'], bad)
                self.assertEqual(messages[-1]['content'], row['calls'][1]['repair'])
                self.assertIn('shots[0]: action must be printable ASCII', messages[-1]['content'])
                self.assertNotIn('持续', json.dumps(s.trace.export(), ensure_ascii=False))
                log = conversation.REJECTION_DIR/f'{s.id}.jsonl'
                self.assertEqual(json.loads(log.read_text('utf8'))['raw'], bad)

    async def test_repeat_failure_records_both_attempts_and_keeps_dialogue(self):
        row = samples('before')[1]
        bad = row['calls'][0]['raw']
        s, _ = await self.submit(row, [bad, bad])
        self.assertEqual(s.texts[0][1], ''.join(json.loads(bad)['shots'][0]['reply']))
        self.assertEqual(s.directed_parts[0]['shot']['fields'], director.load(s)['fields'])
        self.assertTrue(any(t.get('recovery') == 'dialogue' for t in s.trace.spans))
        self.assertFalse(any(e.get('stage') == 'reply' for e in s.events))
        log = conversation.REJECTION_DIR/f'{s.id}.jsonl'
        failures = [json.loads(line) for line in log.read_text('utf8').splitlines()]
        self.assertEqual([(e['stage'], e['attempt']) for e in failures],
                         [('director_retry', 1), ('director_rejected', 2)])
        for e in failures:
            self.assertEqual((e['revision'], e['raw']), (s.revision, bad))
            self.assertIn('shots[0]: action must', e['detail'])

    def test_invalid_motion_is_still_rejected(self):
        raw = samples('after')[0]['calls'][0]['raw']
        for edit in [dict(action=' '), dict(action_mode='once', action=''), dict(action='转圈'),
                     dict(action_name='持续攻击'), dict(action_name='bad | label'), dict(camera='<d>'),
                     dict(action_mode='keep'), dict(action_mode='silence'), dict(action_mode='stop'),
                     dict(action_mode='keep', action='', action_name='', conflicts_active=True),
                     dict(action_mode='forever'), dict(conflicts_active='true'), dict(action=42)]:
            with self.subTest(edit=edit), self.assertRaises((ValueError, ValidationError)):
                data = json.loads(raw)
                data['shots'][0].update(edit)
                conversation.decode(data, {})

    async def test_schema_rejection_reports_path_without_echoing_instance(self):
        row = samples('after')[0]
        good = row['calls'][0]['raw']
        data = json.loads(good)
        data['shots'][0]['action'] = {'bad-mode': 1}
        s, call = await self.submit(row, [json.dumps(data), good])
        self.check_performance(s)
        self.assertIn('$.shots[0].action', call.await_args.args[0][-1]['content'])
        self.assertNotIn('bad-mode', json.dumps(s.trace.export()))


    async def test_motion_variants_are_repaired_in_one_call(self):
        for mode in (' KEEP ', 'On_Going', 'onging', 'continuous', '错别字', 'once', None):
            with self.subTest(mode=mode):
                shot = dict(actionMode=mode, ACTION='Swing the sword.', reply='来了！',
                            conflictsActive='FALSE', reset='0', extra=12, vocal='SPEECH')
                raw = json.dumps(dict(Shots=shot, world={'op':'KEEP', 'extra':2}, debug=True))
                s, _ = await self.submit(dict(message='你持续放大招'), ['```json\n'+raw+'\n```'])
                self.check_performance(s)
                self.assertEqual(s.directed_parts[0]['shot']['fields']['active_action'], 'Swing the sword.')

    async def test_inherit_one_off_stop_and_silence(self):
        for mode, action, expected in [('keep','Wave once.','once'),('keep','','keep'),
                                        ('STOP','Wave.','stop'),('Silence','Wave.','silence')]:
            with self.subTest(mode=mode):
                data = json.loads(samples('after')[0]['calls'][0]['raw'])
                data['shots'][0].update(action_mode=mode, action=action, action_name='Wave',
                                        conflicts_active='true', reply='好。')
                s, _ = await self.submit(dict(message='测试'), [json.dumps(data)], active_action='March.')
                part = s.directed_parts[0]
                self.assertEqual(part['shot']['action_mode'], expected)
                if expected == 'keep':
                    self.assertEqual(part['shot']['fields']['active_action'], 'March.')
                    self.assertFalse(part['shot']['conflicts_active'])
                if expected == 'silence':
                    self.assertFalse(part['text'])
                    self.assertTrue(part['shot']['fields']['active_action_silent'])
                if expected == 'stop':
                    self.assertNotIn('active_action', part['shot']['fields'])

    async def test_name_only_movement_and_quiet_shot_do_not_latch_silence(self):
        data = dict(world='GOAL', shots=[dict(action_mode='On-going', action_name='March in place')])
        s, _ = await self.submit(dict(message='你持续踏步'), [json.dumps(data)])
        part, = s.directed_parts
        self.assertEqual(part['shot']['fields']['active_action'], 'March in place')
        self.assertNotIn('active_action_silent', part['shot']['fields'])
        self.assertEqual(latent.request([''], None, directions=[part['shot']])['audio'], 'none')

    async def test_slots_edits_and_protocol_fields(self):
        changes = [dict(field='Outfit', value='Blue coat'), dict(field='outfit', value='White coat'),
                   dict(field='identity', value='Other'), dict(field='lighting', value=None)]
        for edits in (changes, dict(Outfit='White coat', identity='Other')):
            shot = dict(reply={'S03':'再来！','s1':'来了。'}, changes=edits, action='Player’s hands\nclap.')
            data = dict(role='Keep', language=dict(target='ZH', unused=9), requestedSeconds='0', shots=[shot])
            s, _ = await self.submit(dict(message='你和机器人持续战斗'), [json.dumps(data)])
            self.check_performance(s)
            self.assertEqual(s.texts[0][1], '来了。再来！')
            first = s.directed_parts[0]['shot']
            self.assertEqual(first['edits'], {'outfit':'White coat'})
            self.assertEqual(first['fields']['active_action'], "Player's hands clap.")
            self.assertEqual(first['fields']['identity'], director.load(s)['fields']['identity'])

    async def test_broken_response_never_commits_untrusted_state(self):
        row = dict(message='你好')
        for bad in ('{', 'null', '[]', '{"shots":[]}', '{"reply":"<d>bad</d>"}'):
            with self.subTest(bad=bad):
                s, _ = await self.submit(row, [bad, bad])
                self.assertEqual(s.texts[0][1], '嗯。')
                self.assertEqual(s.directed_parts[0]['shot']['action_mode'], 'once')
                self.assertEqual(s.directed_parts[0]['shot']['fields'], director.load(s)['fields'])
                self.assertTrue(any(t.get('recovery') == 'reaction' for t in s.trace.spans))
        s, _ = await self.submit(row, ['{','{'], active_action_silent=True, active_action='Stay silent.')
        self.assertEqual(s.texts[0][1], '')
        self.assertEqual(s.directed_parts[0]['shot']['fields'], director.load(s)['fields'])

    async def test_failed_translation_or_partial_world_cannot_change_cast(self):
        row = dict(message='试一下')
        bad = json.dumps(dict(world={'op':'enter','world':'Elsewhere'}, role='unknown-cast', language='en',
                              shots=[dict(action_mode='ongoing', action='奔跑', reply='看那边！', reset=True)]))
        for second in (bad, TimeoutError(), 'not JSON'):
            with self.subTest(second=second):
                s, _ = await self.submit(row, [bad, second])
                self.assertEqual(s.texts[0][1], '看那边！')
                self.assertEqual(s.directed_parts[0]['shot']['fields'], director.load(s)['fields'])
                self.assertEqual(s.shot_record['preset'], s.cid)
                self.assertEqual(s.language, 'zh')

    async def test_superseded_repair_cannot_queue_a_fallback(self):
        s = server.Session(director.PRESET, '')
        async def stale(messages, *args, **kwargs):
            if len(messages) > 2:
                s.new_revision(s.cid, '')
                raise TimeoutError()
            return '{', {}
        with patch.object(conversation, 'call', stale), self.assertRaises(asyncio.CancelledError):
            await server._reply(s, '你好')
        self.assertFalse(s.texts)
        self.assertFalse(s.api_waiting)


if __name__ == '__main__':
    unittest.main()
