"""Replay actual StraTa output, including the conflicting switch_only=true case."""
import json
import os
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.getenv('H3_TEST_RELEASE', str(ROOT / 'releases/latent-20261214-live')))
from app import conversation, director, latent, handoff


def samples(name):
    return json.loads((ROOT / 'docs/camera' / (name + '.json')).read_bytes())


class Camera(unittest.TestCase):
    def test_original_conflicts_survive_decode(self):
        conflicts = 0
        for row in samples('before')[:6]:
            with self.subTest(message=row['input']):
                data = row['calls'][-1]['raw']
                conflicts += int(data['language']['switch_only'])
                camera = data['shots'][0]['camera']
                self.assertTrue(camera)
                before = {'active_action': 'Keep waving.'}
                p = conversation.decode(data, before)[0]
                shot = p['shot']
                self.assertFalse(data['language']['switch_only'])
                self.assertEqual((shot['camera'], shot['action'], shot['fields']), (camera, '', before))
                req = latent.request([p['text']], 'anchor.png', directions=[shot])
                prompt = handoff.without_picture(req['prompt'], continuing=True)
                self.assertTrue(prompt.startswith(camera.rstrip(' .') + '. Keep waving.'))
                self.assertEqual(director.prompt_info(req, before, 1, 'head', shot)['camera'], camera)
        self.assertGreater(conflicts, 0)

    def test_no_replay_in_continuations_or_greetings(self):
        data = samples('before')[0]['calls'][-1]['raw']
        data['shots'][0]['reply'] = ['这片温室里生长着许多不同品种的植物。', '每一片叶子的纹理都有自己独特的形状。']
        parts = conversation.decode(data, {})
        self.assertGreater(len(parts), 1)
        self.assertTrue(parts[0]['shot']['camera'])
        self.assertTrue(all(not p['shot']['camera'] for p in parts[1:]))
        self.assertFalse(conversation.decode(data, {}, greeting=True)[0]['shot']['camera'])

    def test_silence_and_mixed_direction(self):
        silent = {'active_action_silent': True, 'active_action': 'Remain silent.'}
        p = conversation.decode(samples('before')[0]['calls'][-1]['raw'], silent)[0]
        self.assertEqual(p['text'], '')
        self.assertEqual(p['shot']['fields'], silent)
        self.assertTrue(p['shot']['camera'])
        data = samples('after')[7]['calls'][-1]['raw']
        data['language']['switch_only'] = True
        shot = conversation.decode(data, {})[0]['shot']
        self.assertTrue(shot['action'] and shot['camera'])
        self.assertEqual(shot['action_mode'], 'once')

    def test_language_only_still_preserves_scene(self):
        data = samples('before')[0]['calls'][-1]['raw']
        data['shots'][0].update(camera=' ', changes=[dict(field='scene', value='Beach')])
        before = dict(scene='Garden')
        shot = conversation.decode(data, before)[0]['shot']
        self.assertEqual(shot['fields'], before)
        self.assertEqual(shot['camera'], '')


class GuestCamera(unittest.IsolatedAsyncioTestCase):
    async def test_camera_keeps_same_guest_tail_but_allows_new_guest(self):
        guest = director.guest_profile(dict(name='Mira', persona='Botanist', visual='Green jacket'))
        record = dict(version=1, preset=guest['id'], guest=guest, fields={}, tail='prior.png')
        s = SimpleNamespace(revision=1, cid=guest['id'], history=[], history_version=1,
                            prompt='', language='zh', closed=False)
        for name in ('Mira', 'Rowan'):
            data = samples('before')[0]['calls'][-1]['raw']
            data['role'] = dict(target='guest', name=name, identity=name + ', botanist', persona='Guest', visual='A green coat.')
            call = AsyncMock(return_value=(json.dumps(data), {}))
            with patch.object(conversation, 'call', call), patch.object(director, 'load', return_value=record):
                result = await conversation.prepare(s, 'Zoom in', 'unused', None)
            self.assertEqual(result['record']['tail'], 'prior.png' if name == 'Mira' else None)
            self.assertEqual(result['record']['guest']['prompt_name'], name)
            self.assertTrue(result['parts'][0]['shot']['camera'])


if __name__ == '__main__':
    unittest.main()
