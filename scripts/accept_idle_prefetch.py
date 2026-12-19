"""Isolated Chrome replay. All browser requests are intercepted, no live Web or GPU."""
import argparse
import asyncio
import csv
import json
import math
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'releases/latent-20261214-live'
CANDIDATE = ROOT / 'releases/idle-prefetch'
SID = 'e368971f49d8'
CID = 'einstein'
MEDIA = BASE / 'runtime/h3idle' / CID
INIT = """
window.EventSource=class {
  static OPEN=1;
  constructor(){window.stream=this;this.readyState=1;setTimeout(()=>this.onopen(),0)}
  close(){this.readyState=2}
};
window.sendEvent=d=>stream.onmessage({data:JSON.stringify(d),lastEventId:'1'});
window.activeBlobs=new Set();
const create=URL.createObjectURL.bind(URL),revoke=URL.revokeObjectURL.bind(URL);
URL.createObjectURL=b=>{const url=create(b);activeBlobs.add(url);return url};
URL.revokeObjectURL=u=>{activeBlobs.delete(u);revoke(u)};
window.aborts=[];
const originalFetch=window.fetch.bind(window);
window.fetch=(url,opts)=>{
  opts?.signal?.addEventListener('abort',()=>aborts.push(String(url)));
  return originalFetch(url,opts);
};
"""


def percentile(values, p):
    s = sorted(values)
    pos = (len(s) - 1) * p
    return round(s[int(pos)] + (pos % 1) * (s[math.ceil(pos)] - s[int(pos)]), 1)


