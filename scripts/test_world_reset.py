"""Offline world-boundary regressions. No provider or renderer."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('H3_TEST_RELEASE', str(ROOT))
from scripts.test_world_state import GAME, GUEST, HOME, Trace, conversation, director, idle, latent, plan, shot

COMMAND = '\u4f60\u7a7f\u8d8a\u5230\u4e86\u300a\u661f\u7403\u5927\u6218\u300b\u7684\u4e16\u754c'
DEST = dict(GAME, world='Star Wars', scene='A starship hangar.', lighting='Blue light.',
            camera_mode='Wide frontal view', style='Space opera.', color_grade='Silver.',
            world_rules='Droids repair damaged ships.')
OLD = dict(HOME, scene='A rooftop beside a bell tower.', surroundings='Tiled roofs.',
           ambient_light='Backstage glow.', lighting='Sunlight over the open sea.',
           style='Selfie lens.', color_grade='Deep crimson.', weather='Clear indoor air.',
           time_of_day='Noon.', pose='Reclining.', active_action='Rooftop parkour.',
           active_action_silent=True, active_full_body=True, framing='Close-up.', user_framing=True,
           user_fields=[*director.ENVIRONMENT, *director.AMBIENCE, 'pose', 'active_action', 'outfit'],
           attributes=[dict(target='microphone', property='held', value='yes', previous='', scope='scene_prop'),
                       dict(target='body', property='posture', value='Reclining.', previous='', scope='character'),
                       dict(target='ring', property='color', value='gold', previous='', scope='character')])
STALE = r'(?i)rooftop|bell tower|tiled roofs|backstage|open sea|selfie|crimson|indoor air|noon|reclining|parkour|microphone|close-up'
KEEP = dict(op='keep')


class WorldReset(IsolatedAsyncioTestCase):
    def test_entry_switch_repeat_split_idle_and_successor(self):
        for version in ('v1', 'v2'):
            debug = dict(prompt_version=version)
            for source in (None, GAME, DEST):
                before = dict(OLD)
                if source:
                    before.update(world=source['world'], world_rules=source['world_rules'],
                                  camera_mode='Close-up.', world_return=dict(scene='Home.'))
                echo = [dict(field=k, value=OLD[k]) for k in (*director.ENVIRONMENT, *director.AMBIENCE, 'pose')]
                echo.append(dict(field='outfit', value='Automatic costume.'))
                turn = shot('Hello. ' * 9, changes=echo, explicit_fields=[], action_mode='once',
                            action=OLD['active_action'])
                parts = conversation.decode(plan(DEST, turn), before, debug=debug)
                self.assertGreater(len(parts), 1)
                first = parts[0]['shot']
                self.assertTrue(first['reset'])
                self.assertEqual(director.intent(first), 'scene')
                fields = first['fields']
                self.assertTrue(director.valid_fields(fields))
                self.assertEqual(fields['user_fields'], ['outfit'])
                self.assertEqual(fields['attributes'], OLD['attributes'][-1:])
                self.assertEqual(fields['world_return']['scene'], 'Home.' if source else OLD['scene'])
                self.assertEqual(before['active_action'], OLD['active_action'])
                self.assertNotRegex(json.dumps(director.visible_fields(fields)), STALE)
                parts += conversation.decode(plan(KEEP), fields, debug=debug)
                for part in parts:
                    prompt = latent.request([part['text']], None, directions=[part['shot']], debug=debug)['prompt']
                    self.assertNotRegex(prompt, STALE)
                    for cue in ('Setting: Star Wars', 'starship hangar', 'Orange coat', 'Wide frontal view'):
                        self.assertIn(cue, prompt)
                    if version == 'v2':
                        self.assertIn('The person (S1) speaks in Chinese: <d>[Chinese] ', prompt)
                self.assertNotRegex(idle.world_idle_prompt(fields, GUEST), STALE)

    async def test_repair_keep_once_before_role_and_conditioning(self):
        before = dict(OLD, world='Star Wars', world_rules='Old rules', camera_mode='Close-up.', world_return={})
        record = dict(version=1, fields=before, guest=GUEST, preset=GUEST['id'])
        session = SimpleNamespace(revision=1, cid=GUEST['id'], history=['Rooftop'], history_version=1,
                                  prompt='', closed=False, debug=dict(prompt_version='v2'))
        data = plan(KEEP, shot('Hello.', sound='Rooftop noise.', action='Continue parkour.', action_mode='once'))
        data['role'] = dict(target='guest', name='Other', identity='Other', visual='Blue hair', persona='Host')
        call = AsyncMock(return_value=(json.dumps(data), {}))
        with patch.object(director, 'load', return_value=record), patch.object(conversation, 'call', call):
            result = await conversation.prepare(session, COMMAND, 'unused', Trace())
        call.assert_awaited_once()
        context = json.loads(call.await_args.args[0][1]['content'])
        self.assertNotRegex(json.dumps([context['current'], context['recent']]), STALE)
        part, = result['parts']
        item = part['shot']
        self.assertEqual(director.intent(item), 'scene')
        self.assertEqual(item['fields']['identity'], OLD['identity'])
        prompt = latent.request([part['text']], None, directions=[item], debug=session.debug)['prompt']
        self.assertIn('starship hangar', prompt)
        self.assertNotRegex(prompt, STALE)

    def test_current_overrides_and_switch_overflow(self):
        values = dict(outfit='Black jacket.', framing='Medium shot.', weather='Snow falling.', style='Ink.')
        item = shot('Yes.', changes=director.model_changes(values), explicit_fields=list(values),
                    user_action=True, action_mode='ongoing', action='Dance in place.', attributes=OLD['attributes'][:1])
        previous = dict(OLD, world='Game', world_rules='Rules', camera_mode='Side', world_return={})
        for data in (plan(DEST, item), plan(DEST, shot(), item), plan(KEEP, item)):
            part, = conversation.decode(data, previous, message=COMMAND + ', wear a jacket, medium shot')
            fields = part['shot']['fields']
            self.assertEqual(fields['world'], 'Star Wars')
            self.assertTrue(fields['camera']['locked'])
            for key, value in values.items():
                self.assertEqual(fields['camera']['target'] if key == 'framing' else fields[key], value)
            self.assertIn('Dance', fields['active_action'])
            self.assertIn('microphone', director.describe(fields))

    def test_stream_waits_for_repaired_switch_and_late_crop(self):
        before = dict(OLD, world='Star Wars', world_rules='Rules', camera_mode='Side', world_return={})
        crop = shot(changes=director.model_changes(dict(framing='Medium shot.')), explicit_fields=['framing'])
        data = plan(KEEP, shot('Hello.'), crop)
        raw = json.dumps(data)
        message = COMMAND + ', change my viewpoint'
        stream = conversation.FirstSegment(dict(fields=before), data['language'], None,
                                           lambda *_: self.fail('Premature switch'), message)
        stream.feed(raw, raw)
        self.assertIsNone(stream.locked)
        part, = conversation.decode(raw, before, message=message)
        self.assertTrue(part['shot']['reset'])
        self.assertEqual(part['shot']['fields']['camera']['target'], 'Medium shot.')

    def test_localized_repeat_and_ordinary_turns(self):
        command = COMMAND.replace('\u661f\u7403\u5927\u6218', '\u4e91\u7aef')
        before = conversation.decode(plan(GAME), HOME, message=command)[0]['shot']['fields']
        with TemporaryDirectory() as tmp:
            session = SimpleNamespace(directory=Path(tmp))
            director.commit(session, 0, GUEST['id'], before, None, GUEST)
            before = director.load(session)['fields']
        self.assertNotIn('world_title', director.visible_fields(before))
        repeated = conversation.decode(plan(KEEP), before, message=command)[0]['shot']
        self.assertTrue(repeated['reset'])
        self.assertEqual(repeated['fields']['world'], GAME['world'])
        for message in ('Do you remember Star Wars?', 'Do not enter Star Wars', COMMAND + '?', 'Say ' + COMMAND):
            self.assertFalse(conversation.decode(plan(KEEP), before, message=message)[0]['shot']['reset'])
        self.assertTrue(conversation.decode(plan(KEEP), before, message='Enter Cloud Circuit game again')[0]['shot']['reset'])

    def test_ordinary_turn_preserves_setting_and_motion(self):
        edits = dict(outfit='New coat.', weather='Snow.')
        item = shot(changes=director.model_changes(edits), explicit_fields=list(edits))
        fields = conversation.decode(plan(KEEP, item), OLD)[0]['shot']['fields']
        for key in ('scene', 'active_action', 'framing', 'ambient_light', 'surroundings'):
            self.assertEqual(fields['camera']['target'] if key == 'framing' else fields[key], OLD[key])
        self.assertEqual(fields['outfit'], 'New coat.')
        self.assertEqual(fields['weather'], 'Snow.')


if __name__ == '__main__':
    import unittest
    unittest.main()
