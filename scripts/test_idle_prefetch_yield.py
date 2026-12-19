"""Exercise unmodified Web cancellation and publication in a temporary release.

Tela's HTTP transport returns archived raw video and latent data for two jobs.
A third job stays in progress until the Web requests DELETE. No GPU or live HTTP.
"""
import asyncio
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from urllib.parse import urlsplit

from fastapi import FastAPI
import httpx
from playwright.async_api import async_playwright

from accept_idle_prefetch import BASE, CID, MEDIA, SID, Replay


class WebReplay(Replay):
    def __init__(self, mode, root):
        super().__init__(54, mode)
        self.root = root
        self.published = []
        self.deleted = []
        self.jobs = 0
        self.started = asyncio.Event()
        self.finished = asyncio.Event()

    async def tela(self, request):
        path = request.url.path
        assert request.url.host == 'tela.test'
        if path == '/health':
            return httpx.Response(200, json={'ready': True, 'vram_free_mb': 8192})
        if path == '/v1/videos':
            wire = json.loads(request.content)
            assert wire['frames'] == 141 and wire['audio'] == 'none' and wire['canvas']
            assert wire['steps'] == 4 and wire['size'] == '320x512'
            self.jobs += 1
            if self.jobs == 3:
                self.playing = await self.page.evaluate('h3.player.lastEndpoint')
                self.started.set()
            return httpx.Response(200, json=dict(id=str(self.jobs), status='in_progress'))
        if request.method == 'DELETE':
            self.delete_ms = round((time.perf_counter()-self.interrupted_at)*1000, 1)
            self.deleted.append(path)
            return httpx.Response(200)
        if path.endswith('/content'):
            key = self.ids[self.jobs-1]
            src = (BASE / f'handoff-cache/h3idle/{CID}/{key}.tail.safetensors'
                   if request.url.query else MEDIA / f'{key}.raw.mp4')
            return httpx.Response(200, content=src.read_bytes())
        return httpx.Response(200, json=dict(id=str(self.jobs),
                              status='completed' if self.jobs < 3 else 'in_progress'))

    async def route(self, route):
        req = route.request
        path = urlsplit(req.url).path
        if '/idle/' in path:
            if req.post_data_json.get('interrupt'):
                self.interrupted_at = time.perf_counter()
            response = await self.client.post(path, json=req.post_data_json)
            if path.endswith('/next'):
                if response.status_code == 200:
                    self.published.append(response.json())
                elif self.deleted:
                    self.finished.set()
            return await route.fulfill(status=response.status_code, body=response.content,
                                       content_type='application/json')
        if path.startswith('/media/h3idle/'):
            return await route.fulfill(path=self.root / 'runtime/h3idle' / CID / Path(path).name)
        await super().route(route)

    async def check(self, browser):
        from app import idle, media, timeline
        session = SimpleNamespace(id=SID, cid=CID, revision=2, closed=False, pending={},
                                  active_render=False, texts=[], reply_task=None)
        api = FastAPI()
        idle.install(api, lambda sid: session, lambda cid: {'id': cid}, {SID: session},
                     asyncio.Lock(), 'http://tela.test')
        client = httpx.AsyncClient
        transport = httpx.MockTransport(self.tela)
        async with client(transport=httpx.ASGITransport(app=api), base_url='http://web.test') as self.client:
            with (patch.object(idle.guard, 'ensure', AsyncMock()),
                  patch.object(media, 'command', AsyncMock(return_value=b'0')),
                  patch.object(httpx, 'AsyncClient', lambda **kw: client(transport=transport, **kw))):
                await self.open(browser)
                p = self.page
                try:
                    await asyncio.wait_for(self.started.wait(), 18)
                    second = self.published[1]
                    assert self.playing == self.published[0 if self.mode == 'on' else 1]['id']
                    await p.wait_for_function('id=>h3.player.lastEndpoint===id', arg=second['id'], timeout=8000)
                    await p.locator('#input').fill('test')
                    await asyncio.wait_for(self.finished.wait(), 3)
                    assert self.deleted == ['/v1/videos/3'] and self.jobs == 3
                    assert len(self.published) == 2 and second['parent'] == self.published[0]['id']
                    assert not self.errors
                finally:
                    await p.close()
                    timeline.flush()
        records = [json.loads(line) for line in (idle.CACHE / 'events.jsonl').read_text('utf8').splitlines()]
        events = [row['event'] for row in records]
        idx = events.index('idle_yield_requested')
        assert records[idx]['render_active'] and 'idle_yielded' in events[idx:]
        assert events.count('idle_render_done') == 2 and 'idle_render_done' not in events[idx:]
        print(self.mode, 'PASS', events, 'DELETE', self.deleted, 'activity to DELETE ms', self.delete_ms)


async def main():
    # Each mode runs in its own Python process with its own Web globals and cache.
    mode = sys.argv[1]
    assert mode in ('before', 'off', 'on')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        shutil.copytree(BASE / 'app', root / 'app', ignore=shutil.ignore_patterns('__pycache__'))
        for name in (f'runtime/{SID}/0002.tail.png', f'runtime/{SID}/0002.tail.handoff',
                     f'handoff-cache/{SID}/0002.tail.safetensors'):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(BASE / name, root / name)
        (root / 'state').mkdir()
        (root / 'state/selftest.json').write_text(json.dumps(dict(
            version=54, preset=CID, fields={'identity': 'Test'}, tail=f'{SID}/0002.tail.png')), 'utf8')
        # Match Start-Web.ps1 and the recorded requests, in this process only.
        # The archived latent arrays are encoded for this explicit fixture size.
        os.environ.update(H3_WIDTH='320', H3_HEIGHT='512', H3_SELFTEST='1', H3_PIPELINE_TIMELINE=str(root / 'timeline.jsonl'),
                          H3_SUBTITLE_REPAIR='0', H3_CONTINUATION_STEPS='4', H3_HANDOFF='latent')
        sys.path.insert(0, tmp)
        async with async_playwright() as p:
            browser = await p.chromium.launch(channel='chrome', headless=True, args=[
                '--mute-audio', '--autoplay-policy=no-user-gesture-required'])
            await WebReplay(mode, root).check(browser)
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
