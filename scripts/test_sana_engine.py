"""Offline SANA graph, ComfyUI protocol and worker contract tests."""
import asyncio
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import AsyncMock, patch
import uuid

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import sana

PAYLOAD = dict(prompt='Rain. <d>[Chinese] 你好。\n再见。</d>', size='512x320', frames=124, seed=0)


@contextmanager
def workspace():
    runtime = (ROOT / 'runtime').resolve()
    path = runtime / ('test-sana-' + uuid.uuid4().hex)
    path.mkdir(parents=True)
    try:
        yield path
    finally:
        if path.resolve().parent == runtime:
            shutil.rmtree(path)


class Mapping(unittest.TestCase):
    def test_prompt(self):
        self.assertEqual(sana.format_prompt(PAYLOAD['prompt'] + '<d>Again</d>'),
                         'integrated_multimodal_description: Rain.\n\n'
                         'overall_soundscape: Natural room ambience and physical sounds matching the action.\n\n'
                         'non_diegetic_music: N/A')
        self.assertIn('overall_soundscape: Wind.', sana.format_prompt('Rain.', 'Wind.'))

    def test_duration(self):
        for frames, seconds in [(1, 5), (100, 5), (120, 5), (121, 10), (124, 5), (125, 10),
                                (240, 10), (241, 15), (360, 15)]:
            self.assertEqual(sana.duration(frames), seconds)
        for frames in (0, -1, 361, 120.5):
            with self.assertRaises(ValueError):
                sana.duration(frames)

    def test_dimensions(self):
        self.assertEqual(sana.dimensions('256x1280'), (256, 1280))
        for size in ('224x320', '512x1312', '513x320', '512x319', '320', '512x320x24', ''):
            with self.assertRaises(ValueError):
                sana.dimensions(size)

    def test_graph(self):
        graph = sana.build_graph(dict(PAYLOAD, first_frame='ignore', refs=['ignore'], steps=8))
        self.assertEqual([node['class_type'] for node in graph.values()], [
            'SANAVideo25ModelLoader', 'SANAVideo25TextEncode', 'SANAVideo25Sampler',
            'SANAVideo25VAEDecode', 'VHS_VideoCombine'])
        loader, encoder, sampler, decode, combine = [node['inputs'] for node in graph.values()]
        self.assertEqual(loader, dict(model_name=sana.MODEL, offload_mode='gpu_resident'))
        self.assertEqual(encoder['text_encoder_name'], sana.ENCODER)
        self.assertNotIn('<d>', encoder['prompt'])
        self.assertEqual(sampler, dict(sana25_model=['1', 0], cond=['2', 0], width=512, height=320,
                                      duration=5, fps=24, steps=4, seed=0,
                                      audio_vae_source='C:/UE/sana25_assets/minimax'))
        self.assertEqual(decode, dict(video_latent=['3', 0], tiled=True, video_vae_source='C:/UE/sana25_assets/ltx'))
        self.assertEqual(combine['images'], ['4', 0])
        self.assertEqual(combine['audio'], ['3', 1])
        self.assertEqual((combine['frame_rate'], combine['format'], combine['pix_fmt'], combine['crf']),
                         (24, 'video/h264-mp4', 'yuv420p', 19))

    def test_worker_in_fresh_process(self):
        env = dict(os.environ, H3_ENGINE='sana25', H3_SANA_DURATION='5', H3_DWD='1', H3_HANDOFF='latent', H3_CPU_PARTITION='1',
                   H3_PREFIX_REFRESH='pulse', H3_SPLIT_HISTORY='1', H3_EXTERNAL_LLM='1')
        subprocess.run([sys.executable, '-B', __file__, '--worker'], cwd=ROOT, env=env, check=True, timeout=30)


class ComfyMock:
    def __init__(self, root):
        self.posts = []
        self.cancelled = []
        self.clip = root / 'clips' / 'test-audio.mp4'
        self.clip.parent.mkdir()
        self.clip.write_bytes(b'clip')
        self.record = dict(status=dict(completed=True), outputs={'5': {'gifs': [
            dict(filename=self.clip.name, subfolder='clips', type='output')]}})

    def __call__(self, request):
        route = request.url.path
        if request.method == 'POST':
            body = json.loads(request.content)
            if route == '/prompt':
                assert body['client_id'] and body['prompt']
                self.posts.append(body)
                return httpx.Response(200, json={'prompt_id': 'job'})
            assert route in ('/queue', '/interrupt')
            self.cancelled.append((route, body))
            return httpx.Response(200)
        if route == '/system_stats':
            return httpx.Response(200, json={'devices': [{'vram_free': 12345 * 1048576}]})
        if route == '/queue':
            return httpx.Response(200, json=dict(queue_running=[[]], queue_pending=[[], []]))
        if route == '/history/job':
            return httpx.Response(200, json={'job': self.record} if self.record else {})
        raise AssertionError(request.url)


