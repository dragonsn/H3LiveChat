"""Durable, cancellable local film exports. No mutation of live generation settings."""

import asyncio
import contextlib
import json
import logging
import os
from pathlib import Path
import subprocess
import threading
import time
import uuid

import httpx

from . import production_media as movie, storage, upscale

LOG = logging.getLogger('uvicorn.error')
FINISHED = {'ready', 'failed', 'cancelled'}
CPU_MODES = {'lanczos', 'detail', 'detail_fit'}


class Cancelled(Exception):
    pass


class YieldGPU(Exception):
    pass


async def peer_blocker():
    """Report why a second Web server prevents work. Never store its URL or payload."""
    url = os.getenv('H3_PRODUCTION_GUARD_URL')
    if not url:
        return None
    try:
        async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
            r = await client.get(url.rstrip('/') + '/api/health')
            r.raise_for_status()
            count = r.json()['active_sessions']
            if type(count) is not int or count < 0:
                return 'peer_invalid'
            return 'peer_session' if count else None
    except httpx.TimeoutException:
        return 'peer_timeout'
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return 'peer_unavailable'


async def watch_peer():
    # Keep a slow second Web server off the local cancellation path. There
    # is only one outstanding health request, even on a sleeping Windows host.
    while not (reason := await peer_blocker()):
        await asyncio.sleep(.25)
    return reason


