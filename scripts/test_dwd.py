"""Offline mode isolation, continuation, cut and idle HTTP contract. No engine process."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx


class Profiles(unittest.TestCase):
    def test_fresh_processes(self):
        for enabled in ('0', '1'):
            with self.subTest(dwd=enabled):
                env = dict(os.environ, H3_DWD=enabled, H3_HANDOFF='latent', H3_SPLIT_HISTORY='1',
                           H3_PREFIX_REFRESH='pulse', H3_EARLY_TAIL='1', H3_HEAD_FRAMES='100',
                           H3_TELA_EXE='', H3_HANDOFF_TELA='', H3_DIT_QUANT='', H3_DWD_ADAPTER='')
                env.pop('H3_TELA_URL', None)
                subprocess.run([sys.executable, '-m', 'scripts.test_dwd', '--probe'],
                               cwd=Path(__file__).resolve().parents[1], env=env, check=True)


async def probe(root):
    from app import dialogue, director, engine, handoff, idle, latent, lifecycle, media, native_worker
    from app import pipeline, providers, refresh, server, timeline

    run = root / 'runtime'
    run.mkdir()
    engine.CONF = run / engine.CONF.name
    engine.activate(engine.load())
    assert server.TELA == engine.LOCAL_URL and lifecycle.LOCAL
    if os.environ['H3_DWD'] == '0':
        assert engine.PORT == 8766 and engine.CONF.name == 'engine.json'
        args = engine.args(engine.load())
        assert '--dwd-adapter' not in args and args[0].endswith('tela-live7-split.exe')
        assert 'euler' in args and '6/3' in args and ':fold' in args[args.index('--lora')+1]
        assert server.FRAMES == 100 and handoff.mode() == 'latent' and refresh.enabled()
        assert latent.request(['你好。', '再见。'], None)['window_overlap'] == 22
        return

    assert engine.PORT == 8767 and engine.CONF.name == 'engine-dwd.json'
    assert server.FRAMES == 124 and handoff.mode() == 'off' and not refresh.enabled()
    case = unittest.TestCase()
    with case.assertRaisesRegex(ValueError, 'H3_DWD_ADAPTER'):
        engine.args(engine.load())
    with patch.object(lifecycle, 'stop_owned') as stop, patch.object(engine, 'start') as start:
        with case.assertRaises(server.HTTPException) as exc:
            await server.engine_restart()
        assert exc.exception.status_code == 503 and 'H3_DWD_ADAPTER' in exc.exception.detail
        stop.assert_not_called()
        start.assert_not_called()
    adapter = root / 'pi adapter.safetensors'
    adapter.touch()
    os.environ['H3_DWD_ADAPTER'] = str(adapter)
    debug = dict(cfg=2, sampler='euler', steps=8, crf=23)
    cfg = engine.save(dict(steps=4, spark='off', debug=debug, anchor=dict(enabled=True), loras=[dict(path='turbo')],
                           video_decoder='fast8', vae_dec='int4'))
    assert cfg['video_decoder'] == 'standard' and cfg['vae_dec'] == 'int8'
    assert cfg['debug'] == {'crf': 23} and not cfg['anchor']['enabled'] and not cfg['loras']
    assert not (run / 'engine.json').exists()
    args = engine.args(cfg)
    assert '--video-vae-decode' not in args and 'vae-video-dec=int8' in args
    assert args.count('--lora') == 1 and 'dit=w4a8' in args and 'turbo' not in str(args)
    for k, v in dict(lora='none', steps='2', sampler='piflow', shift='12/3', cfg='1', spark='on',
                     dwd_adapter=str(adapter.resolve()), listen='127.0.0.1:8767').items():
        assert args[args.index('--'+k.replace('_','-'))+1] == v, k
    with case.assertRaisesRegex(ValueError, 'DWD'):
        latent.request(['你好。', '再见。'], None)
    server.RUN = run
    director.ROOT = root
    timeline.append = lambda *a: None
    s = server.Session(director.PRESET, '')
    with (patch.object(engine, 'pid_on_port', return_value=123),
          patch.object(engine, 'health', return_value={'ready': True}), patch.object(engine, 'launch') as launch):
        with case.assertRaisesRegex(RuntimeError, 'DWD'):
            await lifecycle.ensure(s)
        assert not lifecycle.ready
        launch.assert_not_called()
    s.debug = debug
    s.shot_record = director.load(s)
    s.directed_parts = [dict(text=t, shot=dialogue.continuation(s.shot_record['fields']))
                        for t in ('你好。', '我们继续。', '再见。')]
    s.directed_parts[-1]['shot']['reset'] = True
    s.texts.append((s.revision, 'test'))
    posts = []
    capable = False

    def reply(request):
        if request.url.path == '/health':
            return httpx.Response(200, json=dict(ready=True, dwd_single_pass=capable))
        if request.method == 'POST':
            assert request.url.path == '/v1/videos' and not any(k.startswith('x-h3-') for k in request.headers)
            posts.append(json.loads(request.content))
            return httpx.Response(202, json=dict(id='vid', status='completed'))
        assert request.url.path == '/v1/videos/vid/content' and not request.url.query
        return httpx.Response(200, content=b'clip')

    client = httpx.AsyncClient
    llm = AsyncMock()
    llm.get.return_value = httpx.Response(200, request=httpx.Request('GET', 'http://mock/models'))
    with (patch.object(httpx, 'AsyncClient', lambda **kw: client(transport=httpx.MockTransport(reply), **kw)),
          patch.object(providers, 'client', return_value=llm),
          patch.object(native_worker.guard, 'ensure', AsyncMock(return_value={})),
          patch.object(native_worker, 'record_diagnostics', AsyncMock()),
          patch.object(server, 'character', return_value=dict(director.CATALOG[s.cid], image=None)),
          patch.object(idle, 'tail', lambda src, dst: dst.write_bytes(b'png')),
          patch.object(pipeline, 'publish', AsyncMock(return_value=dict(audio_onset_s=0)))):
        head = latent.request(['你好。'], None)
        out = run / 'idle.mp4'
        health = await server.health()
        assert not health['tela']['ok'] and 'DWD' in health['tela']['error']
        with case.assertRaisesRegex(RuntimeError, 'DWD'):
            await media.render(server.TELA, head, out)
        capable = True
        health = await server.health()
        assert health['dwd'] and health['tela']['ok'] and health['continuity'] == 'single_pass'
        assert health['long_dialogue']['segment_frames'] == 124
        assert health['handoff'] == 'off' and 'latent_handoff' not in health and not health['reanchor']['split']
        for field in ('window_frames', 'canvas', '_handoff', 'lora'):
            with case.assertRaisesRegex(ValueError, 'DWD'):
                await media.render(server.TELA, dict(head, **{field: 'invalid'}), out)
        task = asyncio.create_task(native_worker.worker(s))
        try:
            async with asyncio.timeout(5):
                while s.texts or s.active_render:
                    await asyncio.sleep(.01)
                    if task.done():
                        await task
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        assert not [e for e in s.events if e['event'] == 'error'], s.events[-1]
        assert len(posts) == 3 and 'first_frame' not in posts[0]
        assert posts[1]['first_frame'] == 'data:image/png;base64,cG5n'
        assert 'first_frame' not in posts[2] and not posts[2].get('refs')
        segments = [e for e in s.events if e['event'] == 'segment']
        assert [e['decoded_frame_feedback_encodes'] for e in segments] == [0, 1, 0]
        assert all(e['frames'] == 124 and not e['video_vae_decode_passes_per_attempt']
                   and not e['prefetched'] for e in segments)
        assert not list(s.directory.glob('*.handoff'))
        record = director.load(s)
        _, _, payload = idle.idle_request(record, {}, director.tail(record), 'breathe', debug=debug)
        await media.render(server.TELA, payload, out)
    assert [p['audio'] for p in posts] == ['generate', 'generate', 'generate', 'none']
    for p in posts:
        assert p['frames'] == 124 and p['spark'] == 'on' and p['crf'] == 23
        assert p['steps'] == 2 and p['sampler'] == 'piflow' and p['cfg'] == 1 and p['shift'] == '12/3'
        assert p['dwd_adapter'] == 'startup' and str(adapter) not in str(p)
        assert not any(k.startswith(('window', '_')) or k in ('canvas', 'lora') for k in p)


if __name__ == '__main__':
    if '--probe' in sys.argv:
        with tempfile.TemporaryDirectory() as tmp:
            asyncio.run(probe(Path(tmp)))
    else:
        unittest.main()
