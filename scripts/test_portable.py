"""Offline tests. No CUDA, external requests, model files or running services."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from scripts import download_models as dl


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / 'space 路径'
        self.root.mkdir()
        self.data = bytes(range(256)) * 4
        self.asset = dl.Asset('weights', len(self.data), hashlib.sha256(self.data).hexdigest(),
                              'https://example.org/weights')
        self.partial = self.root / 'weights.part'
        self.partial.write_bytes(self.data[:20])
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def client(self, data, start=None):
        response = io.BytesIO(data)
        response.status = 200 if start is None else 206
        response.headers = {'Content-Length': str(len(data))}
        if start is not None:
            response.headers['Content-Range'] = f'bytes {start}-1023/1024'
        return Mock(open=Mock(return_value=response))

    def test_resume_and_skip(self):
        client = self.client(self.data[20:], 20)
        path = dl.fetch(client, self.root, self.asset)
        self.assertEqual(client.open.call_args.args[0].get_header('Range'), 'bytes=20-')
        self.assertEqual(path.read_bytes(), self.data)
        self.assertFalse(self.partial.exists())
        dl.fetch(client, self.root, self.asset)
        client.open.assert_called_once()

    def test_ignored_range(self):
        path = dl.fetch(self.client(self.data), self.root, self.asset)
        self.assertEqual(path.read_bytes(), self.data)

    def test_bad_range_preserves_prefix(self):
        with self.assertRaises(ValueError):
            dl.fetch(self.client(self.data[21:], 21), self.root, self.asset)
        self.assertEqual(self.partial.read_bytes(), self.data[:20])

    def test_corruption_never_published(self):
        with self.assertRaises(ValueError):
            dl.fetch(self.client(self.data[::-1]), self.root, self.asset)
        self.assertFalse((self.root / 'weights').exists())
        self.assertEqual(len(list(self.root.glob('weights.part.bad-*'))), 1)

    def test_no_overwrite(self):
        path = self.root / 'weights'
        path.write_bytes(b'mine')
        with self.assertRaises(ValueError):
            dl.fetch(None, self.root, self.asset)
        self.assertEqual(path.read_bytes(), b'mine')

    def test_manifest(self):
        for v, n in [('int8', 41068016760), ('int4', 31871265016)]:
            assets = [dl.CHECKPOINTS[v], *dl.COMMON]
            self.assertEqual(sum(x.size for x in assets), n)
            self.assertEqual(len({x.path for x in assets}), 5)
            for f in [*assets, *dl.FORK_FILES, dl.MSVC, dl.FFMPEG, dl.FP16]:
                self.assertRegex(f.sha, r'^[0-9a-f]{64}$')
                self.assertTrue(f.url.startswith('https://'))
        with patch.object(dl, 'ROOT', self.root), patch.object(dl, 'fetch') as fetch, \
                patch('sys.argv', ['dl', '--dry-run', '--variant', 'int4', '--dest', 'new models']):
            dl.main()
            fetch.assert_not_called()
            self.assertFalse((self.root / 'new models').exists())

    def test_remember_variant_only_after_success(self):
        (self.root / 'runtime').mkdir()
        choice = self.root / 'runtime/portable-models.json'
        with patch.object(dl, 'ROOT', self.root), patch.object(dl, 'install_vc_runtime'), \
                patch.object(dl, 'install_ffmpeg'), patch.object(dl, 'fetch') as fetch, \
                patch.dict(os.environ, {'H3_DOWNLOAD_PROXY': ''}), \
                patch('sys.argv', ['dl', '--variant', 'int4', '--dest', 'my models', '--skip-fork']):
            fetch.side_effect = OSError('offline')
            with self.assertRaises(OSError):
                dl.main()
            self.assertFalse(choice.exists())
            fetch.side_effect = None
            dl.main()
            self.assertEqual(json.loads(choice.read_text()), {'variant': 'int4', 'dest': 'my models'})


if __name__ == '__main__':
    unittest.main()
