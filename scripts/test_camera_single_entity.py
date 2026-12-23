"""Sequential, CPU-only camera acceptance. Set CAMERA_EVIDENCE to save actual cues."""
import json
import os
from pathlib import Path
import unittest

from app import camera, conversation, dialogue, director, h3_prompt, idle, latent, refresh
from scripts.test_camera_priority import decode
from scripts.test_world_state import GAME, GUEST, plan, shot


def line(prompt):
    return next(row[row.index('Throughout the take:'):] for row in prompt.splitlines()
                if 'Throughout the take:' in row)


def render(item, version='v2', reference=None):
    return latent.request(['Okay.'], reference, directions=[item], continuing=True,
                          debug=dict(prompt_version=version))['prompt']


class SimpleScenes(unittest.TestCase):
    evidence = []

    @classmethod
    def tearDownClass(cls):
        if os.getenv('CAMERA_EVIDENCE'):
            Path(os.environ['CAMERA_EVIDENCE']).write_text(json.dumps(cls.evidence, indent=2), 'utf8')

    def check(self, command, item):
        fields = item['fields']
        self.assertFalse(set(camera.LEGACY).intersection(fields))
        self.assertFalse(set(camera.LEGACY).intersection(item.get('edits', {})))
        self.assertNotIn('camera', item)
        prompt = render(item)
        plain = render(item, 'v1')
        cue = line(prompt)
        self.assertTrue(prompt.startswith(h3_prompt.BASE + '[Shot 1] ' + cue))
        self.assertEqual(line(plain), cue)
        for text in (prompt, plain):
            self.assertEqual(text.count('Throughout the take:'), 1)
            self.assertNotIn('stale', text.lower())
        if not fields.get('world'):
            ref = render(item, reference='portrait.png')
            self.assertIn(cue, ref.split('summary:')[1].split('retention_analysis:')[0])
            self.assertEqual(ref.count(cue), 1)
            for kind in ('video', 'latent'):
                self.assertEqual(line(h3_prompt.continuation(ref, kind)), cue)
        self.evidence.append(dict(command=command, camera=fields['camera'], camera_line=cue))
        return fields, cue

    def test_cameras(self):
        fields = {}
        for command, expected in [('close-up', 'Close-up'), ('medium', 'Medium shot'),
                                  ('full-body', 'Full-body'), ('static', 'Full-body'),
                                  ('orbit', 'orbits'), ('pan left', 'pans left'),
                                  ('zoom in', 'zooms in'), ('reset camera', camera.CHAT)]:
            item = decode(command, fields)
            fields, cue = self.check(command, item)
            self.assertIn(expected, cue)
            cam = fields['camera']
            if command == 'reset camera':
                self.assertEqual(cam, dict(default=camera.CHAT))
            elif 'path' in cam:
                self.assertEqual(cue.count(cam['path']), 1)
                self.assertNotIn('locked-off', cue)
                follow = dialogue.continuation(fields)
                after, lock = self.check(command + ' successor', follow)
                self.assertNotIn('path', after['camera'])
                self.assertIn('locked-off ' + camera.view(cam), lock)
                self.assertEqual(refresh.scope('lead', fields), refresh.scope('lead', after))
            else:
                self.assertIn('locked-off', cue)
                self.assertIn(expected, camera.view(cam))

    def test_recorded_legacy_closeups(self):
        # Both recordings oscillated between a foreground figure and a face
        # despite an unchanged endpoint. Replay the relevant legacy inputs.
        costume = 'Wearing flowing white robes with a pale jade sash, wide sleeves, and soft cloth boots.'
        beach = dict(style='Cinematic style with anamorphic widescreen composition, naturalistic performance.',
                     framing='Tight frontal close-up, face fills the frame from forehead to chin.')
        stage = dict(world='Stage film', world_rules='Wind carries dust.', camera_mode='Full-body view',
                     framing='Tight close-up, face centered and filling most of the frame.',
                     world_return={}, style='Ink, handheld phone framing, bold captions.',
                     pose='Seated behind the lectern, hands resting on the wood.',
                     scene='A lectern on a raised platform.')
        for legacy in (beach, stage):
            old = dict(legacy, user_framing=True, outfit=costume,
                       user_fields=['outfit', 'style', 'pose', 'scene'])
            fields = director.normalize_fields(old)
            self.assertEqual(fields['outfit'], costume)
            self.assertEqual(camera.view(fields['camera']), old['framing'])
            self.assertFalse(set(camera.LEGACY).intersection(fields))
            self.assertNotRegex(fields['style'], 'widescreen|handheld')
            scope = refresh.scope('lead', fields)
            record = dict(fields=fields, tail='parent.png')
            for version in ('v1', 'v2'):
                payload = idle.idle_request(record, GUEST, 'parent.png', None,
                                            debug=dict(prompt_version=version))[2]
                prompt = payload['prompt']
                if version == 'v2':
                    prompt = h3_prompt.continuation(prompt, 'latent')
                self.assertEqual(prompt.count('Throughout the take:'), 1)
                self.assertIn('locked-off ' + old['framing'], prompt)
                self.assertIn('white robes', prompt)
                self.assertIn('single face', prompt)
                self.assertNotRegex(prompt.lower(), 'sash|boots|sleeves|lectern|widescreen|handheld|full-body|zoom')
                if 'world' in legacy:
                    self.assertIn('bold captions', prompt)
                for turn in ('Continue.', 'Talk to me.', 'Keep going.'):
                    next_shot = decode(turn, fields, camera='The camera pulls back.')
                    self.assertEqual(line(render(next_shot, version)), line(prompt))
                    self.assertEqual(refresh.scope('lead', next_shot['fields']), scope)
            self.assertEqual(fields['outfit'], costume)
            wide = decode('full-body', fields)
            self.assertIn('soft cloth boots', render(wide))

    def test_worlds(self):
        fields = decode('zoom in', {})['fields']
        for title, default in [('Circuit game', 'Locked side full-body view'),
                               ('Summit game', 'Rear chase view'), ('Harbor film', 'Fixed high angle'),
                               ('Harbor film', 'Fixed high angle')]:
            world = dict(GAME, world=title, camera_mode=default, style='Ink, handheld phone framing.')
            raw = plan(world, shot('Okay.', camera='Stale pan.', changes=[dict(field='framing', value='Stale.')]))
            item = conversation.decode(raw, fields, message='Enter ' + title)[0]['shot']
            fields, cue = self.check(title, item)
            self.assertEqual(fields['camera'], dict(default=default))
            self.assertIn(default, cue)
            self.assertNotIn('handheld', render(item))
            self.assertEqual(line(render(decode('Continue.', fields))), cue)
            override = decode('close-up', fields)
            self.assertNotIn(default, render(override))
            self.assertEqual(line(render(decode('reset camera', override['fields']))), cue)
            fields = override['fields']

    def test_actions(self):
        for initial in (decode('medium shot', {}), decode('reset camera', {}),
                        conversation.decode(plan(GAME), {})[0]['shot']):
            fields, cue = self.check('initial view', initial)
            original = fields['camera'].copy()
            for action in ('Dance', 'Run', 'Sit', 'Fly', 'Fight'):
                item = decode(action, fields, action_mode='ongoing', action=action + '.', user_action=True,
                              camera='Stale zoom.', changes=[dict(field='framing', value='Stale.')],
                              summary=dict(full_body=True, omit_camera=False, remove=[]))
                fields, actual = self.check(action, item)
                self.assertIn(action, fields['active_action'])
                self.assertEqual(fields['camera'], original)
                self.assertEqual(actual, cue)
                self.assertEqual(line(idle.idle_cue(dict(fields=fields, tail='p'), {}, None)[3]), cue)
            dressed = decode('Wear a hat.', fields, changes=[dict(field='hat', value='Blue hat.')])
            cast = director.recast_fields(dressed['fields'], GUEST)
            self.assertEqual(cast['camera'], original)
            self.assertEqual(line(render(decode('Continue.', cast))), cue)


if __name__ == '__main__':
    unittest.main()
