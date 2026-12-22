"""Offline H3 prompt tests. Stop at wire preparation, before any HTTP."""
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app import director, engine, handoff, idle, latent, media, refresh
from app.orientation import orient_prompt, orientation_phrase


PORTRAIT = 'Vertical portrait video, 3:5.'
LANDSCAPE = 'Horizontal landscape video, 8:5.'


class Orientation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop('H3_ORIENTATION_PROMPT', None)

    def test_ratio_switch_and_duplicates(self):
        self.assertEqual(orientation_phrase(720, 1280), 'Vertical portrait video, 9:16.')
        self.assertEqual(orientation_phrase(1920, 1080), 'Horizontal landscape video, 16:9.')
        base = 'Camera: Vertical tilt. A landscape painting.'
        p = orient_prompt(base, '384x640')
        self.assertEqual(p, base + ' ' + PORTRAIT)
        self.assertEqual(orient_prompt(p + ' ' + PORTRAIT, '384x640'), p)
        wide = orient_prompt(p, '512x320')
        self.assertEqual(wide, base + ' ' + LANDSCAPE)
        self.assertEqual(orient_prompt(wide, '512x512'), base)
        os.environ['H3_ORIENTATION_PROMPT'] = '0'
        self.assertEqual(orient_prompt(wide, '512x320'), base)
        self.assertNotIn(PORTRAIT, latent.request(['你好。'], None, size='384x640')['prompt'])

    def test_windows_preserve_dialogue_camera_action_and_environment(self):
        fields = dict(active_action='Keep waving.', time_of_day='Nighttime', weather='Rain falling')
        shots = [dict(fields=fields, camera='Pan right'), dict(fields=fields, language='en')]
        lines = ['你好。', 'Hello.']
        with patch.object(engine, 'resolution', (512, 320)):
            data = latent.request(lines, 'tail.png', directions=shots, size='384x640')
            with patch.dict(os.environ, H3_ORIENTATION_PROMPT='0'):
                before = latent.request(lines, 'tail.png', directions=shots, size='384x640')
        self.assertEqual(dict(data, prompt=data['prompt'].replace(' ' + PORTRAIT, '')), before)
        self.assertTrue(data['prompt'].startswith('Pan right. Keep waving.'))
        self.assertEqual(data['prompt'].count('Pan right'), 1)
        for window in data['prompt'].split(' || '):
            for cue in (PORTRAIT, *fields.values()):
                self.assertEqual(window.count(cue), 1)
        self.assertEqual(orient_prompt(data['prompt'], data['size']), data['prompt'])
        spoken = f'<d>[English] {LANDSCAPE}</d>'
        self.assertEqual(orient_prompt(spoken, '384x640'), PORTRAIT + ' ' + spoken)

    def test_idle_live_size_and_cache(self):
        record = dict(fields={})
        with patch.object(engine, 'resolution', (384, 640)):
            def build():
                return idle.idle_request(record, director.CATALOG['einstein'], 'tail.png', 'breathe')[2]
            p = build()
            self.assertEqual(p['prompt'].count(PORTRAIT), 1)
            record.update(tail='tail.png', fields=dict(active_action='Keep waving.'))
            engine.resolution = (512, 320)
            wide = build()
            self.assertEqual(wide['prompt'].count(LANDSCAPE), 1)
            self.assertEqual(wide['prompt'].count('Keep waving.'), 1)
            self.assertNotIn(PORTRAIT, wide['prompt'])
            wide['_handoff'] = 'off'
            old = dict(wide, prompt=wide['prompt'].replace(' ' + LANDSCAPE, ''))
            self.assertNotEqual(idle.latent_key(1, 'a', wide), idle.latent_key(1, 'a', old))
            engine.resolution = (512, 512)
            self.assertEqual(build()['prompt'], old['prompt'])

    def test_world_side_edit_effects_and_idle(self):
        fields = dict(world='Sky bridge', camera_mode='Side scrolling', style='Pixel art',
                      active_action='Walk left.', weather='Rain falling')
        shot = dict(fields=fields, edits=dict(style='Pixel art'), cutscene=True, sound='Footsteps')
        with patch.object(engine, 'resolution', (512, 320)):
            scene = latent.request([''], None, directions=[shot])
            resting = idle.idle_request(dict(fields=fields), {}, None, None)[2]
        for data in (scene, resting):
            self.assertNotIn('Vertical', data['prompt'])
            for cue in (LANDSCAPE, 'Camera: Side scrolling.', 'Walk left.', 'Rain falling', 'Sky at the top'):
                self.assertEqual(data['prompt'].count(cue), 1)
        self.assertIn('Sound: Footsteps.', scene['prompt'])

    def test_latent_reanchor(self):
        p = latent.request(['你好。'], 'tail.png', size='384x640')
        digest = refresh.digest(b'tail')
        handoff._continue(p, 'parent', 'latent', digest)
        link = refresh.Link('root', digest, 8, True, 'scene', digest)
        session = SimpleNamespace(refresh_roots={'parent':link}, redraw_pending='reanchor')
        with patch.object(refresh, 'active', return_value=True), patch.object(
                refresh, 'verified', return_value=b'tail'), patch.object(handoff, 'read_tail'):
            refresh.plan(session, p, scope='scene')
        self.assertEqual(p['_refresh']['n'], 7)
        self.assertEqual(p['prompt'].count(PORTRAIT), 1)
        self.assertNotIn('<Picture', p['prompt'])

    async def test_wire_handles_direct_requests_and_prepared_windows(self):
        async def check(payload, expected):
            async def capture(prepare):
                self.assertEqual(prepare()['prompt'], expected)
                raise media.Superseded()
            with patch.object(media.storage, 'run', capture), self.assertRaises(media.Superseded):
                await media.render('unused', payload, None)
        await check(dict(prompt='A lake.', size='512x320'), 'A lake. ' + LANDSCAPE)
        payload = latent.request(['你好。', '再见。'], None, size='384x640')
        await check(payload, payload['prompt'])
