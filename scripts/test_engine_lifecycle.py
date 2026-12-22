"""Offline engine configuration and lifecycle tests. Never start or stop a real listener."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from app import engine, gpu_guard, lifecycle, server


class EngineConfig(unittest.TestCase):
    def test_video_defaults_and_saved_settings(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(engine,'CONF',Path(tmp)/'engine.json'), \
                patch.dict(os.environ, H3_WIDTH='', H3_HEIGHT='', H3_STEPS=''):
            fresh = engine.load()
            self.assertEqual(engine.dimensions(fresh), (384, 640))
            self.assertEqual(fresh['steps'], 4)
            self.assertFalse(engine.CONF.exists())
            saved = dict(width=320, height=512, steps=6, debug={'steps': 7})
            engine.CONF.write_text(json.dumps(saved), encoding='utf-8-sig')
            with patch.dict(os.environ, H3_WIDTH='640', H3_HEIGHT='384', H3_STEPS='5'):
                cfg = engine.save({'spark': 'off'})
                self.assertEqual(engine.dimensions(cfg), (640, 384))
                self.assertNotIn('steps', cfg['debug'])
                args = engine.args(cfg)
                self.assertEqual(args[args.index('--steps') + 1], '5')
            self.assertEqual({k:engine.load()[k] for k in saved}, saved)
            for bad in (dict(H3_WIDTH='383'), dict(H3_HEIGHT='0'), dict(H3_STEPS='17')):
                with patch.dict(os.environ, **bad), self.assertRaises(ValueError):
                    engine.load()

    def test_budget_and_quant_overrides(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(engine, 'CONF', Path(tmp)/'cfg'), \
                patch.object(engine, 'default_budgets', return_value=('18gb', '64gb')), \
                patch.dict(os.environ, H3_VRAM_BUDGET='', H3_RAM_BUDGET=''):
            def options():
                args = engine.args(engine.load())
                return [args[args.index(k)+1] for k in ('--vram-budget', '--ram-budget', '--quant')]
            self.assertEqual(options()[:2], ['18gb', '64gb'])
            engine.CONF.write_text('{"dit_quant":"w4a4"}')
            os.environ.update(H3_VRAM_BUDGET='12gb', H3_RAM_BUDGET='24gb', H3_DIT_QUANT='w4a8')
            self.assertEqual(options(), ['12gb', '24gb', 'dit=w4a8'])
            with self.assertRaises(ValueError):
                engine.save({'keep_warm_enabled': 'false'})

    def test_localized_netstat(self):
        rows = """TCP 127.0.0.1:87660 0.0.0.0:0 LISTENING 45
                  TCP 127.0.0.1:8766 127.0.0.1:5555 ESTABLISHED 46
                  TCP 127.0.0.1:8766 0.0.0.0:0 侦听� 47"""
        with patch.object(subprocess, 'run', return_value=SimpleNamespace(stdout=rows)) as run:
            self.assertEqual(engine.pid_on_port(), 47)
            self.assertEqual(run.call_args.kwargs['errors'], 'replace')
            self.assertEqual(run.call_args.kwargs['encoding'], 'locale')

    @unittest.skipUnless(os.name == 'nt', 'Windows owner predicate')
    def test_full_windows_paths(self):
        # Only the pure predicate runs. Never enumerate or terminate processes.
        checks = r"""
        $ErrorActionPreference='Stop'
        $exe='C:/My Apps/Tela.exe'
        $cmd='"C:/My Apps/Tela.exe" serve --listen 127.0.0.1:8766 --text-encoder "D:/My Models/Q.safetensors"'
        if (!(Test-TelaOwner $exe $cmd)) {throw 'slash mismatch'}
        if (Test-TelaOwner 'C:/Other/Tela.exe' $cmd) {throw 'wrong executable'}
        if (Test-TelaOwner $exe ($cmd.Replace('My Models','Elsewhere'))) {throw 'wrong encoder'}
        if (Test-TelaOwner $exe ($cmd.Replace('8766','87660'))) {throw 'wrong port'}
        if (Test-TelaOwner $exe ($cmd.Replace('serve','convert'))) {throw 'wrong command'}
        if (Test-TelaOwner $exe ($cmd+' --listen elsewhere')) {throw 'duplicate listen'}
        """
        result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
                                 engine._OWNER_CHECK + checks], capture_output=True, timeout=15,
                                env=dict(os.environ, H3_STOP_EXE=r'c:\my apps\tela.exe',
                                         H3_STOP_LISTEN='127.0.0.1:8766',
                                         H3_STOP_ENCODER=r'D:\My Models\Q.safetensors'))
        self.assertEqual(result.returncode, 0, result.stderr)


class Standby(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = 100
        self.session = SimpleNamespace(id='new', closed=False)
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(engine, 'CONF', Path(tmp)/'engine.json'))
        self.enterContext(patch.multiple(lifecycle, LOCAL=True, lock=asyncio.Lock(), KEEP_S=120,
                                        ESTIMATE_S=34, child=None, ready=True, release_at=None,
                                        starting_at=None, time=SimpleNamespace(monotonic=lambda: self.now)))
        self.enterContext(patch.object(server, 'sessions', {}))
        self.enterContext(patch.object(lifecycle, 'log'))
        self.enterContext(patch('app.timeline.append'))
        self.stop = self.enterContext(patch.object(lifecycle, 'stop_owned'))
        self.health = self.enterContext(patch.object(engine, 'health', return_value={'ready': True}))
        self.launch = self.enterContext(patch.object(engine, 'launch'))
        self.launch.return_value.poll.return_value = None
        self.enterContext(patch.object(engine, 'activate'))
        self.enterContext(patch.object(engine, 'pid_on_port', return_value=None))

    async def test_immediate_and_external(self):
        lifecycle.KEEP_S = 0
        await lifecycle.release({'new': self.session})
        self.stop.assert_not_called()
        await lifecycle.release({})
        self.stop.assert_called_once()
        self.assertFalse(lifecycle.ready)
        lifecycle.LOCAL = False
        await lifecycle.ensure(self.session)
        await lifecycle.release({})
        self.stop.assert_called_once()
        self.launch.assert_not_called()

    async def test_expiry_once(self):
        await lifecycle.release({})
        self.assertEqual(lifecycle.release_at, 220)
        self.now = 219
        await lifecycle.release({}, expired=True)
        self.stop.assert_not_called()
        self.now = 220
        await lifecycle.release({'new': self.session}, expired=True)
        self.stop.assert_not_called()
        await lifecycle.release({}, expired=True)
        await lifecycle.release({}, expired=True)
        self.stop.assert_called_once()
        self.assertIsNone(lifecycle.release_at)
        self.assertFalse(lifecycle.ready)

    async def test_watchdog_releases_after_idle_timeout(self):
        self.session.last_seen = 0
        sessions = {'new': self.session}
        async def close(sid, reason):
            self.assertEqual(reason, 'timeout')
            sessions.pop(sid)
            await lifecycle.release(sessions)
        async def tick(seconds):
            if self.now > 220:
                raise asyncio.CancelledError
            self.now += 120
        with patch.object(lifecycle, 'TIMEOUT', 200), patch.object(asyncio, 'sleep', tick):
            with self.assertRaises(asyncio.CancelledError):
                await lifecycle.watch(sessions, close)
        self.stop.assert_called_once()
        self.assertFalse(sessions)

    async def test_real_watchdog_with_short_intervals(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, 'RUN', Path(tmp)), \
                patch.object(lifecycle, 'TIMEOUT', 1), patch.object(lifecycle, 'KEEP_S', 2), \
                patch.object(lifecycle, 'time', time):
            s = server.Session('einstein', '')
            server.sessions[s.id] = s
            stopped = asyncio.Event()
            loop = asyncio.get_running_loop()
            self.stop.side_effect = lambda: loop.call_soon_threadsafe(stopped.set)
            watcher = asyncio.create_task(lifecycle.watch(server.sessions, server.close_session))
            try:
                await asyncio.wait_for(stopped.wait(), timeout=7)
                self.assertTrue(s.closed)
                self.assertNotIn(s.id, server.sessions)
                self.assertGreaterEqual(time.monotonic() - s.last_seen, 3)
                self.stop.assert_called_once()
            finally:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)

    async def test_snapshot_and_generation_agree_while_preparing(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, 'RUN', Path(tmp)):
            s = server.Session('einstein', '')
            server.sessions[s.id] = s
            lifecycle.starting_at = 95
            s.preparing = True
            snap = await server.snapshot(s.id)
            self.assertTrue(snap['restart_blocked'])
            self.assertEqual(snap['engine_loading'], dict(elapsed_s=5, estimate_s=34))
            self.assertTrue((await server.generation_status())['restart_blocked'])
            s.preparing = False
            self.assertFalse((await server.snapshot(s.id))['restart_blocked'])

    async def test_warm_reconnect_and_stale_timer(self):
        await lifecycle.release({})
        self.now = 200
        await lifecycle.ensure(self.session)
        self.assertIsNone(lifecycle.release_at)
        self.health.assert_called_once()
        self.launch.assert_not_called()
        await lifecycle.release({})
        self.now = 221
        await lifecycle.release({}, expired=True)
        self.stop.assert_not_called()
        self.assertEqual(lifecycle.release_at, 320)

    async def test_dead_listener_replaced_once_and_countdown_cleared(self):
        await lifecycle.release({})
        def launch(cfg):
            self.now += 7
            self.assertEqual(lifecycle.loading_status(), dict(elapsed_s=7, estimate_s=34))
            return Mock(poll=Mock(return_value=None))
        self.launch.side_effect = launch
        self.health.side_effect = [None, {'ready': True}]
        await asyncio.gather(lifecycle.ensure(self.session), lifecycle.ensure(self.session))
        self.launch.assert_called_once()
        self.assertTrue(lifecycle.ready)
        self.assertIsNone(lifecycle.loading_status())

    async def test_failed_start_clears_countdown(self):
        lifecycle.ready = False
        self.launch.return_value.poll.return_value = 1
        with self.assertRaises(RuntimeError):
            await lifecycle.ensure(self.session)
        self.assertIsNone(lifecycle.loading_status())
        self.assertFalse(lifecycle.ready)

    async def test_disable_flushes_pending_window(self):
        await lifecycle.release({})
        with patch.object(engine, 'status', return_value={}):
            await server.engine_config({'keep_warm_enabled': False})
        self.stop.assert_called_once()
        self.assertIsNone(lifecycle.release_at)
        await lifecycle.release({})
        self.assertEqual(self.stop.call_count, 2)

    async def test_unknown_owner_fails_closed(self):
        self.stop.side_effect = RuntimeError('unknown owner')
        with patch.object(engine, 'start') as start, self.assertRaises(server.HTTPException) as error:
            await server.engine_restart()
        self.assertEqual(error.exception.status_code, 503)
        start.assert_not_called()
        self.assertIsNone(lifecycle.loading_status())

    async def test_guard_default_health_url(self):
        with patch.dict(os.environ), patch.object(gpu_guard.httpx, 'AsyncClient') as http, \
                patch.object(gpu_guard, 'nvml_sample', AsyncMock(return_value=123)):
            os.environ.pop('H3_TELA_URL', None)
            get = http.return_value.__aenter__.return_value.get
            get.return_value = Mock(json=Mock(return_value={}))
            await gpu_guard.Guard().sample()
            get.assert_awaited_once_with('http://127.0.0.1:8766/health')


if __name__ == '__main__':
    unittest.main()
