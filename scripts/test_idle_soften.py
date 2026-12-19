"""CPU-only replay. Copy sources to a temporary runtime, never call Tela."""
import asyncio
import csv
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import cv2
import numpy as np


ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / 'releases/director-20261213-live'
DATA = ROOT / 'research/drift2'
PATCH = ROOT / 'patches/idle-soften.patch'
ORIGINAL = 'bfdc712a90c7a4024a2d7594e33f9930fc4853d3ac978b852558650799e4ca43'


def setUpModule():
    global old, idle, guard
    tmp = TemporaryDirectory()
    unittest.addModuleCleanup(tmp.cleanup)
    root = Path(tmp.name)
    before, after = root / 'before_idle', root / 'after_idle'
    for folder in ('runtime', 'characters', 'app'):
        (before / folder).mkdir(parents=True)
    for src in [*(LIVE / 'app').glob('*.py'), LIVE / 'characters/idle-beats.json']:
        (before / src.relative_to(LIVE)).write_text(src.read_text('utf8'), 'utf8', newline='\n')
    apply = ['git', '-c', 'core.autocrlf=false', 'apply', '--no-index']
    if (before / 'app/idle_soften.py').exists():
        subprocess.run([*apply, '--reverse', PATCH], cwd=before, check=True)
    if hashlib.sha256((before / 'app/idle.py').read_bytes()).hexdigest() != ORIGINAL:
        raise ValueError('Unexpected pre-change idle.py')
    shutil.copytree(before, after)
    subprocess.run([*apply, PATCH], cwd=after, check=True)
    sys.path.insert(0, str(root))
    try:
        from before_idle.app import idle as old
        from after_idle.app import idle, idle_soften as guard
    finally:
        sys.path.remove(str(root))


def rows(name):
    with (DATA / name).open(encoding='utf8') as f:
        return list(csv.DictReader(f))


def history():
    paths = {r['id']: LIVE / 'runtime' / r['request'] for r in rows('chain.csv') if r['mode'] == 'RF'}
    for r in rows('guard.csv'):
        req = paths[r['id']]
        yield r, req, req.with_name(req.name.replace('.request.json', '.tail.png'))


class Replay(unittest.TestCase):
    def test_guard(self):
        hits, escalations, blocks = [], [], set()
        with TemporaryDirectory() as tmp:
            cache = {}
            for r, req, png in history():
                block, n = r['block'], int(r['n'])
                blocks.add(block)
                directory = Path(tmp) / 'h3idle' / req.parent.name
                directory.mkdir(parents=True, exist_ok=True)
                item = json.loads(req.with_name(req.name.replace('.request', '')).read_bytes())
                item['segment_index'] = 1000 - n  # Deliberately unrelated to adoption order.
                payload = json.loads(req.read_bytes())
                if n == 1:
                    baseline = guard.metrics(guard.gray(cv2.imread(str(png))))
                    prev = False
                    record = dict(version=item['version'], tail=payload['first_frame'])
                else:
                    self.assertEqual(item['parent'], last)
                    # Keep historical pixels, carry only the decision to the next edge.
                    payload.update(first_frame=str(chosen), refs=[str(chosen)])
                    if info['applied']:
                        item['idle_soften'] = info
                (directory / req.name).write_text(json.dumps(payload), 'utf8')
                tail = directory / png.name
                shutil.copyfile(png, tail)
                last = item['id']
                cache[last] = item
                chosen, info = guard.prepare(tail, item, record, payload, lambda k, cid: cache.get(k))
                self.assertEqual(info['depth'], n)
                self.assertEqual(info['baseline'], baseline)
                cur = info['current']
                self.assertAlmostEqual(cur['e100_pct'] - baseline['e100_pct'], float(r['dE100']), delta=.000002)
                self.assertAlmostEqual(100 * (cur['s_sigma'] / baseline['s_sigma'] - 1),
                                       float(r['S_C_pct']), delta=.001)
                self.assertEqual(int(info['over']), int(r['signal']))
                self.assertEqual(int(prev and info['over']), int(r['two']))
                prev = info['over']
                if info['applied']:
                    hits.append((block, n, n + 1))
                if info['would_escalate']:
                    escalations.append((block, n, info['would_escalate']))
        self.assertEqual((len(cache), len(blocks)), (66, 10))
        self.assertEqual(hits, [('e08-0002', 7, 8), ('e08-0004', 5, 6)])
        self.assertEqual(escalations, [('e08-0004', 6, 'wide_band'), ('e08-0004', 7, 'wide_band')])
        print('Replay 66/66, (block, trigger, input)', hits, 'escalations', escalations)

    def test_six_endpoints(self):
        sys.path.insert(0, str(DATA))
        try:
            import controls
        finally:
            sys.path.remove(str(DATA))
        values = []
        for r, _, png in history():
            if r['two'] != '1':
                continue
            src = cv2.imread(str(png))
            result = guard.soften(src)
            np.testing.assert_array_equal(result, controls.soften(src))
            delta = controls.compare(src, result)
            values.append([delta[k] for k in ('mae', 'peak', 'H_pct')])
            print(r['id'], np.round(values[-1], 5))
        self.assertEqual(len(values), 6)
        median = np.median(values, axis=0)
        print('Median MAE, peak, H%', median)
        for value, target, margin in zip(median, [.52, -6.11, -18.6], [.01, .01, .1]):
            self.assertAlmostEqual(value, target, delta=margin)

    def test_thresholds_and_zero_contrast(self):
        base = dict(s_sigma=1., e100_pct=4.)
        self.assertTrue(guard.over(base, dict(s_sigma=1.1, e100_pct=5.)))
        self.assertFalse(guard.over(base, dict(s_sigma=1.099, e100_pct=5.)))
        self.assertFalse(guard.over(base, dict(s_sigma=1.1, e100_pct=4.999)))
        flat = guard.metrics(np.zeros((20, 20), np.uint8))
        self.assertFalse(guard.over(flat, base))


