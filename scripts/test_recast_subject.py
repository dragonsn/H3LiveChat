"""Offline recast regression including the 1350 crop and clean successors."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

sys.path.insert(0, os.getenv('H3_TEST_RELEASE', str(Path(__file__).resolve().parents[1])))
from app import conversation, director, idle, latent


def role(name, identity, visual):
    return dict(target='guest', name=name, identity=identity, visual=visual, persona='Calm.')


SQUIRREL = role('松鼠', 'a red squirrel', 'Rusty fur and a bushy tail.')
ZHAO = role('赵本山', 'Zhao Benshan, Chinese comedian and actor', 'Long narrow face.')
LIU = role('刘亦菲', 'Liu Yifei, Chinese actress', 'Dark eyes.')
CROP = "Tight frontal close-up, the squirrel's face fills the frame from ears to chin."
OLD = dict(identity=SQUIRREL['identity'], framing=CROP, pose='Paws on the desk.',
           active_action='Flick the bushy tail.', active_full_body=True, active_action_silent=True)
SET = dict(scene='Study.', lighting='Lamplight.', outfit='Crimson silk robes.', style='Ink.',
           time_of_day='Nighttime', weather='Clear sky', ambient_light='Soft glow.')


def shot(**kwargs):
    return dict(reply='好。', vocal='speech', action_mode='keep', conflicts_active=False,
                action_name='', action='', camera='', reset=False, changes=[]) | kwargs


def prompt(item, guest, continuing=False):
    return latent.request(['好。'], None, subject='character', character=guest,
                          directions=[item], continuing=continuing)['prompt']


class Recast(unittest.IsolatedAsyncioTestCase):
    async def test_prepare_single_call_and_successors(self):
        guest = director.guest_profile(SQUIRREL)
        record = dict(version=4, preset=guest['id'], guest=guest, fields=dict(OLD, **SET), tail='old.png')
        session = SimpleNamespace(revision=1, cid=guest['id'], history=[], history_version=4,
                                  prompt='', language='zh', closed=False)
        for target in (ZHAO, LIU, role('人形', 'a human performer', 'Round face.')):
            data = dict(role=target, language=dict(target='zh', ui_language='zh', switch_language=False,
                        pinned=False, switch_only=False), shots=[shot(action_mode='once',
                        action='The player lowers his chin.'), shot()])
            call = AsyncMock(return_value=(json.dumps(data), {}))
            with patch.object(conversation, 'call', call), patch.object(director, 'load', return_value=record):
                result = await conversation.prepare(session, '你变成了' + target['name'], 'unused', None)
            call.assert_awaited_once()
            new = result['record']
            self.assertIsNone(new['tail'])
            self.assertEqual(new['fields'], dict(SET, camera=dict(default=director.CHAT_CAMERA, locked=True, target='Tight frontal close-up.'), identity=target['identity']))
            head, follow = (p['shot'] for p in result['parts'])
            first = prompt(head, new['guest'])
            self.assertIn('Tight frontal close-up.', first)
            self.assertEqual(first.count('One character.'), 1)
            self.assertIn('lowers his chin', first)
            committed = dict(new, fields=follow['fields'], tail='new.png')
            rest = idle.idle_request(committed, new['guest'], 'new.png', None)[2]
            self.assertEqual(rest['first_frame'], 'new.png')
            for text in (first, prompt(follow, new['guest'], True), rest['prompt']):
                self.assertEqual(text.count(target['identity']), 1)
                self.assertNotRegex(text.lower(), 'squirrel|paws|ears|fur|bushy|tail')
        self.assertEqual(record['fields']['framing'], CROP)

    def test_repeated_cast_and_legacy_crop(self):
        fields = dict(OLD, **SET)
        for target in (ZHAO, role('猫', 'a tabby cat', 'Striped whiskers.'), LIU):
            guest = director.guest_profile(target)
            previous = fields['identity']
            fields = director.recast_fields(fields, guest)
            self.assertEqual(fields, dict(SET, identity=target['identity'], camera=dict(default=director.CHAT_CAMERA, locked=True, target='Tight frontal close-up.')))
            text = prompt(dict(fields=fields), guest)
            self.assertNotIn(previous, text)
            self.assertNotIn('squirrel', text)
            self.assertEqual(text.count(target['identity']), 1)
            fields['camera']['target'] = "Tight frontal close-up of " + target['identity'] + " with long whiskers."
        legacy = director.recast_fields(dict(identity='Laozi', framing=CROP), director.CATALOG['einstein'])
        self.assertEqual(legacy['camera']['target'], 'Tight frontal close-up.')

    def test_guest_to_each_catalogue_portrait(self):
        for cid, profile in director.CATALOG.items():
            with self.subTest(cid=cid):
                fields = director.recast_fields(dict(OLD, **SET), profile)
                item = director.plan(fields, shot())
                payload = latent.request(['好。'], profile['image'], character=profile,
                                         subject=profile.get('h3_subject', 'person'), directions=[item])
                self.assertEqual(payload['refs'], [profile['image']] if profile['image'] else [])
                self.assertEqual(payload['prompt'].count(profile['prompt_identity']), 1)
                self.assertNotRegex(payload['prompt'].lower(), 'squirrel|paws|bushy tail')
                self.assertIn('Tight frontal close-up.', payload['prompt'])

    def test_geometry_and_cosplay(self):
        guest = director.guest_profile(LIU)
        for view, expected in [
                ('Wide full-body view, head to feet.', 'Wide full-body view, head to feet.'),
                ("Low-angle waist-up shot of Zhao Benshan's beard.", 'Low-angle waist-up shot.'),
                ('Close-up of pointed ears and russet fur.', 'Close-up.'),
                ('The whiskered muzzle obscures the lens.', None)]:
            fields = director.recast_fields(dict(identity=ZHAO['identity'], framing=view,
                outfit="Zhao Benshan's blue coat.", style='Anime.'), guest)
            self.assertEqual(fields['camera'].get('target'), expected)
            self.assertEqual(fields['outfit'], 'blue coat.')
            self.assertEqual(fields['style'], 'Anime.')
        keep = director.plan(OLD, shot(changes=[dict(field='outfit', value="Zhao Benshan's coat."),
                                               dict(field='style', value='Watercolor.')]))
        self.assertEqual(keep['fields']['identity'], OLD['identity'])
        self.assertEqual(keep['fields']['outfit'], "Zhao Benshan's coat.")
        self.assertEqual(keep['fields']['style'], 'Watercolor.')

    def test_same_plan_echo_and_world_return(self):
        guest = director.guest_profile(ZHAO)
        before = dict(OLD, surroundings='A squirrel on the desk.')
        item = shot(camera="Push in on the squirrel's paws.", action_mode='ongoing',
                    action='The squirrel lifts its paws.', changes=[
                        dict(field='framing', value="Medium shot of the squirrel's paws."),
                        dict(field='pose', value=OLD['pose']), dict(field='hat', value='Blue cap.')])
        part, = conversation.decode(dict(shots=[item]), director.recast_fields(before, guest),
                                    message='镜头拉近', recast_from=before)
        self.assertEqual(part['shot']['fields'], dict(identity=ZHAO['identity'], camera=dict(default=director.CHAT_CAMERA,
                                                      target='Medium shot.', path='Push in.'), hat='Blue cap.'))
        self.assertNotRegex(prompt(part['shot'], guest).lower(), 'squirrel|paws|tail')
        world = dict(before, world='Sky game', world_rules='Low gravity.',
                     camera_mode='Track squirrel from above.', world_return=dict(scene='A red squirrel sits.', style='Ink.'))
        fields = director.recast_fields(world, guest)
        self.assertTrue(director.valid_fields(fields))
        self.assertNotIn('squirrel', json.dumps(fields))
        director.transition(fields, dict(op='exit'))
        self.assertEqual(fields['style'], 'Ink.')
        self.assertNotIn('scene', fields)


if __name__ == '__main__':
    unittest.main()
