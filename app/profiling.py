"""Monotonic stage timings with UTC epoch anchors; no prompt/reasoning capture."""
import asyncio
import time
import math
from collections import deque
from contextlib import contextmanager
from . import timeline


class InputTiming:
    """Opt-in timings for same-host browser diagnostics, before account lookup."""

    def __init__(self, app):
        self.app = app
        self.samples = deque(maxlen=80)
        self.next_tick = None
        self.until = 0

    def tick(self):
        now = time.perf_counter()
        if self.next_tick is not None:
            self.samples.append((now, max(0., now - self.next_tick)))
        if now < self.until:
            self.next_tick = now + .05
            asyncio.get_running_loop().call_later(.05, self.tick)
        else:
            self.next_tick = None

    async def __call__(self, scope, receive, send):
        if (scope['type'] != 'http' or scope['method'] != 'POST'
                or not scope['path'].endswith(('/messages', '/telemetry', '/playhead'))
                or (b'x-h3-measure', b'1') not in scope['headers']):
            return await self.app(scope, receive, send)
        entered = time.time_ns() // 1000
        start = time.perf_counter()
        self.until = start + 5
        if self.next_tick is None:
            self.tick()
        # Include an overdue callback even if this request ran before it.
        lag = max((delay for t, delay in self.samples if t >= start - 3), default=0.)
        timing = scope['h3_timing'] = {'lag': max(lag, start - self.next_tick)}

        async def timed_send(event):
            if event['type'] == 'http.response.start' and event['status'] == 200:
                timing['app'] = time.perf_counter() - start
                values = [f'entry;desc="{entered}"']
                values.extend(f'{k};dur={v * 1000:.3f}' for k, v in timing.items())
                event.setdefault('headers', []).append((b'server-timing', ', '.join(values).encode()))
            await send(event)

        await self.app(scope, receive, timed_send)


def segment_perf(event):
    """Extract scalar timings from a reply trace shared by overlapping segments."""
    def number(value):
        return type(value) in (int, float) and math.isfinite(value) and value >= 0

    perf = {k: event[k] for k in ('total_s', 'render_s', 'request_latency_s')
            if number(event.get(k))}
    profile = event.get('profile') or {}
    for mark in reversed(profile.get('marks', [])):
        if mark.get('name') == 'gpu_perf' and mark.get('sequence') == event.get('sequence'):
            for key in ('gpu_util_avg', 'gpu_util_peak', 'gpu_mem_peak_mb',
                        'gpu_mem_min_free_mb', 'gpu_mem_total_mb'):
                perf[key] = mark[key] if number(mark.get(key)) else None
            break
    tela = event.get('tela') or {}
    stages = {'h3_prompt_assembly', 'llm_total', 'unified_model', 'app_gpu_queue',
              'gpu_guard_preflight', 'native_writer_wait', 'anchor_decode', 'handoff_save',
              'publish_transcode', 'audio_presence_check', 'asr_total', 'visual_qc',
              'tela_http_total'}
    for span in profile.get('spans', []):
        stage = span.get('stage')
        if stage not in stages or span.get('sequence') not in (None, event.get('sequence')):
            continue
        if stage == 'tela_http_total':
            tela = span.get('tela') or tela
        if number(span.get('duration_s')):
            perf[stage + '_ms'] = round(span['duration_s'] * 1000, 2)
        if stage in ('unified_model', 'llm_total') and number(span.get('first_token_s')):
            perf['first_token_ms'] = round(span['first_token_s'] * 1000, 2)

    for key in ('encode_ms', 'dit_ms', 'decode_ms', 'io_ms', 'wall_ms', 'early_io_ms'):
        if number(tela.get(key)):
            perf[key] = round(tela[key], 2)
    if isinstance(tela.get('cache_hit'), bool):
        perf['cache_hit'] = tela['cache_hit']
    attention = tela.get('attention') or {}
    samples = tela.get('attention_steps') or []
    first = samples[0] if samples else {}
    steps = first.get('steps', tela.get('steps', event.get('steps')))
    rows = attention.get('rows', first.get('rows'))
    sparse = attention.get('sparse_steps')
    if sparse is None and samples and all('sparse' in s for s in samples):
        sparse = [s.get('step') for s in samples if s['sparse']]
    if number(steps):
        perf['steps'] = steps
    if number(rows):
        perf['rows'] = rows
    if isinstance(sparse, list) and all(number(i) for i in sparse):
        perf['sparse_steps'] = sparse
    return perf

class Trace:
    def __init__(self,session=None,revision=None):
        self.origin=time.perf_counter();self.epoch=time.time();self.spans=[];self.marks=[]
        self.session=session;self.revision=revision
    @contextmanager
    def span(self,name,**meta):
        begin=time.perf_counter()
        try:yield
        finally:self.add(name,begin,time.perf_counter(),**meta)
    def add(self,name,begin,end,**meta):
        self.spans.append({'stage':name,'start_s':begin-self.origin,'end_s':end-self.origin,
            'duration_s':end-begin,'start_epoch':self.epoch+begin-self.origin,
            'end_epoch':self.epoch+end-self.origin,**meta})
        device=meta.pop('device','net' if name in ('llm_http_generation','director_parse','tela_http_total') else 'cpu')
        timeline.emit(name,self.epoch+begin-self.origin,self.epoch+end-self.origin,device,
            session=self.session,revision=self.revision,**meta)
    def mark(self,name,**meta):
        self.marks.append({'name':name,'offset_s':time.perf_counter()-self.origin,**meta})
    def export(self):
        return {'origin_epoch':self.epoch,'elapsed_s':time.perf_counter()-self.origin,
                'spans':list(self.spans),'marks':list(self.marks)}


def record_history(event, cid=None, root=None):
    """Append one compact JSONL line per segment for long-term performance comparison."""
    import json, os
    from pathlib import Path
    try:
        base = Path(root) if root else Path(__file__).resolve().parents[1]
        directory = base / 'runtime' / 'perf-history'
        directory.mkdir(parents=True, exist_ok=True)
        at = event.get('at') or time.time()
        record = {'at': at, 'cid': cid,
                  'revision': event.get('revision'), 'sequence': event.get('sequence'),
                  'role': event.get('role'), 'frames': event.get('frames'),
                  'duration': event.get('duration'), 'final': event.get('final_segment'),
                  'window_mode': event.get('window_mode'), 'perf': event.get('perf')}
        day = time.strftime('%Y-%m-%d', time.localtime(at))
        with (directory / (day + '.jsonl')).open('a', encoding='utf-8') as f:
            f.write(json.dumps(record, ensure_ascii=False) + '\n')
    except Exception:
        pass
