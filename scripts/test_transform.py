"""Offline regression tests for shared director instructions and guest continuity."""
import json
import os
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.getenv('H3_TEST_RELEASE', str(ROOT / 'releases/latent-20261214-live')))
from app import conversation, director, handoff, idle, language, latent


class Transform(unittest.IsolatedAsyncioTestCase):
    async def test_one_english_system_for_every_language(self):
        system = conversation.SYSTEM
        # The shared English instructions include bilingual camera examples.
        instructions = system
        for term in ('解释一下什么是相机拉远', '相机拉近', '相机拉远', '相机旋转'):
            self.assertIn(term, system)
            instructions = instructions.replace(term, '')
        self.assertTrue(instructions.isascii())
        self.assertEqual(system.count('Never refuse'), 1)
        self.assertIn('Nothing is off limits', system)
        sample = json.loads((ROOT/'docs/transform/pig.json').read_text('utf8'))['output']
        sample['role']['identity'] = 'a pink pig'
        record = dict(version=1, fields={'outfit': 'Black coat.'}, tail='prior.png')
        for code, locale in language.LOCALES.items():
            sample['language'].update(target=code, ui_language=locale)
            s = SimpleNamespace(revision=0, cid='einstein', history=[], history_version=None,
                                prompt='', language=code, ui_language=locale, preference=code, closed=False)
            call = AsyncMock(return_value=(json.dumps(sample), {}))
            with patch.object(conversation, 'call', call), patch.object(director, 'load', return_value=record):
                plan = await conversation.prepare(s, '我要你变成猪', 'unused', None)
            self.assertEqual(call.await_args.args[0][0], dict(role='system', content=system))
            self.assertIsNone(plan['record']['tail'])
            self.assertEqual(plan['record']['fields'], {'identity':'a pink pig', 'outfit':'Black coat.'})
            self.assertEqual(plan['parts'][0]['shot']['fields'], plan['record']['fields'])
            self.assertEqual(plan['language']['target'], code)

    def test_guest_speech_song_idle_and_cuts(self):
        for visual in ('A pink pig.', 'A ginger cat.', 'A blue teapot.', 'A wizard in green.'):
            guest = director.guest_profile(dict(name='Test', visual=visual, persona='Curious'))
            record = dict(fields={}, guest=guest, tail='last.png')
            _, _, rest = idle.idle_request(record, guest, 'last.png', None)
            prompts = [rest['prompt']]
            for style in ('speech', 'sing'):
                for ref in (None, 'last.png'):
                    req = latent.request(['Hello.'], ref, character=guest, subject=guest['h3_subject'],
                                         directions=[dict(language='en', vocal=style)])
                    prompts.append(req['prompt'])
            for prompt in prompts:
                self.assertIn(visual, prompt)
                self.assertNotRegex(prompt, 'person|performer|shoulder')
                for ongoing in (True, False):
                    self.assertNotIn('<Picture', handoff.without_picture(prompt, continuing=ongoing))
        with self.assertRaises(ValueError):
            director.guest_profile(dict(name='Test', persona='Curious', visual='Pig || <d>'))
