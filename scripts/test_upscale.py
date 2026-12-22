"""GPU-free fault injection for the disposable VSR worker."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from app import upscale


class UpscaleFallback(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / 'speech.mp4'
        self.path.write_bytes(b'original')
        self.enterContext(patch.object(upscale, '_retire', False))
        self.addCleanup(upscale._stop)

    def check_fallback(self):
        stats = upscale.apply(self.path, 119)
        self.assertFalse(stats['upscaled'])
        self.assertIn('upscale_error', stats)
        self.assertEqual(self.path.read_bytes(), b'original')
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        return stats

    def test_missing_python(self):
        with patch.dict(os.environ, H3_RTX_PYTHON=str(self.path.parent / 'missing.exe')):
            self.check_fallback()

    def worker(self, code):
        child = subprocess.Popen([sys.executable, '-u', '-c', code],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        child.mode = 'ultra'
        self.enterContext(patch.object(upscale, '_child', child))
        return child

    def test_partial_file(self):
        self.worker("import json; src,dst,n=json.loads(input()); open(dst,'wb').write(b'partial'); print('{}')")
        self.check_fallback()

    def test_timeout(self):
        child = self.worker('import time; input(); time.sleep(60)')
        with patch.object(upscale, 'TIMEOUT', .3):
            stats = self.check_fallback()
        self.assertLess(stats['upscale_ms'], 2000)
        self.assertIsNotNone(child.poll())

    def test_switch_off_waits_for_publication(self):
        child = self.worker('import time; time.sleep(60)')
        with upscale._lock:
            upscale.release()
            self.assertIsNone(child.poll())
        child.wait(timeout=2)
        with upscale._lock:
            self.assertIsNone(upscale._child)


if __name__ == '__main__':
    unittest.main()
