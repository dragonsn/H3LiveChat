"""CPU replay of camera decisions, native idle conditioning and cache adoption."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
import httpx
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, os.getenv('H3_TEST_RELEASE', str(ROOT)))
from app import conversation, director, engine, handoff, idle, latent, lifecycle, media, refresh, server, timeline

CLOSE = 'Extreme frontal close-up, eyes and nose bridge filling the frame.'
WIDE = 'Wide full-body view, head to feet.'
POSE = 'Standing upright on the carved wooden desk, tiny and composed.'
FIELDS = dict(scene='A study with a wooden desk.', pose=POSE, outfit='Blue dress.',
              time_of_day='Nighttime', ambient_light='Soft moonlight.')
GUEST = director.guest_profile(dict(name='Lin', identity='A tiny woman', persona='Guide',
                                    visual='Dark eyes, long hair and a slender miniature build.'))


def decode(message, fields, view, **kw):
    edits = [dict(field='framing', value=view), dict(field='scene', value=FIELDS['scene'])]
    item = dict(reply='好。', action_mode='keep', action_name='', action='', reset=False,
                camera='The camera moves.', changes=edits, conflicts_active=False) | kw
    return conversation.decode(dict(shots=[item]), fields, message=message)[0]['shot']


class Direction(unittest.TestCase):
    def test_size_is_not_a_zoom(self):
        for view in (None, WIDE, CLOSE):
            before = dict(FIELDS)
            if view:
                before['framing'] = view
            recast = director.recast_fields(before, GUEST)
            for message in ('又变成了一个小。', '换上蓝裙子', '天黑了。', 'Move into the study.'):
                result = decode(message, recast, CLOSE)
                self.assertEqual(result['fields']['camera'].get('target'), view)
                self.assertFalse(director.lens.directed(result))
                self.assertNotIn('framing', result['edits'])
        for mention in ('不要特写', '解释一下什么是相机拉远', "Don't zoom in"):
            self.assertFalse(director.lens.directed(decode(mention, FIELDS, CLOSE)))
        for source in ('拉近', '变成了一个小'):
            item = decode('又变成了一个小。', FIELDS, CLOSE, camera_source=source)
            self.assertNotIn('framing', item['fields'])

    def test_refresh_does_not_reuse_an_old_crop(self):
        close = dict(FIELDS, framing=CLOSE)
        key = refresh.scope('actor', close)
        self.assertNotEqual(key, refresh.scope('actor', dict(FIELDS, framing=WIDE)))
        with patch.object(refresh, 'CHAT_CAMERA_VERSION', 0):
            self.assertNotEqual(key, refresh.scope('actor', close))

    def test_cue_and_cut(self):
        for cue in ('近一点', '特写', '拉近', 'zoom in', 'close-up'):
            shot = decode('在书房里，' + cue, dict(FIELDS, scene='Garden.'), CLOSE)
            self.assertEqual(shot['fields']['camera']['target'], CLOSE)
            moving = latent.request(['好。'], 'parent.png', directions=[shot], continuing=True)['prompt']
            self.assertIn(CLOSE, moving)
            self.assertNotIn(director.HOLD_VIEW, moving)
            self.assertNotIn('desk', moving)
        self.assertTrue(decode('もっと寄って', FIELDS, CLOSE, camera_source='寄って')['fields']['camera']['path'])
        cut = dict(fields=shot['fields'], changed=False)
        text = latent.request(['好。'], None, character=GUEST, directions=[cut])['prompt']
        self.assertIn(CLOSE, text)
        self.assertIn('Dark eyes', text)
        self.assertIn('Nighttime', text)
        self.assertIn('Blue dress.', text)
        for cue in ('desk', 'build', 'first frame', director.HOLD_VIEW):
            self.assertNotIn(cue, text)
        for cue in ('全身', '拉远', 'zoom out', '不要特写，拉远'):
            back = decode('回书房，' + cue, shot['fields'], WIDE)
            prompt = latent.request(['好。'], None, directions=[back])['prompt']
            self.assertIn(WIDE, prompt)
            self.assertIn(POSE, prompt)
            self.assertNotIn(CLOSE, prompt)

    def test_legacy_narrow_crop_persists_through_motion(self):
        for view in (CLOSE, 'Tight close up.', 'ECU', 'Face fills the frame.'):
            fields = dict(FIELDS, framing=view, active_action='Walk across the room. Blink slowly.')
            record = dict(fields=fields, tail='reply.png')
            shot = dict(fields=fields, action='Jump off the desk.')
            for prompt in (latent.request(['好。'], 'reply.png', directions=[shot], continuing=True)['prompt'],
                           idle.idle_request(record, GUEST, 'reply.png', None)[2]['prompt']):
                self.assertIn('Blink slowly', prompt)
                self.assertEqual(prompt.count('locked-off ' + view), 1)
                self.assertIn('Head and shoulders follow the movement.', prompt)
                for cue in (director.FULL_VIEW, director.HOLD_VIEW, 'Walk across', 'Jump off'):
                    self.assertNotIn(cue, prompt)
            self.assertEqual(fields['pose'], POSE)
            self.assertIn('Walk', fields['active_action'])


def tensor(n):
    # Fixed spatial pattern with a different marker per parent. A rewind to
    # speech passes a crop-only assertion but fails the full prefix comparison.
    grid = np.zeros((24, 7, 40, 24), '<f4')
    grid[:, :, 7:33, 5:19] = 1
    grid[0, -1, 20, 12] = n
    header = json.dumps(dict(video=dict(dtype='F32', shape=grid.shape, data_offsets=[0, grid.nbytes]))).encode()
    return len(header).to_bytes(8, 'little') + header + grid.tobytes()


class Chain(unittest.IsolatedAsyncioTestCase):
    async def test_recast_through_prepare(self):
        s = SimpleNamespace(revision=1, cid=director.PRESET, closed=False, history=[], history_version=1,
                            prompt='', language='zh')
        record = dict(version=1, preset=s.cid, fields=dict(FIELDS, framing=WIDE), tail='old.png')
        data = dict(role=dict(target='guest', name='Lin', identity='A tiny woman',
                              persona='Guide', visual='Long hair and dark eyes.'),
                    world=dict(op='keep'), language=conversation.language.current(s) | dict(
                        switch_language=False, switch_only=False),
                    shots=[dict(reply='好。', camera='The camera pushes in.', changes=[
                        dict(field='framing', value=CLOSE), dict(field='pose', value=POSE)])])
        for cue, expected in (('', WIDE), ('镜头近一点', CLOSE)):
            data['shots'][0]['camera_source'] = cue
            call = AsyncMock(return_value=(json.dumps(data), {}))
            with patch.object(director, 'load', return_value=record), patch.object(conversation, 'call', call):
                result = await conversation.prepare(s, '又变成了一个小。' + cue, 'unused', None)
            self.assertIsNone(result['record']['tail'])
            self.assertTrue(result['record']['preset'].startswith('guest-'))
            shot = result['parts'][0]['shot']
            self.assertEqual(shot['fields']['camera']['target'], expected)
            self.assertEqual(director.lens.directed(shot), bool(cue))

    async def test_four_idle_windows(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        run = root/'runtime'
        cache = run/'einstein-idle'
        cache.mkdir(parents=True)
        self.enterContext(patch.dict(os.environ, H3_HANDOFF='latent', H3_POSTPROCESS='0',
                                     H3_SPLIT_HISTORY='1', H3_PREFIX_REFRESH='pulse'))
        for module, key, value in (
                (server, 'RUN', run), (server, 'sessions', {}), (idle, 'ROOT', root),
                (idle, 'CACHE', cache), (director, 'ROOT', root), (engine, 'resolution', (384, 640)),
                (handoff, '__file__', str(root/'app/handoff.py')), (engine, 'CONF', run/'engine.json'),
                (idle.guard, 'ensure', AsyncMock()), (idle, 'nvml_sample', AsyncMock(return_value=0)),
                (lifecycle, 'ensure', AsyncMock()), (timeline, 'emit', lambda *a, **kw: None),
                (idle, 'log', lambda *a, **kw: None)):
            self.enterContext(patch.object(module, key, value))
        s = server.Session(GUEST['id'], '')
        server.sessions[s.id] = s
        first = s.directory/'1258.tail.png'
        first.write_bytes(b'png')
        handoff.save(first, 'latent', None, dict(tail_bytes=tensor(0)), engine.size())
        record = director.commit(s, 0, s.cid, dict(FIELDS, framing=CLOSE), first, GUEST)
        app = FastAPI()
        for key in ('api_idle_runner', 'render_ahead'):
            self.addCleanup(setattr, idle, key, getattr(idle, key))
        idle.install(app, server.get_session, server.character, server.sessions, asyncio.Lock(), 'http://mock')
        real = httpx.AsyncClient
        client = await self.enterAsyncContext(real(transport=httpx.ASGITransport(app=app), base_url='http://test'))
        transport = httpx.MockTransport(lambda req: httpx.Response(200, json={'ready': True}))
        self.enterContext(patch.object(httpx, 'AsyncClient', lambda **kw: real(transport=transport)))
        prompts = []

        async def render(url, p, out, **kw):
            wire = p.copy()
            handoff.prepare(wire, binary=True)
            raw = wire['canvas']
            offset = 8 + int.from_bytes(raw[:8], 'little')
            length = json.loads(raw[8:offset])['video']['data_offsets'][1]
            prefix = np.frombuffer(raw[offset:offset+length], '<f4').reshape(24, -1, 40, 24)[:, :7]
            np.testing.assert_array_equal(prefix, handoff.read_tail(tensor(len(prompts)), engine.size()))
            prompts.append(p['prompt'])
            return dict(job={'id': str(len(prompts))}, tail_bytes=tensor(len(prompts)),
                        health_before={}, health_after={})

        def save(src, dst, **kw):
            dst.write_bytes(b'fixture')
            return {}

        self.enterContext(patch.object(media, 'render', render))
        self.enterContext(patch.object(media, 'publish_video', save))
        self.enterContext(patch.object(idle, 'tail', save))

        async def fetch(parent, cached=False):
            return await client.post(f'/api/sessions/{s.id}/idle/next',
                                     json=dict(parent=parent, version=1, continuous=True, cache_only=cached))

        parent = 'speech:1258'
        for i in range(4):
            response = await fetch(parent)
            self.assertEqual(response.status_code, 200)
            item = response.json()
            self.assertEqual(item['parent'], parent)
            self.assertEqual(item['frames'], 85 if i else 68)
            self.assertEqual((await fetch(parent, True)).json()['id'], item['id'])
            self.assertEqual(len(prompts), i+1)
            parent = item['id']
        self.assertEqual(len(set(prompts)), 1)
        self.assertNotIn(director.HOLD_VIEW, prompts[0])
        self.assertIn('locked-off ' + CLOSE, prompts[0])
        self.assertNotIn('desk', prompts[0])
        path = cache/s.cid/parent
        old = dict(record, fields=dict(record['fields'], camera=director.lens.direct(record['fields']['camera'], WIDE)))
        self.assertIsNone(idle.published_child(s, old, item['parent']))
        request = path.with_suffix('.request.json')
        data = json.loads(request.read_bytes())
        for changed in (dict(prompt='Stale'), dict(_digest='old'), dict(_context='1258')):
            request.write_text(json.dumps(data | changed))
            self.assertEqual((await fetch(item['parent'], True)).status_code, 204)
        request.write_text(json.dumps(data))
        meta = path.with_suffix('.json')
        entry = json.loads(meta.read_bytes())
        del entry['idle_policy']
        meta.write_text(json.dumps(entry))
        self.assertIsNone(idle.cached(parent, s.cid))
        self.assertEqual((await fetch(item['parent'], True)).status_code, 204)
        self.assertEqual((await fetch(parent)).status_code, 204)
        self.assertEqual((await fetch('speech:1257')).status_code, 204)
        self.assertEqual(len(prompts), 4)


if __name__ == '__main__':
    unittest.main()
