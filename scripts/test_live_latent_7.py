"""Local contract tests for the deployed 7-step Web. No Web requests or state commits."""
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / 'releases/latent-20261214-live'
sys.path.insert(0, str(LIVE))
from app import handoff, media


def tail_data():
    x = np.arange(24*7*32*20, dtype='<f4').reshape(24,7,32,20)
    header = json.dumps({'video':dict(dtype='F32',shape=x.shape,data_offsets=[0,x.nbytes])}).encode()
    return len(header).to_bytes(8,'little') + header + x.tobytes()


class Live(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.anchor = self.root/'parent.tail.png'
        self.anchor.write_bytes(b'anchor')
        self.context = self.root/'parent.tail.safetensors'
        m = patch.object(handoff, 'context_path', return_value=self.context)
        m.start()
        self.addCleanup(m.stop)

    def payload(self, n, audio='generate'):
        return dict(frames=n, audio=audio, size='320x512', prompt='The person in <Picture 1>.',
                    first_frame=str(self.anchor), refs=[str(self.anchor)])

    def test_default_and_off(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(handoff.mode(),'latent')
            os.environ['H3_HANDOFF']='off'
            self.assertEqual(handoff.mode(),'off')
            for n in (100,124):
                self.assertEqual(handoff.publication(self.payload(n)),(n,0))

    def test_bootstrap(self):
        for n in (100,124):
            for anchor in (self.anchor,None):
                p=self.payload(n)
                self.assertEqual(handoff.condition(p,anchor,'latent'),'bootstrap')
                self.assertEqual(handoff.publication(p),(n,0))
                handoff.prepare(p)
                self.assertEqual(p,self.payload(n))

    def test_canvas_and_audio(self):
        data=tail_data()
        handoff.save(self.anchor,'latent',None,dict(tail_bytes=data),'320x512')
        for n,audio,render,t,publish in [(100,'generate',124,37,100),(124,'generate',141,42,119),(124,'none',141,42,119)]:
            p=self.payload(n,audio)
            self.assertEqual(handoff.condition(p,self.anchor,'latent'),'latent')
            self.assertEqual(handoff.publication(p),(publish,22))
            handoff.prepare(p)
            self.assertEqual(p['frames'],render)
            self.assertEqual(set(p),{'size','prompt','canvas','frames','audio'})
            raw=base64.b64decode(p['canvas'].split(',')[1])
            h=int.from_bytes(raw[:8],'little')
            info=json.loads(raw[8:h+8])
            self.assertEqual(info['video']['shape'],[24,t,32,20])
            self.assertEqual(info['__metadata__']['h3_live_prefix_v1'],'7')
            self.assertEqual(info['__metadata__'].get('h3_live_quiet_v1'),'22' if audio=='generate' else None)
            grid=np.frombuffer(raw,dtype='<f4',offset=8+h).reshape(24,t,32,20)
            np.testing.assert_array_equal(grid[:,:7],handoff.read_tail(data,p['size']))
            self.assertFalse(grid[:,7:].any())

    def test_bad_parent(self):
        handoff.save(self.anchor,'latent',None,dict(tail_bytes=tail_data()),'320x512')
        p=self.payload(124)
        handoff.condition(p,self.anchor,'latent')
        self.context.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'parent changed'):handoff.prepare(p)
        with self.assertRaisesRegex(ValueError,'missing or corrupt'):
            handoff.condition(self.payload(124),self.anchor,'latent')

    def test_silent_idle(self):
        data=tail_data()
        handoff.save(self.anchor,'latent',None,dict(tail_bytes=data),'320x512')
        self.assertEqual(handoff.IDLE_WINDOW,(107,79,16))
        for anchor in (self.anchor,None):
            p=self.payload(124,'none')
            handoff.condition(p,anchor,'latent')
            p['frames'],p['_publish_frames'],p['_publish_fps']=handoff.IDLE_WINDOW
            self.assertEqual(handoff.publication(p),(79,22 if anchor else 0))
            with self.assertRaises(ValueError):
                handoff.prepare(dict(p,audio='generate'))
            handoff.prepare(p)
            self.assertFalse(any(k.startswith('_') for k in p))
            if anchor:
                raw=base64.b64decode(p['canvas'].split(',')[1])
                n=int.from_bytes(raw[:8],'little')
                grid=np.frombuffer(raw,'<f4',offset=8+n).reshape(24,32,32,20)
                np.testing.assert_array_equal(grid[:,:7],handoff.read_tail(data,p['size']))
                self.assertFalse(grid[:,7:].any())

    def test_idle_file(self):
        src=self.root/'native.mp4'
        dst=self.root/'idle.mp4'
        subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i',
            'nullsrc=s=320x512:r=24,geq=lum=20+2*N:cb=128:cr=128',
            '-frames:v','107','-c:v','libx264','-crf','0',str(src)],check=True)
        for skip in (0,22):
            media.publish_video(src,dst,79,skip=skip,fps=16)
            probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams',
                             '-of','json',str(dst)]))
            stream,=probe['streams']
            self.assertEqual((stream['avg_frame_rate'],stream['nb_frames']),('16/1','79'))
            self.assertEqual(float(stream['duration']),79/16)
            if skip:
                y=subprocess.check_output(['ffmpeg','-v','error','-i',str(dst),'-vf',
                    'crop=2:2:0:0,extractplanes=y','-f','rawvideo','pipe:1'])[::4]
                expected=[20+2*(22+i) for i in range(85) if i not in (7,21,35,50,64,78)]
                np.testing.assert_allclose(list(y),expected,atol=1)

    @patch.dict(os.environ,{'H3_SUBTITLE_REPAIR':'0','H3_TRANSCODE':'0'})
    def test_trim(self):
        # Frame number encoded in luma. First 22 frames carry a loud test
        # tone, new frames have a different tone. Check the published file.
        for n,expected in [(141,119),(124,100),(107,100)]:
            skip=0 if n==107 else 22
            src=self.root/f'{n}.mp4'
            out=self.root/f'{expected}-{n}.mp4'
            subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i',
                'nullsrc=s=320x512:r=24,geq=lum=20+N:cb=128:cr=128',
                '-f','lavfi','-i',r'aevalsrc=0.25*sin(2*PI*if(lt(t\,0.9)\,600\,1200)*t):s=32000',
                '-t',str(n/24),'-c:v','libx264','-crf','0','-c:a','aac',str(src)],check=True)
            media.publish_video(src,out,expected,skip=skip)
            frames=media.frames_from(out)
            self.assertEqual(len(frames),expected)
            raw=media.frames_from(src)
            for a,b in ((frames[0],raw[skip]),(frames[-1],raw[-1])):
                self.assertLess(abs(float(a.mean())-float(b.mean())),3)
            samples=np.frombuffer(subprocess.check_output(['ffmpeg','-v','error','-i',str(out),
                '-vn','-ac','1','-ar','16000','-f','f32le','pipe:1']),dtype=np.float32)
            self.assertLess(abs(len(samples)/16000-expected/24),.04)
            hz=np.abs(np.fft.rfft(samples[:8000])).argmax()*2
            self.assertLess(abs(hz-(1200 if skip else 600)),10)
            if skip:
                with self.assertRaises(ValueError):media.publish_video(src,out,expected,skip=5)


if __name__=='__main__':
    unittest.main(verbosity=2)
