"""CPU-only camera provenance, projection and publication tests."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from app import conversation, director, idle, latent, refresh
from app.profiling import Trace
from scripts.test_world_state import GAME, GUEST, plan, shot


DANCE = dict(framing=director.FULL_VIEW, active_action='Dancing with microphone. Feet step in rhythm.',
             active_full_body=True)
SUMMARY = dict(full_body=True, omit_camera=True, remove=[])


def decode(message, before=DANCE, **kwargs):
    return conversation.decode(dict(shots=[shot('Okay.', **kwargs)]), before, message=message)[0]['shot']


def render(item, continuing=True):
    return latent.request(['Okay.'], None, directions=[item], continuing=continuing)['prompt']


class CameraPriority(unittest.IsolatedAsyncioTestCase):
    async def test_reply_only_single_call_split_publish_and_idle(self):
        with TemporaryDirectory() as directory:
            s = SimpleNamespace(directory=Path(directory), revision=1, cid=director.PRESET,
                                history=[], history_version=1, prompt='', closed=False)
            director.commit(s, 0, s.cid, DANCE, None)
            raw = plan(dict(op='keep'), shot('A medium shot works well. ' * 12, summary=SUMMARY))
            raw['language']['switch_only'] = True
            with patch.object(conversation, 'call', AsyncMock(return_value=(json.dumps(raw), {}))) as call:
                parts = (await conversation.prepare(s, '\u76f8\u673a\u53d8\u6210\u4e2d\u8ddd\u79bb\u6444\u5f71', 'unused', Trace()))['parts']
            call.assert_awaited_once()
            self.assertGreater(len(parts), 1)
            self.assertEqual(director.load(s)['fields']['camera']['target'], director.FULL_VIEW)
            for version, part in enumerate(parts, 1):
                item = part['shot']
                self.assertEqual(director.lens.directed(item), version == 1)
                self.assertFalse(item['changed'])
                self.assertIn('Medium shot.', render(item))
                director.commit(s, version, s.cid, item['fields'], None)
            record = director.load(s)
            self.assertTrue(record['fields']['camera']['locked'])
            self.assertEqual(record['field_versions']['camera'], 2)
            self.assertNotIn('user_framing', record['field_versions'])
            self.assertEqual(record['field_versions']['active_action'], 1)
            self.assertEqual(record['fields']['active_action'], DANCE['active_action'])
            self.assertNotEqual(refresh.scope(s.cid, DANCE), refresh.scope(s.cid, record['fields']))
            follow = decode('Keep going.', record['fields'], summary=SUMMARY)
            idle_text = idle.idle_request(dict(record, tail='parent.png'), director.CATALOG[s.cid],
                                          'parent.png', None)[2]['prompt']
            for prompt in (idle_text, render(follow), render(follow, False)):
                self.assertIn('Medium shot.', prompt)
                self.assertNotIn(director.FOLLOW_BODY, prompt)
                self.assertEqual(prompt.count('Camera: locked-off'), 1)

    def test_crops_override_wrong_path_and_summary(self):
        for message, expected in (
                ('\u534a\u8eab\u7279\u5199', 'Waist-up'), ('\u76f8\u673a\u53d8\u957f\uff0c\u5207\u6210\u534a\u8eab\u76f8\u673a', 'Waist-up'),
                ('\u534a\u8eab', 'Waist-up'), ('\u4e2d\u8ddd\u79bb', 'Medium shot'), ('\u76f8\u673a\u53d8\u6210\u4e2d\u8ddd\u79bb\u6444\u5f71', 'Medium shot'),
                ('\u8fd1\u8ddd\u79bb', 'Close-up'), ('\u76f8\u673a\u53d8\u6210\u8fd1\u8ddd\u79bb\u6444\u5f71', 'Close-up'), ('\u7279\u5199', 'Close-up'),
                ('\u62c9\u8fd1', 'Close-up'), ('\u62c9\u8fdc', 'Wide'), ('\u5168\u8eab', 'Full-body'),
                ('\u76f8\u673a\u53d8\u957f', 'Telephoto'), ('\u7ee7\u7eed\u8df3\u821e\uff0c\u5207\u6210\u534a\u8eab\u76f8\u673a', 'Waist-up')):
            with self.subTest(message=message):
                item = decode(message, camera='The camera pulls back to a wide shot.',
                              changes=[dict(field='framing', value='Wide shot.')], summary=SUMMARY)
                self.assertTrue(director.lens.directed(item))
                self.assertTrue(director.lens.settled(item['fields'])['camera']['locked'])
                self.assertIn(expected, item['fields']['camera']['target'])
                for prompt in (render(item), render(decode('Continue.', item['fields'])),
                               idle.idle_cue(dict(fields=item['fields'], tail='p'), {}, None)[3]):
                    self.assertIn(expected.lower(), prompt.lower())
                    self.assertNotIn(director.FOLLOW_BODY, prompt)
                    if expected in ('Close-up', 'Telephoto'):
                        self.assertIn('sway', prompt)
                        self.assertNotRegex(prompt, 'wide shot|Feet step')

    def test_each_endpoint_commits_and_survives_reanchor(self):
        commands = [('\u534a\u8eab\u7279\u5199', 'Waist-up'), ('\u76f8\u673a\u53d8\u957f\uff0c\u5207\u6210\u534a\u8eab\u76f8\u673a', 'Telephoto lens. Waist-up'),
                    ('\u4e2d\u8ddd\u79bb', 'Medium shot'), ('\u8fd1\u8ddd\u79bb', 'Close-up'),
                    ('\u62c9\u8fdc', 'Wide'), ('\u5168\u8eab', 'Full-body'), ('\u62c9\u8fd1', 'Close-up')]
        with TemporaryDirectory() as directory:
            s = SimpleNamespace(directory=Path(directory))
            record = director.commit(s, 0, director.PRESET, DANCE, None)
            for version, (message, expected) in enumerate(commands, 2):
                before = record['fields']
                head = decode(message, before, summary=SUMMARY)
                director.commit(s, version - 1, director.PRESET, head['fields'], None)
                record = director.load(s)
                self.assertEqual(record['field_versions']['camera'], version)
                self.assertIn(expected, record['fields']['camera']['target'])
                follow = decode('Keep dancing.', record['fields'], summary=SUMMARY)
                payload = latent.request(['Okay.'], None, directions=[follow], continuing=True)
                old = refresh.motion_scope(director.PRESET, before)
                scope = refresh.motion_scope(director.PRESET, record['fields'])
                self.assertNotEqual(old, scope)
                s.refresh_roots = {'tail': refresh.Link('root', 'sha', 8, True, old, 'sha')}
                payload.update(_context='tail', _digest='sha')
                with patch.object(refresh, 'active', return_value=True):
                    refresh.plan(s, payload, scope=scope)
                self.assertNotIn('_refresh', payload)
                for text in (render(head), payload['prompt']):
                    self.assertIn(expected, text)
                    self.assertNotIn(director.FOLLOW_BODY, text)

    def test_structured_endpoint_without_path(self):
        item = decode('A different viewpoint.', changes=[dict(field='framing', value='Overhead medium shot.')],
                      explicit_fields=['framing'], summary=SUMMARY)
        self.assertTrue(director.lens.settled(item['fields'])['camera']['locked'])
        self.assertIn('Overhead medium shot.', render(item))
        self.assertEqual(item['explicit_fields'], ['framing'])

    def test_change_recast_wardrobe_and_reset(self):
        fields = decode('\u534a\u8eab')['fields']
        fields = decode('\u8fd1\u8ddd\u79bb', fields)['fields']
        edited = decode('Wear a cap.', fields, changes=[dict(field='hat', value='Red cap.')])
        self.assertIn('Close-up', render(edited))
        cast = director.recast_fields(edited['fields'], GUEST)
        self.assertTrue(cast['camera']['locked'])
        self.assertIn('Close-up', render(decode('Walk.', cast, action_mode='once', action='Walk.')))
        reset = decode('reset camera', fields)
        self.assertNotIn('user_framing', reset['fields'])
        self.assertEqual(reset['fields']['camera'], dict(default=director.CHAT_CAMERA))

    def test_legacy_motion_and_non_directions(self):
        for message in ('Continue.', '\u4e0d\u8981\u7279\u5199', '\u89e3\u91ca\u4e00\u4e0b\u4ec0\u4e48\u662f\u76f8\u673a\u62c9\u8fdc', 'Say "zoom in"', '\u5168\u8eab\u8df3\u821e'):
            item = decode(message, dict(active_action='Dancing.', framing='Close-up.'))
            self.assertNotIn('user_framing', item['fields'])
            self.assertIn('locked-off Close-up.', render(item))
            self.assertNotIn(director.FOLLOW_BODY, render(decode('Continue.', item['fields'])))

    def test_world_and_independent_shots(self):
        item = conversation.decode(plan(GAME, shot('Okay.')), DANCE, message='\u4e2d\u8ddd\u79bb')[0]['shot']
        self.assertIn('Medium shot.', render(item))
        self.assertNotIn('Full figures', render(item))
        parts = conversation.decode(dict(shots=[shot('Okay.'), shot('Still here.', camera='Pull back.',
            changes=[dict(field='framing', value=director.FULL_VIEW)])]), DANCE, message='\u534a\u8eab')
        self.assertFalse(director.lens.directed(parts[-1]['shot']))
        self.assertIn('Waist-up', render(parts[-1]['shot']))


def instructions(**values):
    return dict(explicit_fields=list(values), changes=[dict(field=k, value=v) for k, v in values.items()])


class UserPriority(unittest.IsolatedAsyncioTestCase):
    async def test_object_properties_one_pass_and_reload(self):
        initial = dict(scene='Red flames by a red door.', active_action='Red flames burn red.',
                       surroundings='A round mirror.')
        attrs = [dict(target='flames', property='color', value='green', previous='red'),
                 dict(target='mirror', property='shape', value='square', previous='round')]
        raw = plan(dict(op='keep'), shot('Done.', attributes=attrs, explicit_fields=[],
                                         user_action=False, summary=SUMMARY))
        raw['language']['switch_only'] = True
        with TemporaryDirectory() as directory:
            s = SimpleNamespace(directory=Path(directory), revision=1, cid=director.PRESET,
                                history=[], history_version=1, prompt='', closed=False)
            director.commit(s, 0, s.cid, initial, None)
            with patch.object(conversation, 'call', AsyncMock(return_value=(json.dumps(raw), {}))) as call:
                result = await conversation.prepare(s, 'Make the flames green and mirror square.', 'unused', Trace())
            call.assert_awaited_once()
            item = result['parts'][0]['shot']
            self.assertEqual(item['explicit_attributes'], attrs)
            director.commit(s, 1, s.cid, item['fields'], None)
            saved = director.load(s)
            self.assertEqual(saved['field_versions']['attributes'], 2)
            self.assertEqual(saved['fields']['attributes'], attrs)
            self.assertNotIn('red flames', saved['fields']['active_action'].lower())
            follow = decode('Continue.', saved['fields'], action_mode='once', action='Wave at red flames.')
            world = dict(GAME, world_rules='Red flames rise.', scene='Red flames on a bridge.')
            entry = conversation.decode(plan(world), saved['fields'])[0]['shot']
            self.assertIn('green flames', entry['fields']['world_rules'].lower())
            supplement = latent.request(['Okay.'], None, visual='Red flames.', directions=[follow])['prompt']
            for text in (render(item), render(follow), render(entry), supplement,
                         idle.idle_cue(dict(saved, tail='parent.png'), {}, None)[3]):
                self.assertIn('green flames', text.lower())
                self.assertNotIn('red flames', text.lower())
                self.assertNotIn('burn red', text.lower())
                self.assertNotIn('round mirror', text.lower())
                self.assertIn('square', text.lower())
            self.assertIn('red door', render(item))
            changed = decode('Now blue.', saved['fields'], attributes=[dict(attrs[0], value='blue')])
            self.assertIn('blue flames', render(changed))
            self.assertNotIn('green flames', render(changed))
            cleared = decode('Clear.', changed['fields'], attributes=[dict(a, value='') for a in attrs])
            self.assertNotIn('attributes', cleared['fields'])

    def test_legacy_color_delta_targets_only_matching_noun(self):
        before = dict(active_action='A red banner floats above red flames.')
        item = decode('Use green flames.', before, changes=[dict(field='surroundings', value='Green flames.')])
        self.assertIn('red banner', render(item))
        self.assertNotIn('red flames', render(item))
        self.assertEqual(item['fields']['attributes'][0]['target'], 'flames')

    def test_explicit_wardrobe_survives_default_and_removal(self):
        fields = decode('Close-up.', dict(DANCE, hat='Red cap.', outfit='Blue coat.'))['fields']
        item = decode('Change clothes.', fields, **instructions(outfit='Silver robe.', hat='Green cap.'))
        self.assertTrue(director.wardrobe_edit(item['edits']))
        self.assertEqual(item['explicit_fields'], ['hat', 'outfit'])
        defaults = [dict(field='outfit', value='Blue coat.'), dict(field='hat', value='Red cap.')]
        follow = decode('Continue.', item['fields'], explicit_fields=[], changes=defaults)
        self.assertFalse(follow['changed'])
        for text in (render(item), render(follow), render(dict(fields=director.recast_fields(follow['fields'], GUEST)))):
            for cue in ('Silver robe', 'Green cap', 'Close-up'):
                self.assertIn(cue, text)
            self.assertNotRegex(text, 'Blue coat|Red cap|Waist-up')
        removed = decode('Remove the cap.', follow['fields'], **instructions(hat=''))
        again = decode('Keep going.', removed['fields'], explicit_fields=[], changes=defaults)
        self.assertNotIn('hat', again['fields'])
        self.assertNotIn('cap', render(again))

    def test_impossible_environment_and_summary(self):
        values = dict(weather='Rain falling.', time_of_day='Nighttime.', lighting='Green light.',
                      ambient_light='Bright sunlight.', scene='A sunny ice palace.',
                      style='Ink drawing.', color_grade='Purple moonlight.')
        item = decode('Close-up.', DANCE, **instructions(**values))
        remove = [dict(field='scene', fragment='sunny', winner='surroundings')]
        follow = decode('Add mist.', item['fields'], summary=dict(SUMMARY, remove=remove),
                        **instructions(surroundings='Blue mist.'))
        entry = conversation.decode(plan(GAME, shot(**instructions(**values))), follow['fields'])[0]['shot']
        for case in (item, follow, entry, decode('Carry on.', entry['fields'])):
            for key, value in values.items():
                self.assertEqual(case['fields'][key], value)
                self.assertIn(value, render(case))
            self.assertNotIn('Sunrise', render(case))
        changed = decode('Change the lighting.', entry['fields'], **instructions(lighting='Orange light.'))
        self.assertNotIn('Green light.', render(changed))
        self.assertIn('Orange light.', render(changed))

    def test_impossible_motion_outranks_realism_and_automatic_stop(self):
        item = decode('Walk on the ceiling.', {}, action_mode='ongoing', user_action=True,
                      action='Walk upside down on the ceiling.')
        follow = decode('Keep going.', item['fields'], user_action=False, action_mode='stop')
        for case in (item, follow):
            self.assertIn('Walk upside down', render(case))
            self.assertNotIn('natural realistic movement', render(case))
        stop = decode('Stop.', follow['fields'], user_action=True, action_mode='stop')
        self.assertNotIn('active_action', stop['fields'])
        self.assertIn('natural realistic movement', render(stop))

    def test_explicit_world_entry_and_recast(self):
        turn = shot('Yes.', **instructions(style='Oil painting.', lighting='Violet glow.', framing='Medium shot.'))
        item = conversation.decode(plan(GAME, turn), DANCE, message='Change my viewpoint.')[0]['shot']
        for cue in ('Oil painting.', 'Violet glow.', 'Medium shot.'):
            self.assertIn(cue, render(item))
        self.assertNotIn('Pixel art', render(item))
        before = dict(item['fields'], identity='A fox')
        recast = conversation.decode(dict(shots=[shot('Yes.', **instructions(hat="The fox's green hat."))]),
                                     director.recast_fields(before, GUEST), message='Wear the named hat.',
                                     recast_from=before)[0]['shot']
        self.assertIn("The fox's green hat.", render(recast))


if __name__ == '__main__':
    unittest.main()
