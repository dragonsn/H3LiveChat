"""Offline replay of explicit camera ownership and one-shot motion."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from app import conversation, director, latent
from app.profiling import Trace
from scripts.test_camera_priority import decode
from scripts.test_world_state import enter, plan, shot


CLOSE = 'Vertical 9:16 tight close-up, face fills the frame.'
STYLE = 'TikTok captions and UI, handheld phone framing, handheld selfie-style.'
PATH = 'The camera moves steadily closer from the current vertical full-body view to a tight close-up.'
COMMAND = '\u76f8\u673a\u53d8\u4e3a\u8fd1\u8ddd\u79bb\u76f8\u673a'


def prompt(item, version):
    return latent.request(['Okay.'], None, directions=[item], continuing=True,
                          debug=dict(prompt_version=version))['prompt']


class CameraLock(unittest.IsolatedAsyncioTestCase):
    def assert_locked(self, item, view):
        for version in ('v1', 'v2'):
            text = prompt(item, version)
            self.assertIn('Camera: locked-off ' + view, text)
            self.assertIn('Tripod-mounted, fixed focal length', text)
            self.assertIn('TikTok captions and UI', text)
            self.assertNotRegex(text.lower(), 'moves steadily closer|reframes the lead|current vertical full-body view|'
                                             'handheld phone framing|handheld selfie-style|dollies in|target view:')

    async def test_full_to_close_and_speech_successor(self):
        before = dict(enter(), camera=dict(default='Vertical full-body view'), style=STYLE, user_fields=['style'])
        raw = plan(dict(op='keep'), shot('Okay.', camera=PATH, camera_source=COMMAND,
                   changes=[dict(field='framing', value=CLOSE)], explicit_fields=['framing']))
        with TemporaryDirectory() as tmp:
            session = SimpleNamespace(directory=Path(tmp), revision=1, cid=director.PRESET,
                                      history=[], history_version=1, prompt='', closed=False)
            director.commit(session, 0, session.cid, before, None)
            with patch.object(conversation, 'call', AsyncMock(return_value=(json.dumps(raw), {}))) as call:
                head = (await conversation.prepare(session, COMMAND, 'unused', Trace()))['parts'][0]['shot']
            call.assert_awaited_once()
            self.assertIn('acknowledge the fixed view', call.await_args.args[0][0]['content'])
            self.assert_locked(head, CLOSE)
            director.commit(session, 1, session.cid, head['fields'], None)
            saved = director.load(session)['fields']
            self.assertEqual(saved['camera']['target'], CLOSE)
            self.assertEqual(saved['style'], director.static_style(STYLE))
            stale = dict(saved, camera_mode=before['camera']['default'])
            current = director.visible_fields(stale)
            self.assertEqual(current['camera']['target'], CLOSE)
            self.assertNotIn('world_camera_default', current)
            follow = decode('Tell me more.', stale, camera=PATH)
            self.assert_locked(follow, CLOSE)
            self.assertEqual(follow['fields']['camera']['target'], CLOSE)
            reset = decode('reset camera', saved)
            self.assertEqual(reset['fields']['camera']['default'], before['camera']['default'])

    def test_motion_once(self):
        for cue, path in (('\u76f8\u673a\u62c9\u8fd1', 'dollies in'), ('\u63a8\u8fd1', 'dollies in'),
                          ('\u73af\u7ed5', 'orbits the lead'), ('\u8ddf\u62cd', 'tracks the lead'),
                          ('zoom in', 'zooms in'), ('pull back', 'pulls back')):
            head = decode(cue, dict(style=STYLE, framing=director.FULL_VIEW))
            for version in ('v1', 'v2'):
                text = prompt(head, version)
                self.assertEqual(text.count(path), 1, text)
                self.assertNotIn('locked-off', text)
            follow = decode('Continue.', head['fields'])
            self.assert_locked(follow, head['fields']['camera']['target'])
            self.assertFalse(follow['fields']['camera'].get('path'))

    def test_static_overrides_style_and_path(self):
        before = dict(style=STYLE + ' The camera reframes the lead. ' + PATH, framing=CLOSE)
        for cue in ('fixed camera', 'static', 'locked camera', '\u955c\u5934\u4e0d\u8981\u52a8',
                    '\u56fa\u5b9a\u955c\u5934', '\u76f8\u673a\u505c\u4f4f'):
            head = decode(cue, before, camera=PATH,
                          changes=[dict(field='framing', value='Wide shot.')])
            self.assert_locked(head, CLOSE)
            self.assert_locked(decode('Continue.', head['fields']), CLOSE)

    def test_mixed_directions_and_non_commands(self):
        for message in ('Explain orbit.', 'Say "push in"', 'Play another track.', "Don't zoom in."):
            self.assertFalse(decode(message, {})['fields']['camera'].get('path'))
        head = decode('\u76f8\u673a\u62c9\u8fd1', dict(framing=CLOSE, user_framing=True), camera=PATH)
        self.assertEqual(head['fields']['camera']['path'], 'The camera dollies in.')
        path = 'The camera orbits slowly around the lead.'
        head = decode('Orbit, close-up.', dict(style=STYLE), camera=path)
        self.assertEqual(head['fields']['camera']['path'], path)
        self.assert_locked(decode('Continue.', head['fields']), 'Close-up')
        static = decode('Close-up, do not zoom in.', dict(style=STYLE), camera=PATH)
        self.assert_locked(static, 'Close-up')

    def test_crop_without_model_path(self):
        for cue in (COMMAND, 'close-up', 'static camera close-up', 'full-body', 'wide shot', 'medium shot', '\u8fdc\u666f'):
            head = decode(cue, dict(style=STYLE, framing=director.FULL_VIEW))
            self.assert_locked(head, 'Close-up' if cue in (COMMAND, 'static camera close-up') else head['fields']['camera']['target'])


if __name__ == '__main__':
    unittest.main()
