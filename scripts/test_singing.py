"""Offline contracts for the deployed H3 director and native prompt."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from jsonschema import ValidationError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.getenv('H3_TEST_RELEASE', str(ROOT/'releases/latent-20261214-live')))
from app import conversation, dialogue, latent


LANGUAGE = dict(switch_language=False,target='zh',ui_language='zh',pinned=False,switch_only=False)


def shot(text, **extra):
    return dict(reply=text, action_mode='keep', action_name='', action='', camera='',
                reset=False, changes=[], conflicts_active=False) | extra


def decode(*shots, seconds=0, before=None, **options):
    plan = json.dumps(dict(requested_seconds=seconds, shots=shots))
    return conversation.decode(plan, before or {}, **options)


def payload(part):
    return latent.request([part['text']], None, directions=[part['shot']], size='320x512')


class Singing(unittest.TestCase):
    def test_spoken_compatibility(self):
        original, = decode(shot('来唱歌吧。'))
        spoken, = decode(shot('来唱歌吧。', vocal='speech'))
        self.assertEqual(original, spoken)
        visual = 'One person. Clean live-action footage, natural realistic movement, unobstructed picture. '
        speech = 'The person speaks in Chinese: <d>[Chinese] 来唱歌吧。</d>'
        for flag, cue in [('1', 'Vertical portrait video, 5:8. '), ('0', '')]:
            with patch.dict(os.environ, H3_ORIENTATION_PROMPT=flag):
                self.assertEqual(payload(spoken)['prompt'], visual + cue + speech)

    def test_only_cue_changes(self):
        text = '今天的天气真好。'
        reference, = decode(shot(text))
        base = payload(reference)
        for style, marker in [('sing','pop song'), ('aria','operatic aria'), ('folk','Chinese folk song')]:
            with self.subTest(style=style):
                part, = decode(shot(text, vocal=style))
                data = payload(part)
                self.assertEqual(data | {'prompt':base['prompt']}, base)
                self.assertEqual(data['audio'], 'generate')
                self.assertIn(marker, data['prompt'])
                self.assertNotIn('speaks', data['prompt'])
                self.assertTrue(data['prompt'].endswith(f'<d>[Chinese] {text}</d>'))
                self.assertFalse(part['shot']['changed'])
                self.assertFalse(part['shot']['fields'])

    def test_mixed_and_continued(self):
        lyrics = '晚风吹过小山岗，月亮照着我回家。'
        before = dict(active_action='Sway gently.')
        intro, first, last, end = decode(shot('听好啦。'),
            shot(lyrics, vocal='folk', action_mode='once', action='Wave once.', camera='Pan left.'),
            shot('晚安。'), before=before)
        self.assertEqual(first['text']+last['text'], lyrics)
        self.assertIn('Wave once.', payload(first)['prompt'])
        self.assertFalse(last['shot']['action'] or last['shot']['camera'])
        for part in (first, last):
            self.assertIn('folk song', payload(part)['prompt'])
            self.assertEqual(part['shot']['fields'], before)
        for part in (intro, end):
            self.assertIn('speaks in Chinese', payload(part)['prompt'])
        self.assertEqual(before, dict(active_action='Sway gently.'))

    def test_timed_song(self):
        hint = dialogue.timing_hint('唱十秒的山歌')
        slots = dict(s01='春风轻轻吹过山岗，', s02='吹绿了田野吹开了花。')
        obj = shot(slots, vocal='folk')
        conversation.Draft202012Validator(conversation.timed_schema(hint)).validate(
            dict(role=dict(target='keep',use_default_language=False),language=LANGUAGE, requested_seconds=10, shots=[obj]))
        lines = decode(obj, seconds=10)
        self.assertEqual([p['text'] for p in lines], list(slots.values()))
        self.assertTrue(all(p['shot']['vocal']=='folk' for p in lines))

    def test_song_budget_preserves_text(self):
        lyrics = '轻风轻轻吹呀吹，星光照亮回家路。'*8
        parts = decode(shot(lyrics, vocal='aria'))
        self.assertEqual(''.join(p['text'] for p in parts), lyrics)
        self.assertTrue(all(p['estimated_s'] <= dialogue.LIMIT for p in parts))
        self.assertTrue(all(p['shot']['vocal']=='aria' for p in parts))
        self.assertEqual(dialogue.compact_windows(decode(shot(['风轻轻吹呀吹，']*4, vocal='sing'))), set())

    def test_refrain_and_long_verse_retain_line_breaks(self):
        lines = ['星光落在草叶上轻轻闪', '啊呀', '晚风吹过小山岗，月亮照着我回家。', '金币叮当随风飘向远方']
        parts = decode(shot(lines, vocal='sing'))
        self.assertEqual([p['text'] for p in parts], lines[:2]+['晚风吹过小山岗，','月亮照着我回家。',lines[-1]])

    def test_single_quoted_lyric_does_not_gain_verses(self):
        msg = '用咏叹调唱出来：“月亮啊，照我回家。”'
        verses = ['月亮啊，照我回家，', '银辉洒满归途长。']
        part, = decode(shot(verses, vocal='aria'), message=msg)
        self.assertEqual(part['text'], '月亮啊，照我回家。')
        spoken = decode(shot(verses), message=msg)
        self.assertEqual(''.join(p['text'] for p in spoken), ''.join(verses))
        themed = decode(shot(verses, vocal='folk'), message='请用民歌唱一首，主题是：“夜色”。')
        self.assertEqual([p['text'] for p in themed], verses)

    def test_silence_and_greeting(self):
        silent, = decode(shot('不出声。', vocal='aria', action_mode='silence'))
        still, = decode(shot('继续。', vocal='folk'), before=silent['shot']['fields'])
        for part in (silent, still):
            self.assertEqual(payload(part)['audio'], 'none')
            self.assertNotIn('<d>', payload(part)['prompt'])
            self.assertNotIn('sings', payload(part)['prompt'])
        hello, = decode(shot('我在。', vocal='sing'), greeting=True)
        self.assertIn('speaks', payload(hello)['prompt'])

    def test_refuse_invalid_structure(self):
        with self.assertRaises(ValidationError):
            decode(shot('你好', vocal='sing || other'))
        for bad in ('<d>你好', '啊||啊', '唱呀</d>'):
            with self.assertRaises(ValueError):
                decode(shot(bad, vocal='folk'))


class QuotedCommands(unittest.IsolatedAsyncioTestCase):
    async def prepare(self, msg, *, fields=None, verbatim=False, expected_calls=0):
        record = dict(preset='test', version=1, fields=fields or {})
        s = SimpleNamespace(revision=1, cid='test', prompt='', history_version=1,
                            history=[], closed=False)
        fallback = json.dumps(dict(role=dict(target='keep',use_default_language=False),language=LANGUAGE, shots=[shot('普通对白。')]))
        server = SimpleNamespace(character=lambda _: dict(name='Test',prompt_name='Test', persona='Test'))
        with patch.object(conversation.director, 'load', return_value=record), \
             patch.dict(sys.modules, {'app.server':server}), \
             patch.object(conversation, 'call', AsyncMock(return_value=(fallback, {}))) as request:
            result = await conversation.prepare(s, msg, 'unused', None, verbatim)
            self.assertEqual(request.await_count, expected_calls)
            self.assertEqual(result['timing']['model_calls'], expected_calls)
            self.assertFalse(s.api_waiting)
        return result['parts']

    async def test_exact_cues_keep_lyrics_and_current_scene(self):
        fields = dict(scene='Forest.', active_action='Sway gently.')
        line = '风吹呀，吹过小山岗。'
        for style in ('sing','aria','folk'):
            for msg in (f'{style}: “{line}”', f' {style.upper()}："{line}"！ '):
                part, = await self.prepare(msg, fields=fields)
                self.assertEqual(part['text'], line)
                self.assertEqual(part['shot']['vocal'], style)
                self.assertEqual(part['shot']['fields'], fields)
                self.assertFalse(part['shot']['changed'])
                self.assertIn(latent.SONGS[style], payload(part)['prompt'])

    async def test_prose_and_verbatim_still_use_director(self):
        for msg in ('别唱 aria: “山花开”。', '请解释 sing: “山花开”', 'folk: “山花开”，再挥手。',
                    'aria: 是什么意思？', 'sing: “风”还是“雨”', 'song: “你好”'):
            part, = await self.prepare(msg, expected_calls=1)
            self.assertIn('speaks in Chinese', payload(part)['prompt'])
        await self.prepare('sing: “山花开”', verbatim=True, expected_calls=1)

    async def test_explicit_cue_respects_silence_and_rejects_markup(self):
        part, = await self.prepare('aria: “风吹呀”', fields={'active_action_silent':True})
        self.assertEqual(payload(part)['audio'], 'none')
        for msg in ('folk: “山||花”','sing: “<d>山花</d>”'):
            with self.assertRaises(ValueError):
                await self.prepare(msg)


if __name__ == '__main__':
    unittest.main()