class Protocol(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = self.enterContext(workspace())
        self.enterContext(patch.object(sana, 'OUTPUT', root))
        self.mock = ComfyMock(root)
        self.out = root / 'published.mp4'

    async def render(self, frames=124, **kwargs):
        return await sana.render(dict(PAYLOAD, frames=frames), self.out,
                                 transport=httpx.MockTransport(self.mock), **kwargs)

    async def test_delivery(self):
        for frames, target in [(124, 120), (125, 240), (241, 360)]:
            result = await self.render(frames)
            self.assertEqual((result['frames'], result['duration']), (target, target / 24))
            self.assertEqual(self.out.read_bytes(), b'clip')
            health = result['health_before']
            self.assertEqual((health['jobs_in_progress'], health['jobs_queued'], health['vram_free_mb']),
                             (1, 2, 12345))
            self.assertEqual(health['residency']['degraded_reason'], '')
        self.assertFalse(self.mock.cancelled)

    async def test_error_and_missing_output(self):
        self.mock.record = dict(status=dict(status_str='error', completed=False, messages=[
            ['execution_error', dict(node_type='SANAVideo25Sampler', exception_message='out of memory')]]))
        with self.assertRaisesRegex(RuntimeError, 'SANAVideo25Sampler.*out of memory'):
            await self.render()
        self.mock.record = dict(status=dict(completed=True), outputs={})
        with self.assertRaisesRegex(RuntimeError, 'MP4'):
            await self.render()
        self.assertFalse(self.out.exists())

    async def test_unreachable_health(self):
        def offline(request):
            raise httpx.ConnectError('offline', request=request)
        async with httpx.AsyncClient(base_url=sana.URL, transport=httpx.MockTransport(offline)) as client:
            status = await sana.health(client)
        self.assertFalse(status['ready'])
        self.assertIn('offline', status['error'])

    async def test_cancellation_and_timeout(self):
        from app import media
        self.mock.record = None
        with self.assertRaises(media.Superseded):
            await self.render(cancelled=lambda: bool(self.mock.posts))
        with self.assertRaisesRegex(TimeoutError, 'ComfyUI'):
            await self.render(timeout_s=.03)
        self.assertEqual(self.mock.cancelled, [('/queue', {'delete': ['job']}),
                                               ('/interrupt', {'prompt_id': 'job'})] * 2)
        self.assertFalse(self.out.exists())


async def worker_probe(root):
    from app import dialogue, director, engine, handoff, idle, lifecycle, native_worker, providers, server, timeline
    mock = ComfyMock(root)
    mock.record['outputs']['5']['videos'] = mock.record['outputs']['5'].pop('gifs')
    sana.OUTPUT = root
    director.ROOT = root
    server.RUN = root / 'runtime'
    server.RUN.mkdir()
    session = server.Session(director.PRESET, '')
    session.shot_record = director.load(session)
    session.directed_parts = [dict(text=text, shot=dialogue.continuation(session.shot_record['fields']))
                              for text in ('你好。', '再见。')]
    session.directed_parts[0]['shot'].update(sound='Wind.', entry_frames=90)
    session.texts.append((session.revision, 'test'))
    server.sessions[session.id] = session
    assert not lifecycle.LOCAL and not handoff.DWD and handoff.mode() == 'off'
    assert idle.api_idle_runner is None
    client = httpx.AsyncClient
    llm = AsyncMock()
    llm.get.return_value = httpx.Response(200, request=httpx.Request('GET', 'http://mock/models'))

    def mocked_client(**kwargs):
        return client(**dict(kwargs, transport=httpx.MockTransport(mock)))

    with (patch.object(httpx, 'AsyncClient', mocked_client), patch.object(providers, 'client', return_value=llm),
          patch.object(engine, 'launch') as launch, patch.object(lifecycle, 'stop_owned') as stop,
          patch.object(timeline, 'append'), patch.object(native_worker, 'record_diagnostics', AsyncMock()),
          patch.object(idle, 'tail', lambda src, dst: dst.write_bytes(b'preview'))):
        await lifecycle.ensure(session)
        async with (server.app.router.lifespan_context(server.app),
                    client(base_url='http://test', transport=httpx.ASGITransport(app=server.app)) as api):
            for route in ('/api/health', '/api/engine', '/api/engine/generation'):
                status = (await api.get(route)).raise_for_status().json()
                assert status['engine'] == 'sana25' and status['ready'], status
            initial = (await api.get('/api/director', params={'sid': session.id})).raise_for_status().json()
            assert not initial['continuous_idle']
            assert (await api.get(initial['preview'])).raise_for_status().headers['content-type'] == 'image/png'
            assert (await api.get('/api/assets')).json() == {}
            assert (await api.post('/api/engine/restart')).status_code == 409
            assert (await api.post(f'/api/sessions/{session.id}/idle/next', json={})).status_code == 204
        launch.assert_not_called()
        stop.assert_not_called()
        task = asyncio.create_task(native_worker.worker(session))
        try:
            async with asyncio.timeout(5):
                while session.texts or session.active_render:
                    await asyncio.sleep(.01)
                    if task.done():
                        await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        errors = [event for event in session.events if event['event'] == 'error']
        assert not errors, errors
        segments = [event for event in session.events if event['event'] == 'segment']
        assert len(segments) == len(mock.posts) == 2
        for segment in segments:
            assert (segment['frames'], segment['duration'], segment['native_frames']) == (120, 5, 120)
            assert segment['handoff'] == 'off' and not segment['decoded_frame_feedback_encodes']
            assert segment['continuity'] == 'text_to_video' and segment['audio'] == 'soundscape'
            assert (session.directory / Path(segment['url']).name).read_bytes() == b'clip'
        assert 'overall_soundscape: Wind.' in segments[0]['director_prompt']['prompt']
        assert not list(session.directory.glob('*.handoff'))
        for request in session.directory.glob('*.request.json'):
            assert not {'first_frame', 'refs', '_handoff', '_context'} & json.loads(request.read_bytes()).keys()


if __name__ == '__main__':
    if '--worker' in sys.argv:
        with workspace() as directory:
            asyncio.run(worker_probe(directory))
    else:
        unittest.main()