class Replay:
    def __init__(self, version, mode, fast=False):
        with (ROOT / 'research/drift6/pairs.csv').open(encoding='utf8') as f:
            rows = [r for r in csv.DictReader(f) if int(r['version']) == version and r['player_gap']]
        self.version = version
        self.mode = mode
        self.fast = fast
        self.static = (BASE if mode == 'before' else CANDIDATE) / 'static'
        self.ids = [rows[0]['src']] + [r['dst'] for r in rows]
        self.items = [json.loads((MEDIA / f'{key}.json').read_text('utf8')) for key in self.ids]
        self.by_parent = {item['parent']: item for item in self.items}
        self.delays = {r['dst']: (float(r['play_candidate']) + float(r['next_render']),
                                  float(r['done_wait'])) for r in rows}
        self.delays[self.ids[0]] = (self.items[0]['render_s'], 1.5)
        self.sequence = int(self.items[0]['parent'].split(':')[1])
        self.epoch = 0
        self.requests, self.downloads, self.errors, self.interrupts = [], [], [], []
        self.deferred = 0
        self.active = self.yielded = self.late = 0
        self.blocked = asyncio.Event()
        self.override = None

    async def route(self, route):
        req = route.request
        path = urlsplit(req.url).path
        body = req.post_data_json if req.post_data else {}
        if path == '/':
            return await route.fulfill(path=self.static / 'index.html')
        if path.startswith('/static/'):
            return await route.fulfill(path=self.static / Path(path).name)
        if path == '/api/characters':
            return await route.fulfill(json=[dict(id=c, name=c) for c in (CID, 'other')])
        if path == '/api/assets':
            return await route.fulfill(json={f'{c}/breathe': dict(kind='breathe', character=c,
                                             url=f'/loop/{c}.mp4') for c in (CID, 'other')})
        if path.startswith('/loop/'):
            return await route.fulfill(path=self.static / 'media-unlock.mp4')
        if path == '/api/sessions':
            return await route.fulfill(json=dict(id=SID, revision=self.sequence))
        if path == f'/api/sessions/{SID}':
            return await route.fulfill(json=dict(revision=self.sequence, drained=True, pending=0))
        if path.endswith('/idle/activity') and body.get('interrupt'):
            self.interrupts.append(body)
            self.epoch += 1
            self.blocked.set()
        if path.endswith('/settings') or path.endswith('/messages'):
            return await route.fulfill(json=dict(revision=self.sequence + 1))
        if path.endswith('/idle/next'):
            if self.interrupts:  # server idle_hold_until after input
                self.deferred += 1
                return await route.fulfill(status=204)
            self.requests.append(body['parent'])
            if self.override:
                return await self.override(route, body)
            item = self.by_parent.get(body['parent'])
            delay = self.delays[item['id']][0] if item else 5
            # Replay a cancellable server timer independent of request disconnection.
            epoch = self.epoch
            self.active += 1
            try:
                await asyncio.wait_for(self.blocked.wait(), 0.02 if self.fast and item else delay)
            except TimeoutError:
                pass
            finally:
                self.active -= 1
            if epoch != self.epoch:
                self.yielded += 1
                return await route.fulfill(status=204)
            if self.interrupts:
                self.late += 1
            if not item:
                return await route.fulfill(status=204)
            return await route.fulfill(json=item)
        if path.startswith('/media/h3idle/'):
            key = Path(path).stem
            self.downloads.append(key)
            await asyncio.sleep(0.1 if self.fast else self.delays[key][1])
            return await route.fulfill(path=MEDIA / f'{key}.mp4')
        if path == '/dialogue.mp4':
            return await route.fulfill(path=BASE / f'runtime/{SID}/{self.sequence:04}.mp4')
        return await route.fulfill(json={})

    async def open(self, browser):
        self.page = page = await browser.new_page()
        page.on('pageerror', lambda e: self.errors.append(str(e)))
        await page.add_init_script(INIT)
        await page.route('**/*', self.route)
        await page.goto('http://idle.test/?idlePrefetch=' + str(int(self.mode == 'on')))
        await page.wait_for_function("window.h3?.connection.status==='online'&&h3.player.current", timeout=8000)
        await page.evaluate("""d=>{
            h3.player.unlock();
            sendEvent(d);
        }""", self.speech(self.sequence, self.sequence))

    def speech(self, seq, rev):
        return dict(event='segment', role='head', sequence=seq, revision=rev, character=CID,
                    url='/dialogue.mp4', shot_version=self.version, final_segment=True,
                    duration=4.167, text='')

    async def run(self, browser):
        if self.fast:
            self.ids = self.ids[:1]
            self.by_parent = {self.items[0]['parent']: self.items[0]}
        await self.open(browser)
        page = self.page
        try:
            if self.fast:
                await page.wait_for_function("!!h3.player.dynamicIdle", timeout=3000)
                await page.evaluate("()=>{const v=h3.player.current.entry.video; v.currentTime=v.duration-.1}")
            await page.wait_for_function("id=>h3.player.lastEndpoint===id", arg=self.ids[-1], timeout=95000)
            await page.wait_for_timeout(150)
            assert self.active == 1, (self.active, self.requests)
            next_seq = self.sequence + 1
            reply = self.speech(next_seq, next_seq) | dict(final_segment=False)
            paused, at = await page.evaluate("""async reply=>{
              const v=h3.player.current.entry.video;
              const input=document.getElementById('input');
              const at=performance.now();
              input.value='test';input.dispatchEvent(new Event('input'));
              const paused=v.paused;
              await h3.submit(input.value);
              input.value='';
              sendEvent(reply);
              return [paused,at];
            }""", reply)
            await asyncio.wait_for(self.blocked.wait(), 2)
            await page.wait_for_function("seq=>callDiagnostics.marks.some(m=>m.name==='first_frame'&&m.sequence===seq)",
                                         arg=next_seq, timeout=3000)
            marks = await page.evaluate("""callDiagnostics.marks.filter(m=>
              ['clip_start','first_frame','enqueue_received','idle_request','idle_json','input_submit'].includes(m.name)||
              m.name==='media'&&['playing','ended','waiting','stalled'].includes(m.media_event))""")
            assert self.requests == [self.items[0]['parent']] + self.ids, self.requests
            assert self.downloads == self.ids and not self.errors, (self.downloads, self.errors)
            assert self.interrupts[-1]['anchor'] == self.ids[-1] and self.yielded == 1 and self.late == 0
            if self.mode != 'before':
                assert paused
            timings, buffers = [], 0
            for key in self.ids:
                events = [m for m in marks if m.get('url', '').endswith(key + '.mp4')]
                play = next(m['at_ms'] for m in events if m['media_event'] == 'playing')
                end = next((m['at_ms'] for m in events if m['media_event'] == 'ended'), None)
                buffers += sum(m['media_event'] in ('waiting', 'stalled') and play < m['at_ms'] < (end or math.inf)
                               for m in events)
                timings.append((play, end))
            gaps = [round(b[0]-a[1], 1) for a, b in zip(timings, timings[1:])]
            first = lambda name: next(m['at_ms'] for m in marks if m['name'] == name)
            reply_frame = next(m['at_ms'] for m in marks if m['name']=='first_frame' and m['sequence']==next_seq)
            if self.fast:
                return dict(mode=self.mode, input_to_frame_ms=round(reply_frame-at, 1),
                            paused_on_input=paused, simulated_late=self.late)
            return dict(mode=self.mode, version=self.version, gaps_ms=gaps, buffers=buffers,
                        first_frame_ms=round(first('first_frame')-first('enqueue_received'), 1),
                        interrupt_to_reply_frame_ms=round(reply_frame-first('input_submit'), 1),
                        paused_on_input=paused, simulated_yields=self.yielded, simulated_late=self.late)
        except Exception:
            print(self.requests, self.downloads, self.errors)
            print(await page.evaluate('callDiagnostics.marks.filter(m=>m.name!=="media").slice(-10)'))
            raise
        finally:
            await page.close()


async def main(args):
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel='chrome', headless=True, args=[
            '--mute-audio', '--autoplay-policy=no-user-gesture-required', '--disable-background-timer-throttling'])
        print('Chrome', browser.version, flush=True)
        runs = []
        versions = [54]*args.interrupt_trials if args.interrupt_trials else (54, 55)
        for version in versions:
            results = await asyncio.gather(*(Replay(version, mode, fast=bool(args.interrupt_trials)).run(browser)
                                             for mode in ('before', 'off', 'on')))
            runs.extend(results)
            print(results, flush=True)
        for mode in ('before', 'off', 'on'):
            gaps = ([run['input_to_frame_ms'] for run in runs if run['mode'] == mode] if args.interrupt_trials
                    else [v for run in runs if run['mode'] == mode for v in run['gaps_ms']])
            print(mode, len(gaps), 'P50', percentile(gaps, .5), 'P90', percentile(gaps, .9))
        if args.output:
            args.output.write_text(json.dumps(dict(chrome=browser.version, runs=runs), indent=2)+'\n', 'utf8')
        await browser.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path)
    parser.add_argument('--interrupt-trials', type=int, default=0)
    asyncio.run(main(parser.parse_args()))
