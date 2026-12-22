"""Focused, offline tests for segment timing extraction and the SSE boundary."""
import asyncio
import json
import os
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import gpu_perf, native_worker, server
from app.profiling import Trace, segment_perf


class PerformanceTests(unittest.IsolatedAsyncioTestCase):
    async def test_gpu_window(self):
        readings = iter([(80, 20000, 24576), None, OSError(), (100, 22000, 24576)])
        main = threading.get_ident()
        threads = []
        def query():
            threads.append(threading.get_ident())
            value = next(readings, None)
            if isinstance(value, Exception):
                raise value
            return value

        sampler = gpu_perf.GpuSampler(query, interval=.01)
        self.addAsyncCleanup(sampler.close)
        async with asyncio.timeout(2):
            while len(sampler.samples) < 2:
                await asyncio.sleep(.005)
        perf = await sampler.finish()
        self.assertTrue(sampler.task.done())
        self.assertNotIn(main, threads)
        self.assertEqual(perf, dict(gpu_util_avg=90, gpu_util_peak=100,
            gpu_mem_peak_mb=22000, gpu_mem_min_free_mb=2576, gpu_mem_total_mb=24576))

    async def test_gpu_endpoints(self):
        query = Mock(side_effect=[(0, 0, 24576), (90, 24576, 24576)])
        sampler = gpu_perf.GpuSampler(query)
        sampler.stop.set()
        await asyncio.wait_for(sampler.task, 2)
        perf = await sampler.finish()
        self.assertEqual(query.call_count, 2)
        self.assertEqual(perf['gpu_util_avg'], 45)
        self.assertEqual(perf['gpu_mem_min_free_mb'], 0)
        self.assertTrue(sampler.task.done())

    async def test_gpu_unavailable(self):
        for value in (None, FileNotFoundError(), subprocess.TimeoutExpired('smi', 1.4),
                      (101, 1, 2), (1, 3, 2), ('N/A', 0, 1)):
            sampler = gpu_perf.GpuSampler(Mock(side_effect=[value, value]))
            perf = await sampler.finish()
            self.assertEqual(list(perf.values()), [None]*5)
            self.assertTrue(sampler.task.done())

    async def test_gpu_slow_query(self):
        release = threading.Event()
        sampler = gpu_perf.GpuSampler(lambda: release.wait(1))
        try:
            async with asyncio.timeout(.5):
                perf = await sampler.finish()
            self.assertIsNone(perf['gpu_util_avg'])
            self.assertTrue(sampler.task.done())
        finally:
            release.set()

    def test_gpu_smi(self):
        with (patch.dict(os.environ, H3_NVML='0'),
              patch.object(gpu_perf.subprocess, 'run') as run):
            run.return_value.stdout = b' 94, 20910, 24576\r\n'
            self.assertEqual(gpu_perf.query_gpu(), (94, 20910, 24576))
            self.assertLessEqual(run.call_args.kwargs['timeout'], 1.5)
            run.return_value.stdout *= 2
            self.assertIsNone(gpu_perf.query_gpu())

    def test_gpu_nvml(self):
        lib = Mock()
        def count(ptr):
            ptr._obj.value = 1
            return 0
        def rates(device, ptr):
            ptr._obj[0] = 92
            return 0
        def memory(device, ptr):
            ptr._obj[:] = [x * 1048576 for x in (24576, 3072, 21504)]
            return 0
        lib.nvmlDeviceGetCount_v2.side_effect = count
        lib.nvmlDeviceGetHandleByIndex_v2.return_value = 0
        lib.nvmlDeviceGetUtilizationRates.side_effect = rates
        lib.nvmlDeviceGetMemoryInfo.side_effect = memory
        with patch.object(gpu_perf.gpu_guard, '_driver', return_value=lib):
            self.assertEqual(gpu_perf.gpu_guard.device_metrics(), (92, 21504, 24576))
            lib.nvmlDeviceGetCount_v2.side_effect = None
            lib.nvmlDeviceGetCount_v2.return_value = 0
            self.assertIsNone(gpu_perf.gpu_guard.device_metrics())

    def test_overlap(self):
        tela = dict(encode_ms=50, dit_ms=2100, decode_ms=400, io_ms=65, wall_ms=2700,
                    early_io_ms=0, cache_hit=False, attention=dict(rows=8192, sparse_steps=[1, 3]),
                    attention_steps=[dict(steps=4)], private='omit')
        spans = [
            dict(stage='llm_total', duration_s=1.2),
            dict(stage='unified_model', duration_s=1, first_token_s=.25, provider_url='omit'),
            dict(stage='tela_http_total', sequence=7, duration_s=3, tela=tela),
            dict(stage='tela_http_total', sequence=8, duration_s=5, tela={'dit_ms':4000}),
            dict(stage='visual_qc', sequence=6, duration_s=2),
        ]
        stages = ('h3_prompt_assembly', 'app_gpu_queue', 'gpu_guard_preflight',
                  'native_writer_wait', 'anchor_decode', 'publish_transcode',
                  'audio_presence_check', 'asr_total')
        spans.extend(dict(stage=k, sequence=7, duration_s=.0125) for k in stages)
        event = dict(sequence=7, total_s=4, render_s=3, request_latency_s=6)
        perf = segment_perf(dict(**event, profile=dict(spans=spans)))
        self.assertEqual(perf, {
            **{k:v for k,v in event.items() if k != 'sequence'},
            **{k:v for k,v in tela.items() if k.endswith('_ms')},
            **{k+'_ms':12.5 for k in stages},
            'llm_total_ms':1200, 'unified_model_ms':1000, 'first_token_ms':250,
            'tela_http_total_ms':3000, 'cache_hit':False, 'rows':8192,
            'sparse_steps':[1,3], 'steps':4,
        })

    def test_partial(self):
        self.assertEqual(segment_perf({}), {})
        self.assertEqual(segment_perf(dict(render_s=None, tela=dict(dit_ms=0,
            attention_steps=[dict(step=0, steps=1, rows=256, sparse=False)]))),
            dict(dit_ms=0, steps=1, rows=256, sparse_steps=[]))

    async def test_late_diagnostics(self):
        trace = Trace()
        session = Mock()
        with (patch('app.timeline.emit'), patch.object(native_worker.storage, 'run', AsyncMock()),
              patch.object(native_worker, 'inspect_native', return_value={'reasons':[]}),
              patch.object(native_worker.native_asr, 'verify', AsyncMock(return_value={'exact':True}))):
            for seq, text in enumerate(('hello', ''), 1):
                await native_worker.record_diagnostics(session, trace, Path('mock'), None,
                                                       [text], {}, {}, seq, 5)
                call = session.emit.call_args
                self.assertEqual(call.args, ('quality_diagnostic',))
                self.assertEqual(call.kwargs['sequence'], seq)
                expected = {'visual_qc_ms', 'asr_total_ms'} if text else {'visual_qc_ms'}
                self.assertEqual(set(call.kwargs['perf']), expected)

    async def test_stream(self):
        old = dict(event='segment', revision=2, sequence=1, profile={}, tela={}, health_before={})
        sampler = gpu_perf.GpuSampler(lambda: (94, 20910, 24576))
        sampler.stop.set()
        await asyncio.wait_for(sampler.task, 2)
        trace = Trace()
        trace.mark('gpu_perf', sequence=2, **await sampler.finish())
        trace.mark('gpu_perf', sequence=3, gpu_util_avg=12)
        perf = segment_perf(dict(sequence=2, profile=trace.export(), tela=dict(dit_ms=314)))
        diagnostic = dict(event='quality_diagnostic', revision=2, sequence=2,
                          perf=dict(visual_qc_ms=12, asr_total_ms=50))
        session = SimpleNamespace(closed=True, signal=asyncio.Event(), events=[
            old, dict(old, sequence=2, perf=perf),
            dict(diagnostic, quality={'frames':[]}, asr={'text':'omit'}),
            dict(event='quality_diagnostic', quality={})])
        req = SimpleNamespace(headers={}, is_disconnected=AsyncMock(return_value=False))
        with patch.object(server, 'get_session', return_value=session):
            response = await server.events('demo', req)
            data = [json.loads(chunk.split('data: ')[1]) async for chunk in response.body_iterator
                    if chunk.startswith('id:')]
        legacy, current, update = data
        self.assertNotIn('perf', legacy)
        self.assertEqual(current['perf'], perf)
        self.assertEqual(current['perf']['gpu_util_avg'], 94)
        self.assertEqual(current['perf']['gpu_mem_min_free_mb'], 3666)
        self.assertEqual(current['url'], '/api/sessions/demo/segments/2.mp4?revision=2')
        for item in (legacy, current):
            self.assertFalse({'profile','tela','health_before'} & item.keys())
        self.assertEqual(update, diagnostic)


if __name__ == '__main__':
    unittest.main()
