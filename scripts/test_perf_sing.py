"""Offline Top5 song coverage. Set H3_TEST_RELEASE to the candidate release."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import test_perf_top5 as top5, test_singing


class SongBoundary(unittest.TestCase):
    def test_director_preserves_all_lyric_edges(self):
        lines = ['海风吹过清晨的屋顶', '红色瓦片接住了黎明'] * 9
        world = dict(world='Sunport', camera_mode='Chase', active_action='Runs',
                     world_rules='Real gravity', style='Historical 3D')
        for fields in ({}, world):
            for style in ('sing', 'aria', 'folk'):
                parts = test_singing.decode(test_singing.shot(lines.copy(), vocal=style), before=fields)
                self.assertEqual([part['text'] for part in parts], lines)
                self.assertEqual(sum(top5.pipeline.same_shot(a['shot'], b['shot'])
                                     for a, b in zip(parts, parts[1:])), 17)

    def test_stable_and_changed(self):
        for style in ('sing', 'aria', 'folk'):
            for fields in ({}, {'world': 'Sunport', 'active_action': 'Runs', 'camera_mode': 'Chase'}):
                a = dict(top5.dialogue.continuation(fields), vocal=style)
                same = top5.pipeline.same_shot
                self.assertTrue(same(a, a.copy()))
                for change in (dict(camera='Pan'), dict(action='Walk'), dict(action_mode='once'),
                               dict(edits={'outfit': 'blue'}), dict(changed=True), dict(reset=True),
                               dict(cutscene=True), dict(entry_frames=100), dict(sound='Bell'),
                               dict(conflicts_active=True), dict(language='en'), dict(vocal='speech'),
                               dict(vocal='aria' if style != 'aria' else 'folk')):
                    self.assertFalse(same(a, a | change), change)
                    self.assertFalse(same(a | change, a), change)
                for field in ('identity', 'scene', 'world', 'active_action', 'camera_mode', 'outfit'):
                    self.assertFalse(same(a, a | dict(fields=fields | {field: 'different'})))
                silent = a | dict(fields=fields | dict(active_action_silent=True))
                self.assertFalse(same(silent, silent))
        unknown = a | dict(vocal='unknown')
        self.assertFalse(same(unknown, unknown))


class LyricWorker(top5.Worker):
    """Repeat original rollback, cancellation, stale and commit tests with lyrics."""
    def setUp(self):
        super().setUp()
        for item in self.s.directed_parts:
            item['shot'].update(vocal='sing', language='zh')
        self.early = []
        env = patch.dict(os.environ, H3_EARLY_TAIL='1')
        env.start()
        self.addCleanup(env.stop)

    async def render(self, *args, **kwargs):
        self.early.append(kwargs.get('early', False))
        return await super().render(*args, **kwargs)

    async def test_order_once(self):
        await super().test_order_once()
        self.assertEqual(self.early, [True, True, False])

    async def test_serial_switch(self):
        await super().test_serial_switch()
        self.assertFalse(any(self.early))

    async def test_mixed_camera_and_speech(self):
        self.s.directed_parts[1]['shot']['camera'] = 'Pan left.'
        events = await self.execute()
        self.assertEqual([e['prefetched'] for e in events], [False] * 3)
        self.assertFalse(any(self.early))

    async def test_style_switch(self):
        self.s.directed_parts[2]['shot']['vocal'] = 'folk'
        events = await self.execute()
        self.assertEqual([e['prefetched'] for e in events], [False, True, False])
        self.assertEqual(self.early, [True, False, False])


if __name__ == '__main__':
    unittest.main()
