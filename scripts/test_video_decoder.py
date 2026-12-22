"""Offline VAE settings tests. All files, processes and listener checks are isolated."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import engine, server


class VideoDecoder(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.models = {'fast8': (root / 'fast 8.safetensors', 8, 4),
                       'sol24': (root / 'sol 24.safetensors', 24, 4)}
        for model, _, _ in self.models.values():
            model.write_bytes(b'test')
        self.enterContext(patch.dict(engine.VIDEO_DECODERS, self.models))
        self.enterContext(patch.object(engine.config, 'video_overrides', return_value={}))
        self.enterContext(patch.multiple(engine, CONF=root/'engine.json', LOG=root/'log'))
        self.enterContext(patch.object(engine, 'health', return_value={'ready': True}))
        self.enterContext(patch.object(engine, 'pid_on_port', return_value=123))
        self.enterContext(patch.object(engine.loras, 'suggestions', return_value=[]))
        self.enterContext(patch.object(engine, 'default_budgets', return_value=('18gb', '64gb')))
        self.enterContext(patch.dict(engine.os.environ, H3_WEB_ONLY='0', H3_VAE_DEPTH='36',
                                     H3_TEXT_RESIDENT='6GiB', H3_LIVE_DECODE='reuse', H3_SPLIT_HISTORY='1'))
        self.stop = self.enterContext(patch.object(server.lifecycle, 'stop_owned'))
        self.start = self.enterContext(patch.object(engine, 'start'))
        self.client = TestClient(server.app)
        self.addCleanup(self.client.close)

    def test_six_modes(self):
        initial = self.client.get('/api/engine').json()
        self.assertEqual(initial['config']['video_decoder'], 'fast8')
        self.assertEqual(initial['config']['vae_dec'], 'int8')
        self.assertEqual(initial['choices']['video_decoder'], ['standard', 'fast8', 'sol24'])
        for arch in ('fast8', 'sol24', 'standard'):
            for quant in ('int8', 'int4'):
                with self.subTest(arch=arch, quant=quant):
                    body = dict(video_decoder=arch, vae_dec=quant)
                    response = self.client.post('/api/engine/config', json=body)
                    self.assertEqual(response.status_code, 200)
                    for key, value in body.items():
                        self.assertEqual(response.json()['config'][key], value)
                        self.assertEqual(json.loads(engine.CONF.read_text())[key], value)
                    self.assertEqual(engine.save({'debug': body})['debug'], {})
                    cfg = engine.load()
                    with patch.object(engine.subprocess, 'Popen') as popen:
                        engine.launch(cfg)
                    args = popen.call_args.args[0]
                    env = popen.call_args.kwargs['env']
                    for key in ('H3_TEXT_RESIDENT', 'H3_LIVE_DECODE', 'H3_SPLIT_HISTORY'):
                        self.assertEqual(env[key], engine.os.environ[key])
                    self.assertEqual([v for v in args if v.startswith('vae-video-dec=')],
                                     ['vae-video-dec=' + quant])
                    self.assertEqual(engine.os.environ['H3_VAE_DEPTH'], '36')
                    if arch in self.models:
                        model, depth, _ = self.models[arch]
                        self.assertEqual(env['H3_VAE_DEPTH'], str(depth))
                        self.assertEqual(args[4:6], ['--video-vae-decode', str(model)])
                        self.assertLess(args.index('--video-vae-decode'), args.index('--quant'))
                    else:
                        self.assertNotIn('H3_VAE_DEPTH', env)
                        self.assertNotIn('--video-vae-decode', args)
        self.stop.assert_not_called()
        self.start.assert_not_called()

    def test_legacy_validation_and_debug_reset(self):
        engine.CONF.write_text('{"vae_dec":"int8"}')
        self.assertEqual(engine.load()['video_decoder'], 'fast8')
        engine.save({'video_decoder': 'fast8'})
        engine.save({'debug': {}})
        before = engine.CONF.read_bytes()
        for bad in ({'video_decoder': 'other'}, {'video_decoder': []}, {'vae_dec': 'fp16'}):
            self.assertEqual(self.client.post('/api/engine/config', json=bad).status_code, 422)
            self.assertEqual(engine.CONF.read_bytes(), before)
        self.assertEqual(engine.load()['vae_dec'], 'int8')
        self.assertEqual(engine.load()['video_decoder'], 'fast8')

    def test_bad_model_before_stop(self):
        for arch, (model, _, _) in self.models.items():
            engine.save({'video_decoder': arch})
            for missing in (False, True):
                with self.subTest(arch=arch, missing=missing):
                    if missing:
                        model.unlink()
                    else:
                        model.write_bytes(b'x')
                    response = self.client.post('/api/engine/restart', json={})
                    self.assertEqual(response.status_code, 503)
                    self.assertIn(arch.upper(), response.json()['detail'])
        self.stop.assert_not_called()
        self.start.assert_not_called()

    def test_sol_resolution_before_stop(self):
        cfg = engine.save(dict(video_decoder='sol24', width=320, height=512))
        response = self.client.post('/api/engine/restart', json={})
        self.assertEqual(response.status_code, 503)
        self.assertIn('384×640', response.json()['detail'])
        for arch in ('standard', 'fast8'):
            engine.check_decoder(dict(cfg, video_decoder=arch))
        self.stop.assert_not_called()
        self.start.assert_not_called()
