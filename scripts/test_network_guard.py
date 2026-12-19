"""Offline server-side regression for restart during a reply and empty errors."""
import sys
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import test_perf_top5 as top5


class NetworkGuard(unittest.IsolatedAsyncioTestCase):
    async def test_busy_restart_has_no_side_effects(self):
        server = top5.server
        session = SimpleNamespace(closed=False, active_render=False, texts=[], reply_task=None)
        with (patch.dict(server.sessions, {'test': session}, clear=True),
              patch.object(server, 'save_options', AsyncMock()) as save,
              patch.object(server.lifecycle, 'stop_owned') as stop,
              patch.object(server.engine, 'start') as start,
              patch.object(server.lifecycle, 'ready', True)):
            for field, value in [('active_render', True), ('texts', ['queued']),
                                 ('reply_task', SimpleNamespace(done=lambda: False))]:
                with patch.object(session, field, value), self.assertRaises(HTTPException) as err:
                    await server.engine_restart({'width': 384})
                self.assertEqual(err.exception.status_code, 409)
                self.assertTrue(server.lifecycle.ready)
            save.assert_not_called()
            stop.assert_not_called()
            start.assert_not_called()

    async def test_idle_restart_still_allowed(self):
        server = top5.server
        with (patch.dict(server.sessions, {}, clear=True),
              patch.object(server, 'save_options', AsyncMock(return_value={'width': 384})),
              patch.object(server.lifecycle, 'stop_owned') as stop,
              patch.object(server.lifecycle, 'ready', True),
              patch.object(server.lifecycle, 'child', None),
              patch.object(server.engine, 'start') as start,
              patch.object(server.engine, 'status', return_value={'ready': True})):
            self.assertTrue((await server.engine_restart({'width': 384}))['ready'])
            stop.assert_called_once()
            start.assert_called_once_with({'width': 384})

    async def test_transport_failure_reports_type_once(self):
        worker = top5.Worker('test_order_once')
        self.addCleanup(worker.doCleanups)
        worker.setUp()
        with patch.object(top5.media, 'render', AsyncMock(side_effect=httpx.ReadError(''))) as render:
            self.assertEqual(await worker.execute(), [])
            render.assert_awaited_once()
        errors = [event for event in worker.s.events if event['event'] == 'error']
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]['stage'], 'native_render')
        self.assertIn('ReadError', errors[0]['message'])
        self.assertFalse(errors[0]['automatic_retry'])
        self.assertFalse(worker.s.active_render)


if __name__ == '__main__':
    unittest.main()