def stripes(period):
    row = (np.arange(128) // period % 2 * 100 + 80).astype(np.uint8)
    return cv2.cvtColor(np.tile(row, (128, 1)), cv2.COLOR_GRAY2BGR)


class Requests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        env = patch.dict(os.environ, H3_IDLE_SOFTEN='1')
        env.start()
        self.addCleanup(env.stop)
        self.actor = dict(id='lan', prompt_name='Lan', prompt_identity='an adult performer')
        self.record = dict(version=3, fields={}, preset=self.actor['id'], tail='shot.png')
        self.session = SimpleNamespace(cid=self.actor['id'], revision=1, closed=False, id='test')
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.directory = self.root / 'runtime/h3idle' / self.actor['id']
        self.directory.mkdir(parents=True)
        self.original = self.root / 'runtime/shot.png'
        cv2.imwrite(str(self.original), stripes(32))
        self.events = []
        self.plates = []
        self.frame = stripes(32)
        self.cancel = False
        for app in (old, idle):
            self.stub(app, 'ROOT', self.root)
            self.stub(app, 'CACHE', self.directory.parent)
            self.stub(app.director, 'ROOT', self.root)
            self.stub(app.director, 'load', lambda: self.record)
            self.stub(app, 'log', lambda event, **kw: self.events.append((event, kw)))
            self.stub(app.media, 'command', AsyncMock(return_value=b'0'))
            self.stub(app.guard, 'ensure', AsyncMock())
            self.stub(app.media, 'render', self.render)
            self.stub(app.media, 'publish_video', self.publish)
            self.stub(app, 'tail', lambda _, path: cv2.imwrite(str(path), self.frame))
            app.install(SimpleNamespace(post=lambda _: lambda f: f), None, lambda _: self.actor,
                        {}, asyncio.Lock(), 'mock://no-network')
        from before_idle.app import timeline as t1
        from after_idle.app import timeline as t2
        for timeline in (t1, t2):
            self.stub(timeline, 'emit', Mock())
        client = Mock()
        client.return_value.__aenter__ = AsyncMock(return_value=SimpleNamespace(
            get=AsyncMock(return_value=SimpleNamespace(json=lambda: dict(ready=True)))))
        client.return_value.__aexit__ = AsyncMock(return_value=False)
        self.stub(idle.httpx, 'AsyncClient', client)

    def stub(self, target, name, value):
        p = patch.object(target, name, value)
        p.start()
        self.addCleanup(p.stop)

    async def render(self, *args, **kwargs):
        if self.cancel:
            raise idle.media.Superseded()
        return dict(health_before={}, health_after={})

    def publish(self, raw, dest, plate):
        self.plates.append(plate)
        dest.touch()

    async def step(self, parent, app=None):
        return await (app or idle).api_idle_runner(self.session, dict(parent=parent, beat='breathe'))

    def decision(self):
        return next(data for name, data in reversed(self.events) if name == 'idle_soften')

    async def ready(self):
        item = await self.step('speech:1')
        self.frame = stripes(8)
        for _ in range(2):
            item = await self.step(item['id'])
        return item['id']

    async def test_disabled_bytes_and_key(self):
        parent = await self.ready()
        with patch.object(guard, 'prepare', side_effect=AssertionError('guard called while off')):
            for fields in ({}, {'active_action': 'Walk slowly.'}, {'outfit': 'Blue coat.'}):
                self.record['fields'] = fields
                ref = await self.step(parent, old)
                req = self.directory / (ref['id'] + '.request.json')
                original = req.read_bytes()
                for switch in (None, '0'):
                    if switch is None:
                        os.environ.pop('H3_IDLE_SOFTEN', None)
                    else:
                        os.environ['H3_IDLE_SOFTEN'] = switch
                    # Force request construction and serialization, not a cache hit.
                    (self.directory / (ref['id'] + '.json')).unlink()
                    req.unlink()
                    item = await self.step(parent)
                    self.assertEqual(item['id'], ref['id'])
                    self.assertEqual(req.read_bytes(), original)
                    self.assertNotIn('idle_soften', item)
                print('Off JSON', len(original), hashlib.sha256(original).hexdigest())
        self.assertFalse(list(self.directory.glob('soften-*.png')))

    async def test_cancellation_branches_cooldown_and_cap(self):
        parent = await self.ready()
        original = self.directory / (parent + '.tail.png')
        raw = original.read_bytes()
        self.cancel = True
        self.assertEqual((await self.step(parent)).status_code, 204)
        self.cancel = False
        self.assertTrue(self.decision()['triggered'])
        with patch.object(guard, 'VERSION', 'test'):
            unused = await self.step(parent)
        with patch.object(guard, 'GAIN', .20):
            other = await self.step(parent)
        item = await self.step(parent)
        self.assertEqual(len({it['id'] for it in (unused, other, item)}), 3)
        self.assertEqual(item['parent'], parent)
        self.assertEqual(self.plates[-1], original)
        self.assertEqual(original.read_bytes(), raw)
        info = item['idle_soften']
        self.assertEqual(info['rounds'], 0)
        derived = self.directory / info['file']
        self.assertIn(hashlib.sha256(raw).hexdigest(), derived.name)
        self.assertEqual(json.loads((self.directory / (item['id'] + '.json')).read_bytes())['idle_soften'], info)
        payload = json.loads((self.directory / (item['id'] + '.request.json')).read_bytes())
        self.assertEqual(payload['refs'], [str(derived)])
        self.assertEqual(payload['first_frame'], str(derived))
        np.testing.assert_array_equal(cv2.imread(str(derived)), guard.soften(self.frame))
        self.assertEqual((await self.step(parent))['id'], item['id'])
        self.assertEqual(self.events[-1][0], 'idle_cache_hit')
        for cool, trigger in [(2, False), (1, False), (0, False), (0, True),
                              (2, False), (1, False), (0, False), (0, False)]:
            item = await self.step(item['id'])
            decision = self.decision()
            self.assertEqual((decision['cooldown'], decision['triggered']), (cool, trigger))
        self.assertEqual(decision['would_escalate'], 'two_rounds')
        self.assertEqual(decision['rounds'], 2)

    async def test_description_and_version_reset(self):
        parent = await self.ready()
        self.record['tail'] = 'other-shot.png'
        await self.step(parent)
        self.assertEqual(self.decision()['depth'], 0)
        self.record['tail'] = 'shot.png'
        self.record['fields']['outfit'] = 'New coat.'
        changed = await self.step(parent)
        self.assertEqual(self.decision()['depth'], 0)
        await self.step(changed['id'])
        self.assertEqual(self.decision()['baseline_id'], changed['id'])
        self.record['version'] += 1
        self.assertEqual((await self.step(parent)).status_code, 204)
        cut = await self.step('speech:2')
        await self.step(cut['id'])
        self.assertEqual(self.decision()['baseline_id'], cut['id'])


if __name__ == '__main__':
    unittest.main()
