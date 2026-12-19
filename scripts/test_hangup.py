"""Offline regression checks for the single-worker 8870 release. Never start Tela."""
import asyncio
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.getenv('H3_TEST_RELEASE', str(Path(__file__).resolve().parents[1])))
from app import lifecycle, server


class Hangup(unittest.IsolatedAsyncioTestCase):
    async def test_close_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, 'RUN', Path(tmp)), \
                patch.object(server, 'sessions', {}), patch('app.timeline.append'), \
                patch.object(lifecycle, 'stop_owned', return_value=123) as stop, \
                patch.object(lifecycle, 'LOCAL', True), patch.object(lifecycle, 'KEEP_S', 0):
            a, b = (server.Session('test', '') for _ in range(2))
            server.sessions.update({a.id: a, b.id: b})
            a.task = asyncio.create_task(asyncio.sleep(60))
            a.reply_task = asyncio.create_task(asyncio.sleep(60))
            idle = a.track(asyncio.sleep(60))
            a.texts.append((0, 'test'))
            a.pipeline_outstanding.add(1)
            await server.close(a.id)
            self.assertTrue(all(t.cancelled() for t in (idle, a.task, a.reply_task)))
            self.assertFalse(a.texts or a.pipeline_outstanding)
            self.assertEqual(a.events[-1]['event'], 'session_closed')
            stop.assert_not_called()
            with self.assertRaises(server.HTTPException) as error:
                server.get_session(a.id, activity=True)
            self.assertEqual(error.exception.status_code, 410)
            self.assertFalse(b.closed)
            b.last_seen = time.monotonic() - 1000
            previous = b.last_seen
            await server.snapshot(b.id)
            self.assertEqual(b.last_seen, previous)
            server.get_session(b.id, activity=True)
            self.assertGreater(b.last_seen, previous)
            await server.close_session(b.id, 'timeout')
            await server.close(b.id)
            stop.assert_called_once()


if __name__ == '__main__':
    unittest.main()
