"""Isolated production routes. No GPU, real session, state or ASGI startup."""
import asyncio
import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

default_release = Path(__file__).resolve().parents[1]/'releases'/'latent-20261214-live'
sys.path.insert(0, os.environ.get('H3_TEST_RELEASE', str(default_release)))
from app import server


def request(**headers):
    return Request(dict(type='http', method='GET', path='/', headers=[
        (k.lower().replace('_', '-').encode(), v.encode()) for k, v in headers.items()
    ]), receive=asyncio.Queue().get)


class Fragments(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(os.environ.get('H3_TEST_MEDIA'), 'requires 0533-0571 fixture')
    def test_remux_resume_originals(self):
        folder = Path(os.environ['H3_TEST_MEDIA'])
        for seq in range(533,572):
            with self.subTest(sequence=seq):
                path = folder/f'{seq:04d}.mp4'
                first = server.media.fragment_mp4(path, True)
                tag = server.fragment_response(first, request(), '').headers['etag']
                # The resume endpoint reconstructs the fMP4, not the source MP4.
                second = server.media.fragment_mp4(path, True)
                part = server.fragment_response(
                    second, request(range='bytes=61440-', if_range=tag), '')
                self.assertEqual(part.status_code, 206)
                self.assertEqual(part.headers['etag'],tag)
                self.assertEqual(first[:61440]+part.body,first)

    async def test_relay_is_scoped_and_preserves_ranges(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(server.sessions, {}, clear=True):
            raw = bytes(range(256))*96
            (Path(tmp)/'0001.mp4').write_bytes(raw)
            server.sessions['local'] = SimpleNamespace(
                sequence=1, revision=3, closed=False, directory=Path(tmp),
                events=[dict(event='segment',revision=3,sequence=1)])

            async def fetch(port='8444', proto='https', query=b'pace=1', **headers):
                req = request(host='fixture:'+port, x_forwarded_proto=proto, **headers)
                req.scope['query_string'] = query
                return await server.early_segment('local', 1, 3, req, True, True)

            with patch.object(server.media, 'fragment_mp4', return_value=raw):
                for opts in (dict(port='8870'),dict(proto='http'),dict(query=b'')):
                    full = await fetch(**opts)
                    self.assertEqual(full.body, raw)
                tag = full.headers['etag']
                part = await fetch(range='bytes=1024-', if_range=tag)
                self.assertEqual(part.status_code, 206)
                self.assertEqual(part.headers['etag'], tag)
                self.assertEqual(int(part.headers['content-length']), len(raw)-1024)
                self.assertEqual(part.headers['content-range'], 'bytes 1024-24575/24576')
                chunks = [chunk async for chunk in part.body_iterator]
                self.assertLessEqual(max(map(len,chunks)), 5000)
                self.assertEqual(b''.join(chunks),raw[1024:])
                self.assertEqual((await fetch(range='bytes=25000-')).status_code,416)

    def test_resume(self):
        raw = bytes(range(256))*1400
        send = lambda **kw: server.fragment_response(raw, request(**kw), 'publish;dur=0')
        full = send()
        self.assertEqual(full.status_code, 200)
        self.assertEqual(full.headers['accept-ranges'], 'bytes')
        self.assertEqual(full.headers['cache-control'], 'private, max-age=3600')
        tag = full.headers['etag']
        self.assertEqual(tag, '"'+hashlib.sha256(raw).hexdigest()+'"')
        for lo in (0, 1, 61440, len(raw)-1):
            part = send(range=f'bytes={lo}-', if_range=tag)
            self.assertEqual(part.status_code, 206)
            self.assertEqual(part.headers['content-range'], f'bytes {lo}-{len(raw)-1}/{len(raw)}')
            self.assertEqual(raw[:lo]+part.body, raw)
        self.assertEqual(send(range='bytes=0-1').body, raw[:2])
        self.assertEqual(send(range='bytes=-15').body, raw[-15:])
        self.assertEqual(send(range='bytes=25-41').body, raw[25:42])
        for wrong in ('"different"', 'W/'+tag):
            self.assertEqual(send(range='bytes=61440-', if_range=wrong).body, raw)
        for invalid in ('bytes=-0', 'bytes=99-98', 'bytes=358400-'):
            self.assertEqual(send(range=invalid).status_code, 416)
        for ignored in ('items=1-2','bytes=0-1,2-5','bytes=-','bytes='+'9'*5000+'-'):
            self.assertEqual(send(range=ignored).status_code, 200)

    async def test_publication_fence_and_revision(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(server.sessions, {}, clear=True):
            s = server.sessions['local'] = SimpleNamespace(sequence=1, revision=3, closed=False,
                                                          directory=Path(tmp), events=[])
            async def fetch():
                return await server.early_segment('local', 1, 3, request())
            work = asyncio.create_task(fetch())
            path = s.directory/'0001.mp4'
            temp = path.with_suffix('.part')
            temp.write_bytes(b'complete')
            s.events.append(dict(event='segment', revision=2, sequence=1))
            await asyncio.sleep(.03)
            self.assertFalse(work.done())
            temp.replace(path)
            await asyncio.sleep(.03)
            self.assertFalse(work.done())
            s.events.append(dict(event='segment', revision=3, sequence=1))
            r = await asyncio.wait_for(work, 1)
            self.assertEqual(Path(r.path).read_bytes(), b'complete')
            self.assertIn('publish;dur=', r.headers['server-timing'])
            s.events.clear()
            s.revision = 4
            with self.assertRaises(HTTPException) as ex:
                await fetch()
            self.assertEqual(ex.exception.status_code, 409)


if __name__ == '__main__':
    unittest.main()