async def rtx(src, dst, meta, update, *, exact_clock=False):
    """Own one disposable worker. The 15-second speech watchdog never runs here."""
    python = os.getenv('H3_RTX_PYTHON') or upscale.DEFAULT_PYTHON
    size = f"{meta['width']}x{meta['height']}"
    with (dst.parent / 'rtx.log').open('ab') as log:
        proc = await asyncio.create_subprocess_exec(
            python, '-Bu', str(Path(upscale.__file__).resolve()), 'ultra', size,
            '--offline-exact' if exact_clock else '--offline',
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=log,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            proc.stdin.write((json.dumps([str(src), str(dst), meta['frames']]) + '\n').encode())
            await proc.stdin.drain()
            proc.stdin.close()
            while True:
                line = await asyncio.wait_for(proc.stdout.readline(), 120)
                if not line:
                    raise RuntimeError('RTX worker exited')
                data = json.loads(line)
                if 'progress' in data:
                    update(data['progress'], meta['frames'])
                    continue
                if 'error' in data or data.get('frames') != meta['frames']:
                    raise RuntimeError(data.get('error', 'Incomplete RTX output'))
                return data
        finally:
            if proc.returncode is None:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
            await proc.wait()


class Export:
    def __init__(self, root, source, recording, options):
        self.id = uuid.uuid4().hex
        self.source = source
        self.meta = recording['result']
        self.folder = root / recording['id'] / self.id
        self.folder.mkdir(parents=True)
        self.dest = self.folder / ('export-' + self.id + '.mp4')
        self.temp = storage.temporary(self.dest)
        self.library = recording['library']
        geometry = (self.meta['width'], self.meta['height'])
        if options['mode'] == 'refine':
            geometry = tuple(map(int, recording['native_size'].split('x')))
        self.size = movie.dimensions(options['preset'], *geometry)
        self.doc = dict(id=self.id, recording=recording['id'], created=time.time(), options=options,
                        width=self.size[0], height=self.size[1], source_sha256=self.meta['sha256'],
                        status='queued', progress=0)
        self.cancel = threading.Event()
        self.task = None
        self.save()

    def save(self):
        storage.atomic_json(self.folder / 'manifest.json', self.doc)

    def check(self):
        if self.cancel.is_set():
            raise Cancelled()

    def update(self, n, total):
        self.check()
        value = min(99, int(100 * n / total))
        if self.doc['options']['mode'] == 'selflift' and value != self.doc['progress']:
            stage = ('liftLoading' if value < 10 else 'liftInput' if value < 30 else
                     'liftUpscale' if value < 50 else 'liftDecode' if value < 85 else
                     'encoding' if value < 95 else 'liftMux')
            self.doc.update(stage=stage, progress=value)
            self.save()
        else:
            self.doc['progress'] = value

    def state(self, status, stage, **fields):
        if (self.doc['status'], self.doc.get('stage')) != (status, stage) or fields:
            self.doc.update(status=status, stage=stage, **fields)
            self.save()

    def stop(self):
        if self.doc['status'] not in FINISHED:
            self.cancel.set()
            if self.doc['status'] == 'queued':
                # A GPU job ahead of this one can be deferred for a whole call.
                # A queued cancellation must be observable immediately.
                self.doc.update(status='cancelled', finished=time.time(), elapsed_s=0)
                self.save()
            else:
                self.doc['status'] = 'cancelling'

    async def _gpu(self, busy, work, *, enough=None, shared_engine=False, start_progress=0):
        from .gpu_priority import Priority
        priority = busy if isinstance(busy, Priority) else None
        if priority:
            priority.waiting += 1
        try:
            return await self._admit(busy, work, enough, shared_engine, start_progress, priority)
        finally:
            if priority:
                priority.waiting -= 1

    async def _admit(self, busy, work, enough, shared_engine, start_progress, priority):
        from . import export_standby, lifecycle
        memory_wait = None
        while True:
            self.check()
            reason = busy() or lifecycle.switching or lifecycle.lock.locked() or await peer_blocker() or busy()
            if reason:
                self.state('waiting', reason if isinstance(reason, str) else 'live')
                memory_wait = None
                await asyncio.sleep(.5)
                continue
            if shared_engine and enough and not await asyncio.to_thread(enough):
                self.state('waiting', 'memory')
                memory_wait = memory_wait or time.monotonic()
                if time.monotonic() - memory_wait > export_standby.MEMORY_TIMEOUT:
                    raise TimeoutError('Shared engine not available')
                await asyncio.sleep(1)
                continue
            self.check()
            slot = priority.hold('export') if priority else contextlib.nullcontext(True)
            async with lifecycle.lock, slot as held, contextlib.AsyncExitStack() as stack:
                self.check()
                if not held:
                    continue
                allowed = await stack.enter_async_context(export_standby.reserve(
                    self, busy, None if shared_engine else enough))
                self.check()
                if not allowed:
                    self.state('waiting', 'memory')
                    memory_wait = memory_wait or time.monotonic()
                    if time.monotonic() - memory_wait > export_standby.MEMORY_TIMEOUT:
                        raise TimeoutError('Insufficient GPU headroom')
                else:
                    memory_wait = None
                    awaitable = self._run_gpu(busy, work, enough, start_progress)
                    try:
                        return await awaitable
                    except YieldGPU as reason:
                        self.doc.update(yields=1 + self.doc.get('yields', 0), last_yield=str(reason))
                        if shared_engine or self.doc['yields'] > 1:
                            raise
                        self.state('waiting', 'live', progress=start_progress)
                        LOG.info('Yielding export %s (%s)', self.id, reason)
            self.temp.unlink(missing_ok=True)
            if self.doc.get('engine_cycle', {}).get('restore_error'):
                raise RuntimeError('Tela recovery failed')
            if allowed:
                self.state('waiting', 'live', progress=start_progress)
            await asyncio.sleep(.5)

    async def _run_gpu(self, busy, work, enough, start_progress):
        """Drain the worker completely before returning the engine lease."""
        self.doc.update(status='running', stage='checking' if enough else 'upscaling')
        if not enough:
            self.doc['progress'] = start_progress
        task = asyncio.create_task(work())
        tasks = [task]
        if os.getenv('H3_PRODUCTION_GUARD_URL'):
            tasks.append(asyncio.create_task(watch_peer()))
        try:
            while True:
                done, _ = await asyncio.wait(tasks, timeout=.1, return_when=asyncio.FIRST_COMPLETED)
                self.check()
                if task in done:
                    return task.result()
                if busy():
                    raise YieldGPU('local')
                if done:
                    raise YieldGPU(tasks[1].result())
        finally:
            for operation in tasks:
                if not operation.done():
                    operation.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _resample(self, busy):
        from . import resample
        intermediate = self.folder / 'samples.mp4'
        started = time.monotonic()
        self.doc.update(stage='resampling')

        def upscale_progress(n, total):
            self.update(total + n, 2 * total)

        async def upscale():
            return await rtx(intermediate, self.temp, self.meta, upscale_progress, exact_clock=True)

        try:
            details = await asyncio.to_thread(resample.second_pass, self.source, intermediate,
                                              self.meta, lambda n, total: self.update(n, 2 * total))
            self.check()
            self.doc.update(sampling=dict(details, seconds=round(time.monotonic() - started, 3)),
                            progress=50)
            self.save()
            result = await self._gpu(busy, upscale, start_progress=50)
            self.doc.update(stages_ms=result['ms'], upsampler='rtx')
        except Cancelled:
            raise
        except Exception as exc:
            self.check()
            sampled = 'sampling' in self.doc
            LOG.warning('Two-pass export %s falling back to Lanczos: %s', self.id, exc)
            self.temp.unlink(missing_ok=True)
            self.doc.update(fallback=type(exc).__name__, stage='upscaling', upsampler='lanczos',
                            method='resample_lanczos' if sampled else 'lanczos')
            await asyncio.to_thread(movie.resize, intermediate if sampled else self.source,
                                    self.temp, self.size, upscale_progress)
        finally:
            intermediate.unlink(missing_ok=True)

    async def _encode(self, busy):
        mode = self.doc['options']['mode']
        self.doc.update(started=time.time(), status='running', method=mode)
        if await asyncio.to_thread(movie.sha256, self.source) != self.doc['source_sha256']:
            raise ValueError('Source recording checksum mismatch')
        self.check()
        if mode == 'resample':
            await self._resample(busy)
            return
        if mode == 'refine':
            from . import refine
            worker = refine.Replay(self, self.library)
            try:
                if self.doc['options']['continuity']=='guided':
                    await asyncio.to_thread(worker.prepare_opening)
                await self._gpu(busy, worker.generate, enough=refine.enough_vram)
                self.check()
                self.doc.update(stage='encoding')
                await worker.publish()
            finally:
                if worker.preview is not None:
                    await asyncio.gather(worker.preview, return_exceptions=True)
                with contextlib.suppress(OSError):
                    await asyncio.to_thread(worker.clean)
            return
        if mode == 'selflift':
            from . import selflift
            async def lift():
                self.state('running', 'liftLoading', progress=0)
                return await selflift.export(self.source, self.temp, self.meta, self.update)
            self.doc['neural_render'] = await self._gpu(busy, lift, enough=selflift.enough_vram)
            return
        if mode in ('dlss5', 'dlss5_vsr'):
            from . import dlss5
            scale = int(self.doc['options']['preset'][0])
            details = await self._gpu(busy, lambda: dlss5.export(
                self.source, self.temp, scale=scale, vsr=mode == 'dlss5_vsr', update=self.update,
                preserve_tone=self.doc['options'].get('preserve_tone', False)),
                enough=lambda: dlss5.enough_vram(self.meta))
            self.doc['neural_render'] = {key: details[key] for key in
                ('backend', 'pipeline', 'peak_card_mib', 'seconds', 'shutdown_timeout',
                 'cut_resets', 'reused_frames') if key in details}
            return
        if mode == 'rtx':
            try:
                details = await self._gpu(busy, lambda: rtx(self.source, self.temp, self.meta, self.update))
                self.doc['stages_ms'] = details['ms']
                return
            except (OSError, RuntimeError, ValueError, TimeoutError) as exc:
                LOG.warning('RTX export unavailable, using Lanczos: %s', exc)
                self.temp.unlink(missing_ok=True)
                self.doc.update(fallback=type(exc).__name__, method='lanczos', progress=0)
        await asyncio.to_thread(movie.resize, self.source, self.temp, self.size, self.update,
                                detail=mode == 'detail', detail_fit=mode == 'detail_fit')

    def validate(self):
        result = movie.probe(self.temp, self.meta['frames'])
        if (result['width'], result['height']) != self.size:
            raise ValueError('Export geometry mismatch')
        result.update(sha256=movie.sha256(self.temp))
        return result

    def promote(self):
        os.replace(self.temp, self.dest)

    async def run(self, lock, busy):
        try:
            async with lock:
                self.check()
                await self._encode(busy)
                self.check()
                info = await asyncio.to_thread(self.validate)
                self.check()
                self.promote()
                self.doc.update(result=info, status='ready', progress=100)
        except (Cancelled, asyncio.CancelledError):
            self.doc.update(status='cancelled')
        except Exception as exc:
            LOG.exception('Export %s failed', self.id)
            self.doc.update(status='failed', error=type(exc).__name__)
        finally:
            self.temp.unlink(missing_ok=True)
            self.doc.pop('stage', None)
            self.doc['finished'] = time.time()
            self.doc['elapsed_s'] = round(self.doc['finished'] - self.doc.get('started', self.doc['created']), 3)
            self.save()


class Queue:
    def __init__(self, root, busy):
        self.root, self.busy = root, busy
        self.cpu, self.gpu = asyncio.Lock(), asyncio.Lock()
        self.jobs = {}
        self.active = {}

    def restore(self):
        for path in self.root.glob('*/*/manifest.json'):
            try:
                doc = json.loads(path.read_bytes())
                if path.parent.name != doc['id'] or path.parent.parent.name != doc['recording']:
                    continue
                if doc['status'] not in FINISHED:
                    doc.pop('stage', None)
                    doc.update(status='failed', error='Interrupted')
                    storage.atomic_json(path, doc)
                self.jobs[doc['id']] = doc
            except (KeyError, OSError, ValueError, TypeError):
                LOG.exception('Could not restore export %s', path)

    def enqueue(self, source, recording, options):
        if options['mode'] == 'selflift':
            for active in self.active.values():
                if (active.doc['recording'] == recording['id'] and active.doc['options'] == options
                        and active.doc['status'] in ('queued', 'waiting', 'running')):
                    return active.doc
        job = Export(self.root, source, recording, options)
        return self.submit(job, self.cpu if options['mode'] in CPU_MODES else self.gpu)

    def submit(self, job, lock):
        self.jobs[job.id] = job.doc
        self.active[job.id] = job
        job.task = asyncio.create_task(job.run(lock, self.busy))
        def completed(task):
            self.active.pop(job.id, None)
            if job.doc['status'] not in FINISHED:
                job.doc.pop('stage', None)
                job.doc.update(status='failed', error='Interrupted', finished=time.time())
                job.save()
        job.task.add_done_callback(completed)
        return job.doc

    async def shutdown(self):
        jobs = list(self.active.values())
        for job in jobs:
            job.stop()
        await asyncio.gather(*(job.task for job in jobs))
