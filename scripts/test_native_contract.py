"""No GPU / microphone: invariant and rejection tests for native generation."""
import asyncio,copy,unittest
from unittest.mock import patch
from app import engine,latent,native_asr
from app.speech import sapi
from app.native_worker import inspect_native
from pathlib import Path

class Contract(unittest.TestCase):
    def test_three_windows(self):
        texts=['今天阳光很好，我们一起去公园走走，看看花朵。']*3
        with patch.object(engine, 'active_generation', {k: engine.DEFAULTS[k] for k in engine.STARTUP_GENERATION_KEYS}):
            p=latent.request(texts,'portrait.png')
        self.assertEqual(p['frames'],328)
        self.assertEqual((p['frames']-5)%17,0)
        self.assertLessEqual(p['frames']/24,15)
        self.assertEqual(p['audio'],'generate')
        self.assertNotIn('audio_file',p)
        self.assertEqual(p['sampler'],'euler')
        self.assertEqual(p['window_blend'],'warmup:2:22')
    def test_tampered_dialogue_rejected(self):
        p=latent.request(['你好。'],'portrait.png')
        p['prompt']=p['prompt'].replace('你好。','再见。')
        with self.assertRaises(ValueError):latent.validate(p,['你好。'])
    def test_audio_and_pixel_anchors_rejected(self):
        p=latent.request(['你好。'],'portrait.png')
        for key,value in [('audio','forced'),('audio_file','bad.wav'),('first_frame','tail.png'),('last_frame','portrait.png')]:
            q=copy.deepcopy(p);q[key]=value
            with self.assertRaises(ValueError):latent.validate(q,['你好。'])
    def test_sentence_budget(self):
        sentence='今天阳光很好，我们一起去公园走走，看看花朵。'
        p=latent.plan(sentence*5)
        self.assertTrue(p['truncated']);self.assertEqual(p['texts'],[sentence]*3)
        p=latent.plan('好'*31+'。')
        self.assertEqual(p['texts'],[])
    def test_no_homophone_forgiveness(self):
        self.assertEqual(native_asr.normalized('你好，世界！'),'你好世界')
        self.assertNotEqual(native_asr.normalized('花朵'),native_asr.normalized('花多'))
    def test_sapi_cannot_run_by_default(self):
        with patch.dict('os.environ',{},clear=True):
            with self.assertRaisesRegex(RuntimeError,'disabled'):sapi('test','unused',0,0,'unused.wav')
    def test_observed_seam_jump_is_blocked(self):
        path=Path('evidence/latent-ab/controlled/latent.mp4')
        if not path.exists():self.skipTest('local regression fixture unavailable')
        result=inspect_native(path,3)
        self.assertIn('latent seam 1 appearance jump',result['reasons'])

if __name__=='__main__':unittest.main()
