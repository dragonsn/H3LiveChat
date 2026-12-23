"""Offline checks for the text contract at the Tela boundary."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from app import conversation, director, engine, h3_prompt, handoff, idle, latent
from app.orientation import orient_prompt

V2 = dict(prompt_version='v2')
LINE = '\u4f60\u597d\u3002'
WORLD = dict(world='Sky', camera_mode='Side view', scene='A bridge', style='Pixel art')


def cuts(*times):
    return [dict(at_ms=t, view='a close-up') for t in times]


class Structure(TestCase):
    def test_save_reload_reset(self):
        with TemporaryDirectory() as root, patch.object(engine, 'CONF', Path(root)/'engine.json'):
            self.assertEqual(h3_prompt.version(engine.load()['debug']), 'v2')
            with self.assertRaises(ValueError):
                engine.save(dict(debug=dict(prompt_version='v0')))
            original = latent.request([LINE], None)
            for version in ('v2', 'v1'):
                engine.save(dict(debug=dict(prompt_version=version)))
                debug = engine.public_config(engine.load())['debug']
                self.assertEqual(debug['prompt_version'], version)
                p = latent.request([LINE], None, debug=debug)
                self.assertNotIn('prompt_version', p)
                self.assertEqual(h3_prompt.structured(p['prompt']), version == 'v2')
            self.assertEqual(original, p)

    def test_reference_and_windows(self):
        for ref in (None, 'a.png'):
            for debug in ({}, V2):
                lines = [LINE, LINE]
                shots = [dict(vocal='folk', cuts=cuts(1000, 4250)) for _ in lines]
                p = latent.request(lines, ref, directions=shots, debug=debug)
                self.assertEqual(p['frames'], 226)
                self.assertEqual(orient_prompt(p['prompt'], p['size']), p['prompt'])
                first, second = p['prompt'].split(' || ')
                self.assertEqual(p['prompt'].count('<d>[Chinese] ' + LINE + '</d>'), 2)
                for part in (first, second):
                    self.assertIn('sings', part)
                    self.assertEqual('(S1)' in part, bool(debug))
                    if debug:
                        keys = (['subject_definitions', 'summary', 'retention_analysis', 'detailed_description']
                                if ref else ['integrated_multimodal_description'])
                        keys += ['overall_soundscape','non_diegetic_music']
                        indices = [part.index(k + ':') for k in keys]
                        self.assertEqual(indices, sorted(indices))
                        self.assertIn('[Shot 2] At 00:01.000', part)
                        self.assertTrue(part.endswith('non_diegetic_music: N/A'))
                self.assertEqual('00:04.250' in first, bool(debug))
                self.assertNotIn('00:04.250', second)

    def test_timing(self):
        for f, fps in [(100,24), (119,24), (79,16), (48,24)]:
            p = dict(prompt='A bridge.', frames=141, audio='generate', _publish_frames=f, _publish_fps=fps)
            last = (f*1000-1)//fps
            h3_prompt.compose(p, [dict(cuts=cuts(-1, 0, 1.5, 1250, 1250, 1100, last, last+1))], V2)
            self.assertIn('[Shot 2] At 00:01.250, the shot cuts to a close-up.', p['prompt'])
            self.assertIn('[Shot 3] At 00:', p['prompt'])
            self.assertEqual(p['prompt'].count('cuts to'), 2)
        self.assertEqual(h3_prompt.timeline('A', cuts(2000), 48), '[Shot 1] A')

    def test_directed_cut(self):
        message = 'Cut to a close-up at two seconds'
        shot = dict(reply=LINE, action_mode='keep', action_name='', action='', camera='', conflicts_active=False,
                    cuts=cuts(2000), camera_source=message, reset=False, explicit_fields=['framing'],
                    changes=[dict(field='framing', value='Close-up.')], sound='Wind.', music='Cello.')
        for debug in ({}, V2):
            plan = dict(shots=[deepcopy(shot)], requested_seconds=0)
            result = conversation.decode(plan, dict(framing='Wide shot.'), debug=debug, message=message)[0]['shot']
            prompt = latent.request([LINE], None, directions=[result], debug=debug)['prompt']
            self.assertEqual('[Shot 2] At 00:02.000' in prompt, bool(debug))
            self.assertEqual('non_diegetic_music: Cello.' in prompt, bool(debug))
            if debug:
                self.assertNotIn('Close-up.', prompt.partition('[Shot 2]')[0])
                self.assertEqual(result['fields']['camera']['target'], 'Close-up.')
                self.assertNotIn('No cuts', prompt)

    def test_world_and_music(self):
        for debug in ({}, V2):
            shot = dict(fields=WORLD, cutscene=True, sound='Wind. Rain. Thunder. Waves. Bell.', music='Strings.')
            p = latent.request([''], 'ignored', directions=[shot], debug=debug)
            self.assertFalse(p['refs'])
            self.assertNotIn('<d>', p['prompt'])
            self.assertIn('Wind.', p['prompt'])
            self.assertEqual('Bell.' in p['prompt'], not debug)
            self.assertEqual('overall_soundscape:' in p['prompt'], bool(debug))
            self.assertEqual('non_diegetic_music: Strings.' in p['prompt'], bool(debug))
        p = latent.request(['Hello'], None, directions=[dict(sound='Hello', music='Hello')], debug=V2)
        self.assertEqual(p['prompt'].count('Hello'), 1)

    def test_reanchor_and_idle_cache(self):
        for fields in ({}, WORLD):
            record = dict(fields=fields, tail='tail.png')
            keys = []
            for debug in ({}, V2, {}):
                p = idle.idle_request(record, director.CATALOG[director.PRESET], 'tail.png', 'breathe', debug=debug)[2]
                if debug and not fields:
                    self.assertIn('keyframe completion', p['prompt'])
                p['_handoff'] = 'latent'
                handoff._continue(p, 'parent', 'latent', 'digest')
                p['seed'] = 43
                p['_anchor'] = dict(strength=0.25)
                self.assertNotIn('<Picture', p['prompt'])
                self.assertEqual(p['prompt'].startswith(h3_prompt.BASE), bool(debug))
                self.assertEqual('overall_soundscape: N/A' in p['prompt'], bool(debug))
                keys.append(idle.latent_key(1, 'parent', p))
            self.assertNotEqual(keys[0], keys[1])
            self.assertEqual(keys[0], keys[2])

    def test_recast_and_explicit_camera(self):
        character = director.guest_profile(dict(name='Pilot', identity='A pilot', persona='Calm.', visual='Brown eyes.'))
        before = dict(identity='A squirrel', active_action='Flick the tail.', outfit='A coat.')
        fields = director.recast_fields(before, character)
        fields['camera'] = director.lens.direct(fields['camera'], 'Medium shot.', 'The camera pulls back.')
        shot = dict(fields=fields)
        for debug in ({}, V2):
            p = latent.request([LINE], None, character=character, directions=[shot], debug=debug)
            self.assertNotIn('squirrel', p['prompt'].lower())
            self.assertNotIn('tail', p['prompt'].lower())
            self.assertIn('A coat.', p['prompt'])
            self.assertEqual(h3_prompt.structured(p['prompt']), bool(debug))
            if debug:
                self.assertNotIn('Final composition:', p['prompt'])
                self.assertLess(p['prompt'].index('Medium shot.'), p['prompt'].index('pulls back'))

    def test_layout_and_video_rebinding(self):
        p = dict(prompt=h3_prompt.LAYOUT + 'A bridge.', refs=['frame'], audio='none', frames=124)
        h3_prompt.compose(p, [{}], V2)
        self.assertIn('weak_reference', p['prompt'])
        self.assertNotIn('<Subject 1>', p['prompt'])
        p = idle.idle_request(dict(fields={}, tail='tail.png'), director.CATALOG[director.PRESET],
                              'tail.png', 'breathe', debug=V2)[2]
        handoff._continue(p, 'history.mp4', 'video', 'digest')
        self.assertIn('[video continuation]', p['prompt'])
        self.assertNotIn('Picture', p['prompt'])
        self.assertNotIn('first_frame', p)

    def test_worker_conditioning_and_viewer(self):
        for debug in ({}, V2):
            for kind in ('latent', 'video'):
                shot = dict(cuts=cuts(1500, 5000))
                p = latent.request([LINE], 'frame.png', directions=[shot], debug=debug, defer_structure=True)
                p['_handoff'] = kind
                handoff._continue(p, 'parent', kind, 'digest')
                p['_refresh'] = dict(scope='root')
                h3_prompt.compose(p, [shot], debug)
                info = director.prompt_info(p, {}, 1, 'continuation')
                self.assertEqual(info['prompt'], p['prompt'])
                self.assertEqual(info['prompt_version'], h3_prompt.version(debug))
                self.assertNotIn('Picture', p['prompt'])
                self.assertEqual('<Video 1>' in p['prompt'], kind == 'video')
                self.assertEqual('00:05.000' in p['prompt'], bool(debug and kind == 'video'))
                self.assertEqual(p['prompt'].count('<d>[Chinese] ' + LINE + '</d>'), 1)
