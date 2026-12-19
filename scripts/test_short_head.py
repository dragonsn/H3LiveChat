import json,os,subprocess,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from app import latent,media

class Head(unittest.TestCase):
    def test_short_only_single_window(self):
        for count in (1,2):
            texts=['你好。']*count
            p=latent.request(texts,'a.png')
            p['frames']=100
            if count==1:latent.validate(p,texts)
            else:
                with self.assertRaises(ValueError):latent.validate(p,texts)
        with patch.dict(os.environ,H3_HEAD_FRAMES='99'):
            with self.assertRaises(ValueError):latent.head_frames()

    def test_published_audio_and_last_frame(self):
        with tempfile.TemporaryDirectory(dir='runtime') as d:
            raw=Path(d)/'native.mp4';published=Path(d)/'published.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=black:size=512x320:rate=24',
                '-f','lavfi','-i','sine=frequency=440','-vf',"drawbox=c=white:t=fill:enable='eq(n,106)'",
                '-t',str(107/24),'-pix_fmt','yuv420p',str(raw)],check=True)
            self.assertEqual(media.publish_video(raw,published,100)['native_frames'],107)
            frames=media.frames_from(published)
            self.assertEqual(len(frames),100)
            self.assertGreater(frames[-1].mean(),240)
            self.assertLess(frames[-2].mean(),10)
            streams=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(published)]))['streams']
            self.assertEqual({s['codec_type'] for s in streams},{'audio','video'})
            for s in streams:self.assertAlmostEqual(float(s['duration']),100/24,places=2)
