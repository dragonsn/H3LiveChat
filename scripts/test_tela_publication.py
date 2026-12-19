"""CPU-only checks for real FFmpeg windows and the production worker. No live state."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import av

ROOT = Path(__file__).resolve().parents[1]
RELEASE = Path('releases/latent-20261214-live')
LIVE = Path(os.getenv('H3_TEST_RELEASE',ROOT/RELEASE)).resolve()
sys.path.insert(0,str(LIVE))
from app import media, postprocess as pp

WINDOWS = [(124,None,0,24),(141,119,22,24),(124,102,22,24),(124,100,22,24),
           (107,100,0,24),(107,85,22,16),(107,79,22,16),(90,68,22,16),(107,79,0,16)]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def audio(path):
    with av.open(str(path)) as movie:
        if not movie.streams.audio:
            return None
        return b''.join(bytes(packet) for packet in movie.demux(audio=0))


class Publication(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        destination = cls.root/RELEASE
        (destination/'app').mkdir(parents=True)
        manifest = json.loads((ROOT/'docs/tela-postprocess/files.json').read_bytes())
        for row in manifest['files']:
            shutil.copyfile(LIVE/row['name'],destination/row['name'])
        # Reconstruct the v2 baseline in the disposable tree only. The tests
        # still publish through the currently installed media module.
        if 'def plan_anchor(' in (LIVE/'app/handoff.py').read_text('utf8'):
            overlay = json.loads((ROOT/'docs/anchor-toggle/files.json').read_bytes())['web']
            patch_anchor = ROOT/'patches/anchor-web.patch'
            assert sha(patch_anchor)==overlay['patch']
            for row in overlay['files']:
                assert sha(LIVE/row['name'])==row['anchor']
                (destination/row['name']).parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(LIVE/row['name'], destination/row['name'])
            subprocess.run(['git','-c','core.autocrlf=false','apply','--whitespace=nowarn','-R',str(patch_anchor)],
                           cwd=cls.root,check=True,env=dict(os.environ,GIT_CEILING_DIRECTORIES=str(cls.root.parent)))
        for row in manifest['files']:
            assert sha(destination/row['name'])==row['candidate']
        patch_path = ROOT/'patches/tela-postprocess.patch'
        assert sha(patch_path)==manifest['patch']
        subprocess.run(['git','-c','core.autocrlf=false','apply','--whitespace=nowarn','-R',str(patch_path)],
                       cwd=cls.root,check=True,env=dict(os.environ,GIT_CEILING_DIRECTORIES=str(cls.root.parent)))
        for row in manifest['files']:
            assert sha(destination/row['name'])==row['original']
        spec = importlib.util.spec_from_file_location('app.previous',destination/'app/media.py')
        cls.old = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.old)
        env = patch.dict(os.environ,H3_SUBTITLE_REPAIR='0',H3_POSTPROCESS='1',H3_HANDOFF='latent')
        env.start()
        cls.addClassCleanup(env.stop)

    def test_disabled_identical_options(self):
        with patch.dict(os.environ,H3_POSTPROCESS='0'):
            self.assertIsNone(pp.paths({'_handoff':'latent'},None))
            for n,target,skip,fps in WINDOWS:
                with self.subTest(window=(n,target,skip,fps)), patch('cv2.VideoCapture') as cap, patch('subprocess.run') as run:
                    cap.return_value.get.return_value = n
                    original = self.old._publish_video('in','out',target,skip=skip,fps=fps)
                    old_call = run.call_args
                    current = media._publish_video('in','out',target,skip=skip,fps=fps,post=None)
                    self.assertEqual(old_call,run.call_args)
                    self.assertEqual(original,current)
                    self.assertEqual(run.call_count,2)

    def test_window_timing_and_audio(self):
        pp.start()
        self.addCleanup(pp.stop)
        self.assertIsNotNone(pp._worker)
        for n,target,skip,fps in WINDOWS:
            with self.subTest(window=(n,target,skip,fps)):
                src = self.root/f'test-{n}.mp4'
                if not src.exists():
                    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=s=320x512:r=24',
                                    '-f','lavfi','-i','sine=frequency=750:sample_rate=32000',
                                    '-frames:v',str(n),'-c:v','libx264','-preset','veryfast',
                                    '-c:a','aac','-shortest',str(src)],check=True)
                baseline, output = self.root/'original.mp4',self.root/'published.mp4'
                self.old.publish_video(src,baseline,target,skip=skip,fps=fps)
                info = media.publish_video(src,output,target,skip=skip,fps=fps,
                                           post=(None,self.root/'state.npz'))
                self.assertEqual(info['postprocess']['frames'],target or n)
                self.assertEqual(audio(baseline),audio(output))
                self.assertEqual(audio(output) is None, fps==16)
                with av.open(str(output)) as movie:
                    v = movie.streams.video[0]
                    self.assertEqual((v.width,v.height,v.average_rate,v.frames),(320,512,fps,target or n))
                    self.assertEqual([f.pts*f.time_base*fps for f in movie.decode(v)],list(range(target or n)))
        self.assertTrue(pp._worker[0].is_alive())
        pp.stop()
        self.assertIsNone(pp._worker)

    def test_fallback(self):
        src = self.root/'tiny.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=red:s=320x512:r=24',
                        '-frames:v','12',str(src)],check=True)
        state = self.root/'corrupt.npz'
        state.write_bytes(b'incomplete')
        dst = self.root/'fallback.mp4'
        with self.assertLogs('uvicorn.error','ERROR') as logs:
            info = media.publish_video(src,dst,post=(state,self.root/'unused.npz'))
        self.assertIn('postprocess_fallback',logs.output[0])
        self.assertIn('fallback',info['postprocess'])
        self.assertFalse((self.root/'unused.npz').exists())
        with av.open(str(dst)) as movie:
            self.assertEqual(movie.streams.video[0].frames,12)


if __name__=='__main__':
    unittest.main()
