"""No hardware or model files required."""
import asyncio
import os
import unittest
from unittest.mock import AsyncMock, Mock, patch

import numpy as np
from app import native_asr, voice
from app.mic_asr import MicrophoneASR


class MicrophoneTests(unittest.IsolatedAsyncioTestCase):
    def test_vad_preserves_raw_onset_and_tail(self):
        for size in (4, 8):
            with patch('app.audio_input.SpeechDetector') as detector:
                vad = voice.MeetingVAD(pre_roll_blocks=size)
                detector.return_value.feed.side_effect = [[p] for p in
                    [.59]*9 + [.60]*2 + [.35] + [.34]*8]
                blocks = [np.full(4800,i/1000,np.float32) for i in range(1,21)]
                for block in blocks[:-1]:
                    self.assertIsNone(vad.feed(block))
                np.testing.assert_array_equal(vad.feed(blocks[-1]),np.concatenate(blocks[11-size:]))

    @patch.object(voice, 'lock', new_callable=asyncio.Lock)
    async def test_cancelled_preview_cannot_steal_final(self, lock):
        entered, resume = asyncio.Event(), asyncio.Event()
        async def slow(x):
            self.assertEqual(x.shape,(1600,))
            entered.set()
            await resume.wait()
            return 'partial'
        x = np.zeros(4800,np.float32)
        preview = asyncio.create_task(voice.transcribe(x,slow))
        await entered.wait()
        preview.cancel()
        next_call = AsyncMock(return_value='final')
        final = asyncio.create_task(voice.transcribe(x,next_call))
        await asyncio.sleep(.01)
        self.assertTrue(lock.locked())
        next_call.assert_not_called()
        resume.set()
        with self.assertRaises(asyncio.CancelledError):
            await preview
        self.assertEqual(await final,'final')

    async def test_fallback(self):
        x = np.ones(16000,np.float32)
        for case in ('sensevoice','missing','load_timeout','decode_timeout','eof','success'):
            mic = MicrophoneASR()
            child = Mock(returncode=None)
            child.wait = AsyncMock()
            child.stdin.drain = AsyncMock()
            child.stdout.readline = AsyncMock(side_effect=[b'""',b'' if case=='eof' else b'"language English<asr_text>Hello."'])
            if case == 'load_timeout':
                mic.load_timeout = 0
            if case == 'decode_timeout':
                mic.decode_timeout = 0
            mode = 'sensevoice' if case=='sensevoice' else 'qwen3'
            folder = 'no-such-model' if case=='missing' else '.'
            with self.subTest(case=case), patch.dict(os.environ,H3_ASR_MIC=mode,H3_ASR_QWEN_DIR=folder), \
                    patch('asyncio.create_subprocess_exec',return_value=child) as launch, \
                    patch.object(native_asr,'recognize',return_value='fallback') as fallback:
                if case=='load_timeout':
                    child.stdout.readline = asyncio.Event().wait
                await mic.warmup()
                if case=='success':
                    self.assertEqual(await mic(x),'Hello.')
                    fallback.assert_not_called()
                else:
                    self.assertEqual(await mic(x),'fallback')
                    self.assertEqual(await mic(x),'fallback')
                    self.assertIs(fallback.call_args.args[0],x)
                    self.assertIsNone(mic.worker)
                self.assertEqual(launch.await_count, int(case not in ('sensevoice','missing')))
                await mic.close()
