"""Exercise ComfyUI selection with disposable folders and an isolated engine.json."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
RELEASE = Path('releases/latent-20261214-live')
live = ROOT / RELEASE
if 'DEFAULT_COMFYUI' not in (live / 'app/loras.py').read_text(encoding='utf-8'):
    # Test the patch even while a call prevents deployment.
    staging = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(staging.cleanup)
    target = Path(staging.name) / RELEASE
    (target / 'app').mkdir(parents=True)
    for name in ('__init__.py', 'engine.py', 'loras.py', 'handoff.py', 'storage.py', 'server.py'):
        shutil.copyfile(live / 'app' / name, target / 'app' / name)
    subprocess.run(['git', '-c', 'core.autocrlf=false', 'apply', '--include=releases/*/app/*',
                    str(ROOT / 'patches/comfy-path.patch')], cwd=staging.name, check=True)
    live = target
sys.path.insert(0, str(live))
from app import engine, loras


class ComfyPathTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.enterContext(patch.object(engine, 'CONF', self.base / 'engine.json'))
        self.first = self.base / 'ComfyUI'
        self.folder = self.first / 'models/loras'
        self.folder.mkdir(parents=True)
        self.model = self.folder / '测试 A.safetensors'
        self.model.touch()
        self.second = self.base / 'other'
        self.second.mkdir()
        self.yaml = self.second / 'extra_model_paths.yaml'
        self.yaml.write_text('comfy:\n  base_path: ../absent\n  loras: models/loras\n')

    def test_switch_preserves_layers_and_restricts_new_files(self):
        rows = [dict(path=self.model.as_posix(), strength=0.75, mode='branch')]
        saved = engine.save({'loras': rows, 'comfyui_path': str(self.first)})
        self.assertEqual(saved, engine.load())
        info = loras.search('测a', 0, 1, saved['comfyui_path'])
        self.assertEqual(info['source'], self.folder.as_posix())
        self.assertEqual(info['items'][0]['path'], rows[0]['path'])
        changed = engine.save({'comfyui_path': str(self.second)})
        self.assertEqual(engine.args(saved), engine.args(changed))
        self.assertEqual(engine.load()['loras'], rows)
        info = loras.search('', 0, 1, changed['comfyui_path'])
        self.assertEqual((info['count'], info['scanned']), (0, []))
        self.assertEqual(info['missing'], [(self.base/'absent/models/loras').as_posix()])
        engine.save({'loras': [dict(rows[0], mode='ref')]})
        other = self.folder / 'other.safetensors'
        other.touch()
        with self.assertRaises(ValueError):
            engine.save({'loras': [dict(rows[0], path=other.as_posix())]})
        self.assertEqual(loras.search('', 0, 1, str(self.first))['count'], 2)

    def test_rejected_edits_are_atomic(self):
        engine.save({'comfyui_path': str(self.first)})
        before = engine.CONF.read_bytes()
        self.yaml.write_text('comfy: [')
        for path in (None, 3, '', 'relative', 'bad\0', str(self.base/'absent'),
                     str(self.model), str(self.base), str(self.second)):
            with self.subTest(path=path), self.assertRaises(ValueError):
                engine.save({'loras': [], 'comfyui_path': path})
            self.assertEqual(engine.CONF.read_bytes(), before)

    def test_overlapping_yaml_paths_and_pagination(self):
        self.yaml.write_text('comfy:\n  base_path: ../ComfyUI\n  loras: |\n    models\n    models/loras\n')
        (self.folder / 'B.safetensors').touch()
        info = loras.search('', 1, 1, str(self.second))
        self.assertEqual(info['count'], 2)
        self.assertEqual(info['scanned'], [self.folder.parent.as_posix()])
        self.assertEqual(len(info['items']), 1)


if __name__ == '__main__':
    unittest.main()
