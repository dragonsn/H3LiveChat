"""Regression coverage for cast-owned identity across shot boundaries."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.getenv('H3_TEST_RELEASE', str(ROOT/'releases/latent-20261214-live')))
from app import conversation, director, handoff, idle, identity, latent


class Identity(unittest.TestCase):
    def test_recast_keeps_styling_only_and_respects_absent_fields(self):
        before = dict(eyewear='Glasses.', hat='Top hat.', outfit='Blue suit.', accessories='Ring.',
                      scene='Library.', lighting='Soft light.', style='Ink.', color_grade='Muted.')
        old = dict(before, identity='Old', pose='Lying down.', active_action='Remain silent.',
                   active_action_silent=True)
        for cast in (self.guest, director.CATALOG['einstein']):
            identity = director.cast_identity(cast)
            self.assertEqual(director.recast_fields(old, cast), dict(before, identity=identity))
            self.assertEqual(director.recast_fields({}, cast), dict(identity=identity))
        self.assertEqual(old['identity'], 'Old')

    def test_style_survives_incorrect_language_only_flag(self):
        before = dict(self.fields, scene='Forest.', lighting='Dawn.', active_action='Waving.')
        data = dict(language=dict(target='en', switch_language=True, ui_language='en',
                                  pinned=True, switch_only=True),
                    shots=[dict(vocal='speech', reply='Hello.', action_mode='keep', conflicts_active=False,
                                action_name='', action='', camera='', reset=False,
                                changes=[dict(field='style', value='Japanese anime style.')])])
        part, = conversation.decode(data, before)
        self.assertFalse(data['language']['switch_only'])
        self.assertEqual(part['shot']['fields'], dict(before, style='Japanese anime style.'))

    def setUp(self):
        self.role = dict(target='guest', name='沈云栖', identity='Shen Yunqi, Chinese actress',
                         persona='Gentle and humorous', visual='Dark hair and a teal jacket.')
        self.guest = director.guest_profile(self.role)
        self.fields = dict(identity=self.role['identity'])

    def test_schema_and_ascii(self):
        self.assertTrue(conversation.ROLE_VALIDATOR.is_valid(self.role))
        missing = dict(self.role)
        del missing['identity']
        self.assertFalse(conversation.ROLE_VALIDATOR.is_valid(missing))
        for invalid in ('  ', 'A || B', '<d>speech</d>', '名字'):
            with self.assertRaises(ValueError):
                director.guest_profile(dict(self.role, identity=invalid))
        self.assertEqual(identity.current_name(self.fields, self.guest), '沈云栖')

    def test_windows_reset_silence_and_idle(self):
        def shot(reply, **kwargs):
            return dict(reply=reply, vocal='speech', action_mode='keep', conflicts_active=False,
                        action_name='', action='', camera='', reset=False, changes=[]) | kwargs
        data = dict(shots=[
            shot(['I work with a different director on each film.',
                  'Each new story gives me fresh ideas to explore.'], reset=True),
            shot('', action_mode='silence', changes=[dict(field='pose', value='Lying motionless.')])])
        parts = conversation.decode(data, dict(self.fields, hat='Red hat.'), code='en')
        self.assertGreaterEqual(len(parts), 3)
        for p in parts:
            fields = p['shot']['fields']
            self.assertNotIn('hat', fields)
            self.assertEqual(fields['identity'], self.role['identity'])
            req = latent.request([p['text']], 'tail.png', character=self.guest, subject='character',
                                 directions=[p['shot']])
            prompt = handoff.without_picture(req['prompt'], continuing=True)
            self.assertIn('The same character. Shen Yunqi, Chinese actress.', prompt)
            self.assertEqual(prompt.count(self.role['identity']), 1)
            self.assertNotIn(self.role['persona'], prompt)
        self.assertEqual(req['audio'], 'none')
        self.assertIn('Lying motionless.', prompt)
        _, _, req = idle.idle_request(dict(fields=fields, tail='tail.png'), self.guest, 'tail.png', None)
        self.assertIn(self.role['identity'], req['prompt'])
        self.assertEqual(req['audio'], 'none')

    def test_reopen_legacy_and_change_cast(self):
        with TemporaryDirectory() as tmp:
            s = SimpleNamespace(directory=Path(tmp))
            guest = dict(self.guest)
            del guest['visual']
            guest['prompt_identity'] = self.role['visual']  # raw pre-split profile
            old = dict(preset=guest['id'], version=4, guest=guest, fields={}, tail=None)
            (s.directory/'shot.json').write_text(json.dumps(old), 'utf8')
            restored = director.load(s)
            self.assertEqual(director.describe(restored['fields'], guest), '沈云栖. Dark hair.')
            director.commit(s, 4, self.guest['id'], self.fields, None, self.guest)
            self.assertEqual(director.load(s)['fields'], self.fields)
            director.commit(s, 5, 'einstein', self.fields, None)
            current = director.load(s)
            self.assertTrue(current['fields']['identity'].startswith('Albert Einstein, '))
            self.assertNotIn('Shen Yunqi', current['fields']['identity'])

    def test_nonhuman_form(self):
        pig = director.guest_profile(dict(name='猪', identity='a pink pig', persona='Curious', visual='Curly tail.'))
        req = latent.request(['Oink!'], None, character=pig, subject=pig['h3_subject'],
                             directions=[dict(fields=dict(identity=director.cast_identity(pig)))])
        self.assertIn('One character. a pink pig. Curly tail.', req['prompt'])
        self.assertNotIn('person', req['prompt'])

    def test_legacy_styling_in_speech_idle_clear_and_reset(self):
        visual = ('An adult woman with long, straight black hair, wearing a chic modern outfit, '
                  'with a confident and slightly playful expression, silver earrings, under soft lighting.')
        dirty = self.role['identity'] + ', dressed in a blue jacket'
        guest = dict(self.guest, visual=visual, prompt_identity=dirty)
        fresh = director.guest_profile(dict(self.role, identity=dirty, visual=visual))
        self.assertEqual(fresh['prompt_identity'], self.role['identity'])
        self.assertEqual(fresh['visual'], 'An adult woman with long, straight black hair, with a confident and slightly playful expression')
        before = dict(identity=dirty, outfit='Wearing a brown vest.')
        for value in ('Wearing a red dress.', '', 'Wearing a gold suit.', None):
            shot = director.plan(before, dict(action_mode='keep', action='', action_name='', camera='',
                conflicts_active=False, reset=value is None,
                changes=[] if value is None else [dict(field='outfit', value=value)]))
            before = shot['fields']
            req = latent.request(['Hello.'], 'tail.png', character=guest, subject='character', directions=[shot])
            _, _, rest = idle.idle_request(dict(fields=before, tail='tail.png'), guest, 'tail.png', None)
            expected = self.role['identity'] + '. ' + fresh['visual'] + '.'
            if value:
                expected += ' ' + value
            self.assertEqual(director.describe(before, guest), expected)
            for prompt in (req['prompt'], rest['prompt']):
                self.assertIn(expected, prompt)
                self.assertNotRegex(prompt, 'modern outfit|blue jacket|brown vest|earrings|soft lighting')
                self.assertEqual(prompt.count('Wearing'), int(bool(value)))

    def test_preserve_light_hair_and_animal_features(self):
        self.assertEqual(identity.stable_traits('Blue eyes under light brows, wearing a suit and red tie.'),
                         'Blue eyes under light brows')
        self.assertEqual(identity.stable_traits('Deep-set eyes under thick arched brows under warm lighting.'),
                         'Deep-set eyes under thick arched brows')
        self.assertEqual(identity.stable_traits('Grey curls, Japanese drama style, warm color grade, soft daylight.'),
                         'Grey curls')
        self.assertEqual(identity.stable_traits('Light brown hair and blue eyes, wearing a scarf.'),
                         'Light brown hair and blue eyes')
        self.assertEqual(identity.stable_traits('A pink pig with a curly tail and floppy ears.'),
                         'A pink pig with a curly tail and floppy ears')

    def test_preset_identity_survives_edits_silence_and_reopen(self):
        names = dict(einstein='Albert Einstein')
        self.assertEqual(set(director.CATALOG), set(names))
        edits = dict(scene='In a courtyard.', lighting='Soft daylight.', outfit='A grey coat.',
                     style='Japanese TV drama cinematography.', color_grade='Muted warm tones.')
        for cid, name in names.items():
            with self.subTest(cid=cid), TemporaryDirectory() as tmp:
                profile = director.CATALOG[cid]
                cast = profile['prompt_identity']
                self.assertTrue(cast.startswith(name + ', '))
                self.assertNotRegex(cast.lower(), r'fictional|original|wearing|light(ing)?\b|style|background|workshop')
                shot = director.plan(director.initial_fields(profile), dict(
                    action_mode='silence', action_name='', action='', camera='', reset=False,
                    conflicts_active=False, changes=[dict(field=k, value=v) for k, v in edits.items()]))
                session = SimpleNamespace(directory=Path(tmp))
                director.commit(session, 0, cid, shot['fields'], None)
                fields = director.load(session)['fields']
                self.assertEqual(fields['identity'], cast)
                self.assertTrue(edits.items() <= fields.items())
                req = latent.request([''], None, character=profile, directions=[shot])
                self.assertEqual(req['audio'], 'none')
                self.assertEqual(req['prompt'].count(cast), 1)
                for value in edits.values():
                    self.assertEqual(req['prompt'].count(value), 1)
                # An old saved identity cannot override a current preset.
                stale = dict(fields, identity='Old name, obsolete role')
                self.assertTrue(director.describe(stale, profile).startswith(cast + '. '))

    def test_style_edit_preserves_location_and_excludes_cast_fields(self):
        profile = director.CATALOG['einstein']
        before = director.initial_fields(profile)
        shot = dict(action_mode='keep', action_name='', action='', camera='', reset=False,
                    conflicts_active=False, changes=[dict(field='style', value='Film noir.')])
        self.assertEqual(director.plan(before, shot)['fields'], dict(before, style='Film noir.'))
        for key in ('identity', 'visual'):
            with self.assertRaises(ValueError):
                director.plan(before, dict(shot, changes=[dict(field=key, value='Someone else.')]))

    def test_preset_wardrobe_is_not_restored_on_reopen(self):
        profile = dict(director.CATALOG['einstein'], initial_fields={'outfit': 'A red waistcoat.'})
        fields = director.initial_fields(profile)
        self.assertNotIn('waistcoat', fields['identity'])
        self.assertIn('waistcoat', fields.pop('outfit'))
        with TemporaryDirectory() as tmp, patch.dict(director.CATALOG, einstein=profile):
            session = SimpleNamespace(directory=Path(tmp))
            director.commit(session, 0, 'einstein', fields, None)
            restored = director.load(session)['fields']
            self.assertEqual(restored, fields)
            self.assertNotIn('waistcoat', director.describe(restored, profile))


class WardrobeTurn(unittest.IsolatedAsyncioTestCase):
    async def test_catalog_alias_cannot_replace_a_styled_guest(self):
        guest = director.guest_profile(dict(name='爱因斯坦', identity='Albert Einstein, physicist',
                                            visual='Unruly white hair.', persona='Calm.'))
        record = dict(version=1, preset=guest['id'], guest=guest,
                      fields=director.initial_fields(guest), tail='prior.png')
        session = SimpleNamespace(revision=1, cid=guest['id'], history=[], history_version=1,
                                  prompt='', language='zh', closed=False)
        shot = dict(vocal='speech', reply='你好。', action_mode='keep', conflicts_active=False,
                    action_name='', action='', camera='', reset=False,
                    changes=[dict(field='style', value='Japanese anime style.')])
        data = dict(role=dict(target='einstein', use_default_language=False),
                    language=dict(target='zh', ui_language='zh', switch_language=False,
                                  pinned=False, switch_only=False), shots=[shot])
        with patch.object(conversation, 'call', AsyncMock(return_value=(json.dumps(data), {}))), \
                patch.object(director, 'load', return_value=record):
            result = await conversation.prepare(session, '爱因斯坦，切成日式卡通风格', 'unused', None)
        self.assertEqual(result['record'], record)
        self.assertEqual(result['parts'][0]['shot']['fields'], dict(record['fields'], style='Japanese anime style.'))

    async def test_display_name_changes_script_during_styling(self):
        original = dict(target='guest', name='林月岚', identity='Lin Yuelan, Chinese painter',
                        visual='Black curly hair, round face, left dimple.', persona='Cheerful.')
        guest = director.guest_profile(original)
        fields = director.initial_fields(guest)
        record = dict(version=1, preset=guest['id'], guest=guest, fields=fields, tail='prior.png')
        s = SimpleNamespace(revision=1, cid=guest['id'], history=[], history_version=1,
                            prompt='', language='zh', closed=False)
        shot = dict(vocal='speech', reply='你好。', action_mode='keep', conflicts_active=False,
                    action_name='', action='', camera='', reset=False,
                    changes=[dict(field='style', value='Japanese television drama.'),
                             dict(field='scene', value='A quiet room.'),
                             dict(field='lighting', value='Warm light.'),
                             dict(field='outfit', value='A blue shirt.')])
        language = dict(switch_language=False, target='zh', ui_language='zh', pinned=False, switch_only=False)
        for full_name, same in [('LIN YUELAN, artist', True), ('Lin Yuelan', True), ('Mira Vale, botanist', False)]:
            with self.subTest(full_name=full_name):
                role = dict(original, name='Yuelan' if same else 'Mira', identity=full_name, visual='Short blond hair.')
                data = dict(role=role, language=language, requested_seconds=0, shots=[shot])
                call = AsyncMock(return_value=(json.dumps(data), {}))
                with patch.object(conversation, 'call', call), patch.object(director, 'load', return_value=record):
                    result = await conversation.prepare(s, '切换到日剧风格，温暖室内，换蓝衬衫', 'unused', None)
                selected = result['record']['guest']
                self.assertEqual(selected, guest if same else director.guest_profile(role))
                self.assertEqual(result['record']['tail'], 'prior.png' if same else None)
                expected = dict(director.initial_fields(selected), **{e['field']:e['value'] for e in shot['changes']})
                self.assertEqual(result['parts'][0]['shot']['fields'], expected)

    async def test_rephrased_guest_does_not_reset_styling(self):
        first = dict(target='guest', name='沈云栖', identity='Shen Yunqi, Chinese actress',
                     persona='A fictional actor.', visual='Long curly hair.')
        guest = director.guest_profile(first)
        fields = dict(director.initial_fields(guest), outfit='Wearing a teal suit.',
                      accessories='Silver necklace.', scene='By the sea.')
        record = dict(version=1, preset=guest['id'], guest=guest, fields=fields, tail='prior.png')
        s = SimpleNamespace(revision=1, cid=guest['id'], history=[], history_version=1,
                            prompt='', language='zh', closed=False)
        response = dict(role=dict(first, visual='Adult woman with short hair.'),
                        language=dict(target='zh', ui_language='zh', switch_language=False,
                                      pinned=False, switch_only=False),
                        shots=[dict(vocal='speech', reply='这件怎么样？', action_mode='keep',
                                    conflicts_active=False, action_name='', action='', camera='', reset=False,
                                    changes=[dict(field='outfit', value='Wearing a red dress.')])])
        call = AsyncMock(return_value=(json.dumps(response), {}))
        with patch.object(conversation, 'call', call), patch.object(director, 'load', return_value=record):
            result = await conversation.prepare(s, '换成红色连衣裙。', 'unused', None)
        self.assertEqual(result['record']['guest'], guest)
        self.assertEqual(result['parts'][0]['shot']['fields'], dict(fields, outfit='Wearing a red dress.'))


if __name__ == '__main__':
    unittest.main()

