"""Private recording library and production API for a single Web worker."""

import asyncio
from functools import lru_cache
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import time
from typing import Literal

from fastapi import HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, StrictInt

from . import cast, dlss5, exports, recordings, redraw, render_profiles, selflift, storage, upscale

LOG = logging.getLogger('uvicorn.error')
COOKIE = 'h3_producer'
PRIVATE = {'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'}


class Selection(BaseModel):
    model_config = ConfigDict(extra='forbid')
    indices: list[StrictInt] | Literal['all']


class Settings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    preset: Literal['source', '720p', '768p', '768x1280', '1088p', '2x', '4x'] = '2x'
    mode: Literal['lanczos', 'detail', 'detail_fit', 'rtx', 'refine', 'dlss5', 'dlss5_vsr', 'selflift', 'resample'] = 'lanczos'
    model: str | None = None
    steps: Literal[4, 8] | None = None
    preserve_tone: bool | None = None
    continuity: Literal['chain', 'saved', 'guided'] | None = None


class FinishSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mode: Literal['lanczos', 'detail', 'rtx', 'dlss5_vsr'] | None = None
    preserve_tone: bool | None = None


@lru_cache(maxsize=4)
def _verified(root, vsr, stamps):
    # Cache only the UI hint. Submission and execution always verify again.
    return not dlss5.inspect_tool(root, vsr)


def _installed(root, vsr):
    try:
        names = dlss5.FILES | (dlss5.VSR_FILES if vsr else {})
        stamps = tuple((s.st_size, s.st_mtime_ns, s.st_ino) for s in ((root / f).stat() for f in names))
        return _verified(root, vsr, stamps)
    except (OSError, ValueError):
        return False


def tool_status():
    python = Path(os.getenv('H3_RTX_PYTHON') or upscale.DEFAULT_PYTHON)
    try:
        rtx = upscale.python_packages(python, ('av', 'torch', 'nvvfx'))
    except (OSError, ValueError):
        rtx = False
    root = os.getenv('H3_DLSS5_ROOT')
    nr = bool(root) and _installed(Path(root), False)
    return dict(rtx=rtx, selflift=bool(selflift.configuration()), dlss5=nr,
                dlss5_vsr=nr and _installed(Path(root), True))


def nr_size(meta):
    return min(meta['width'], meta['height']) >= 256 and max(meta['width'], meta['height']) <= 1280


async def check_nr(meta, mode, preserve_tone):
    if mode not in ('dlss5', 'dlss5_vsr'):
        if preserve_tone is not None:
            raise HTTPException(422, 'Preserve tone requires DLSS 5 NR')
        return
    root = os.getenv('H3_DLSS5_ROOT')
    if not root or not nr_size(meta):
        raise HTTPException(409, 'DLSS 5 disabled or unsupported source dimensions')
    try:
        errors = await asyncio.to_thread(dlss5.inspect_tool, Path(root), mode == 'dlss5_vsr')
    except (OSError, ValueError):
        errors = True
    if errors:
        raise HTTPException(409, 'Missing or incompatible DLSS5Tool v3.1.7 source or runtime',
                            headers={'X-H3-Export-Error': 'dlss5-runtime'})


async def describe_tools(rows):
    ready = [row for row in rows if row.get('result')]
    if ready:
        tools = await asyncio.to_thread(tool_status)
        for row in ready:
            row['tools'] = tools
            if os.getenv('H3_DLSS5_ROOT') and nr_size(row['result']):
                row.update(dlss5=tools['dlss5'], dlss5_vsr=tools['dlss5_vsr'])


def owner(request, response=None):
    from . import accounts
    if scope := accounts.guest_scope():
        return scope
    token = request.cookies.get(COOKIE, '')
    if not re.fullmatch('[0-9a-f]{64}', token):
        if response is None:
            return None
        token = secrets.token_hex(32)
        response.set_cookie(COOKIE, token, max_age=365*86400, httponly=True,
                            secure=request.url.scheme == 'https', samesite='strict', path='/api')
    return hashlib.sha256(token.encode()).hexdigest()


def video(path, download):
    if not path.is_file():
        raise HTTPException(404, 'File unavailable')
    return FileResponse(path, media_type='video/mp4', headers=PRIVATE, filename=path.name,
                        content_disposition_type='attachment' if download else 'inline')


class Production:
    def __init__(self, root, busy):
        self.root = Path(root).resolve()
        self.recordings = self.root / 'recordings'
        self.queue = exports.Queue(self.root / 'exports', lambda: bool(self.takes) or busy())
        self.redraws = exports.Queue(self.root / 'redraws', busy)
        self.accept_lock = asyncio.Lock()
        self.takes = {}
        self.catalog = {}

    def restore(self):
        self.queue.restore()
        self.redraws.restore()
        for path in self.recordings.glob('*/manifest.json'):
            try:
                doc = json.loads(path.read_bytes())
                rid = doc['id']
                if not re.fullmatch('[a-f0-9]{32}', rid) or path.parent.name != rid:
                    continue
                if doc['status'] in recordings.OPEN:
                    # Recovery reads only the last atomic manifest. A speculative
                    # or partially copied file is never inferred from its name.
                    doc['interrupted'] = True
                    writer = recordings.Archive(path.parent, doc)
                    try:
                        writer.finish()
                    except Exception as exc:
                        writer.fail(exc)
                        LOG.exception('Could not recover recording %s', rid)
                self.catalog[rid] = (doc['owner'], recordings.summary(doc))
                # A crash can fall between the atomic directory rename and the job receipt.
                if doc.get('redraw') and rid in self.redraws.jobs:
                    job = self.redraws.jobs[rid]
                    job.pop('error', None)
                    job.update(status='ready', progress=100, candidate=rid, accepted=doc['redraw']['accepted'])
            except (KeyError, OSError, ValueError, TypeError):
                LOG.exception('Could not restore recording %s', path)

    def start(self, s, identity, wait):
        if s.recording:
            if s.recording.owner != identity:
                raise HTTPException(409, 'Recording already in progress')
            return s.recording.view()
        if s.cid == cast.VACANT:
            raise HTTPException(409, 'Select a lead actor before recording')
        take = recordings.Take(self.recordings, s, identity)
        self.takes[take.id] = take
        self.catalog[take.id] = (identity, take.view())

        def archived(task):
            self.catalog[take.id] = (identity, take.view())
            self.takes.pop(take.id, None)

        take.task.add_done_callback(archived)
        if not wait:
            take.roll()
        return take.view()

    async def shutdown(self):
        takes = list(self.takes.values())
        for take in takes:
            take.close()
        await asyncio.gather(self.queue.shutdown(), self.redraws.shutdown(), *(t.task for t in takes))

    def get(self, rid, identity, library):
        saved = self.catalog.get(rid)
        if not saved or saved[0] != identity or saved[1]['library'] != library:
            raise HTTPException(404, 'Recording not found')
        info = self.takes[rid].view() if rid in self.takes else saved[1]
        jobs = [job for job in self.queue.jobs.values() if job['recording'] == rid]
        variants = [job for job in self.redraws.jobs.values() if job['recording'] == rid]
        return dict(info, exports=sorted(jobs, key=lambda x: x['created'], reverse=True),
                    redraws=sorted(variants, key=lambda x: x['created'], reverse=True))

    def accept(self, rid, identity):
        path = self.recordings / rid / 'manifest.json'
        doc = json.loads(path.read_bytes())
        if doc['owner'] != identity or doc['id'] != rid or not doc.get('redraw'):
            raise HTTPException(404, 'Candidate not found')
        if not doc['redraw']['accepted']:
            doc['redraw'].update(accepted=True, accepted_at=time.time())
            storage.atomic_json(path, doc)
        return recordings.summary(doc)

    def list(self, identity, library, sid=None):
        items = [self.get(rid, identity, library) for rid, (person, doc) in self.catalog.items()
                 if identity == person and doc['library'] == library and (not sid or doc['sid'] == sid)]
        return sorted(items, key=lambda x: x['created'], reverse=True)

    def source(self, rid):
        return self.recordings / rid / ('recording-' + rid + '.mp4')


def install(app, root, get_session, sessions, libraries, busy, *, gpu_lock=None):
    studio = Production(root, lambda: bool(libraries.target) or busy() or
                        any(not s.closed for s in sessions.values()))

    if gpu_lock is not None:
        from .gpu_priority import Priority, Uploads
        studio.priority = Priority(studio, sessions, libraries, gpu_lock)
        studio.queue.busy = studio.priority
        if hasattr(studio, 'redraws'):
            studio.redraws.busy = studio.priority
        app.add_middleware(Uploads, priority=studio.priority)

    def check(request, rid):
        libraries.check()
        return studio.get(rid, owner(request), libraries.mode)

    def session(sid, request):
        s = get_session(sid, activity=True)
        if not s.attachment or request.headers.get('X-H3-Attachment') != s.attachment:
            raise HTTPException(409, 'Reattach to the current call')
        return s

    @app.get('/api/recordings')
    @app.get('/api/sessions/{sid}/recordings')
    async def catalog(request: Request, response: Response, sid: str = ''):
        libraries.check()
        response.headers.update(PRIVATE)
        rows = studio.list(owner(request), libraries.mode, sid)
        await describe_tools(rows)
        return rows

    @app.post('/api/sessions/{sid}/recordings')
    async def record(sid: str, request: Request, response: Response, after_current: bool = False):
        s = session(sid, request)
        return studio.start(s, owner(request, response), after_current)

    @app.post('/api/sessions/{sid}/recordings/{rid}/roll')
    @app.post('/api/sessions/{sid}/recordings/{rid}/stop')
    async def control(sid: str, rid: str, request: Request):
        row = check(request, rid)
        if row['sid'] != sid:
            raise HTTPException(404)
        take = studio.takes.get(rid)
        if take and take.s.recording is take:
            session(sid, request)
            if request.url.path.endswith('/stop'):
                take.stop()
            else:
                take.roll(director_preview=request.query_params.get('director_preview') == '1')
            return take.view()
        return row

    @app.get('/api/recordings/{rid}')
    async def info(rid: str, request: Request, response: Response):
        response.headers.update(PRIVATE)
        row = check(request, rid)
        await describe_tools([row])
        return row

    @app.get('/api/recordings/{rid}/video')
    async def original(rid: str, request: Request, download: bool = False):
        if check(request, rid)['status'] != 'ready':
            raise HTTPException(409, 'Recording is not ready')
        return video(studio.source(rid), download)

    @app.get('/api/recordings/{rid}/profiles')
    async def profiles(rid: str, request: Request, response: Response):
        row = check(request, rid)
        response.headers.update(PRIVATE)
        if row['status'] != 'ready' or row['handoff'] != 'latent':
            return []
        return render_profiles.available(row['library'])

    @app.get('/api/recordings/{rid}/clips/{number}')
    async def segment(rid: str, number: int, request: Request):
        row = check(request, rid)
        if row['status'] != 'ready' or not 1 <= number <= row['count']:
            raise HTTPException(404, 'Clip unavailable')
        return video(studio.recordings / rid / 'segments' / f'{number:06d}.mp4', False)

    @app.post('/api/recordings/{rid}/redraws', status_code=202)
    async def redraw_clips(rid: str, request: Request, body: Selection):
        row = check(request, rid)
        if row['status'] != 'ready' or not row['count']:
            raise HTTPException(409, 'Recording is not ready')
        try:
            indices = redraw.selection(row['count'], None if body.indices == 'all' else body.indices)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if any(item['status'] not in exports.FINISHED for item in row['redraws']):
            raise HTTPException(409, 'Redraw already in progress')
        task = redraw.Redraw(studio, row, indices, owner(request))
        return studio.redraws.submit(task, studio.queue.gpu)

    def variant(request, jid):
        doc = studio.redraws.jobs.get(jid)
        if not doc:
            raise HTTPException(404, 'Redraw not found')
        check(request, doc['recording'])
        return doc

    @app.get('/api/redraws/{jid}')
    async def redraw_progress(jid: str, request: Request, response: Response):
        response.headers.update(PRIVATE)
        return variant(request, jid)

    @app.post('/api/redraws/{jid}/cancel')
    async def cancel_redraw(jid: str, request: Request):
        doc = variant(request, jid)
        if jid in studio.redraws.active:
            studio.redraws.active[jid].stop()
        return doc

    @app.post('/api/redraws/{jid}/accept')
    async def accept_redraw(jid: str, request: Request):
        async with studio.accept_lock:
            job = variant(request, jid)
            if job['status'] != 'ready':
                raise HTTPException(409, 'Candidate is not ready')
            rid = job['candidate']
            check(request, rid)
            identity = owner(request)
            info = await asyncio.to_thread(studio.accept, rid, identity)
            studio.catalog[rid] = identity, info
            job.update(accepted=True)
            storage.atomic_json(studio.redraws.root / job['recording'] / jid / 'manifest.json', job)
            return info

    @app.post('/api/recordings/{rid}/exports', status_code=202)
    async def export(rid: str, request: Request, settings: Settings):
        row = check(request, rid)
        if row['status'] != 'ready':
            raise HTTPException(409, 'Recording is not ready')
        if settings.preset == '4x' and max(row['result']['width'], row['result']['height']) > 1024:
            raise HTTPException(422, '4x export exceeds 4096 pixels per side')
        if settings.mode in ('dlss5', 'dlss5_vsr') and settings.preset not in ('2x', '4x'):
            raise HTTPException(422, 'DLSS 5 requires the 2x or 4x preset')
        if settings.mode == 'selflift' and settings.preset != '2x':
            raise HTTPException(422, 'SelfLift requires 2x')
        if settings.mode == 'detail' and settings.preset not in ('2x', '4x'):
            raise HTTPException(422, 'Detail export requires 2x or 4x')
        if settings.mode == 'detail_fit' and settings.preset not in ('720p', '1088p'):
            raise HTTPException(422, 'Detail fit requires 720p or 1088p')
        if settings.mode == 'rtx' and settings.preset != '2x':
            raise HTTPException(422, 'RTX requires the 2x preset')
        if settings.mode == 'resample' and settings.preset != '2x':
            raise HTTPException(422, 'Second pass sampling requires the 2x preset')
        if settings.mode == 'refine':
            if (row['handoff'] != 'latent' or settings.preset not in ('source', '720p', '768p', '768x1280')
                    or not settings.continuity or (settings.continuity == 'saved' and settings.preset != 'source')
                    or (settings.continuity == 'guided' and not row['can_guide'])):
                raise HTTPException(422, 'Incompatible latent grid or export size')
            choices = render_profiles.available(row['library'])
            if not any(model['model'] == settings.model and p['steps'] == settings.steps
                       for model in choices for p in model['profiles']):
                raise HTTPException(422, 'H3 base or matching adapter unavailable')
        elif (settings.preset == 'source' or settings.model is not None or settings.steps is not None
              or settings.continuity is not None):
            raise HTTPException(422, 'Model options only apply to H3 replay')
        await check_nr(row['result'], settings.mode, settings.preserve_tone)
        if settings.mode == 'selflift' and not await asyncio.to_thread(selflift.configuration):
            raise HTTPException(409, 'Local SelfLift worker unavailable',
                                headers={'X-H3-Export-Error': 'selflift-runtime'})
        return studio.queue.enqueue(studio.source(rid), row, settings.model_dump(exclude_none=True))

    def job(request, jid):
        doc = studio.queue.jobs.get(jid)
        if not doc:
            raise HTTPException(404)
        check(request, doc['recording'])
        return doc

    def export_file(doc):
        return studio.queue.root / doc['recording'] / doc['id'] / ('export-' + doc['id'] + '.mp4')

    @app.post('/api/exports/{jid}/upscale', status_code=202)
    async def upscale_render(jid: str, request: Request, settings: FinishSettings | None = None):
        parent = job(request, jid)
        if parent['status'] != 'ready':
            raise HTTPException(409, 'Render is not ready')
        previous = parent['options']
        options = settings.model_dump(exclude_none=True) if settings else {}
        if previous['mode'] == 'refine' and previous['preset'] == 'source' and not options:
            options = dict(mode='rtx')  # Preserve the native replay shortcut.
        elif (previous['mode'] not in ('refine', 'lanczos') or previous['preset'] != '720p'
              or 'mode' not in options or previous.get('render_id')):
            raise HTTPException(422, 'Expected an explicit 2x method for a finished 720p export')
        await check_nr(parent['result'], options['mode'], options.get('preserve_tone'))
        take = dict(id=parent['recording'], library=libraries.mode, result=parent['result'])
        return studio.queue.enqueue(export_file(parent), take, dict(options, preset='2x', render_id=jid))

    @app.get('/api/exports/{jid}')
    async def progress(jid: str, request: Request, response: Response):
        response.headers.update(PRIVATE)
        return job(request, jid)

    @app.post('/api/exports/{jid}/cancel')
    async def cancel(jid: str, request: Request):
        doc = job(request, jid)
        if jid in studio.queue.active:
            studio.queue.active[jid].stop()
        return doc

    @app.get('/api/exports/{jid}/video')
    async def movie(jid: str, request: Request, download: bool = False):
        doc = job(request, jid)
        if doc['status'] != 'ready':
            raise HTTPException(409, 'Export is not ready')
        return video(export_file(doc), download)

    @app.get('/api/exports/{jid}/clips/{number}')
    async def clip(jid: str, number: int, request: Request):
        doc = job(request, jid)
        if not 1 <= number <= doc.get('previews', 0):
            raise HTTPException(404, 'Clip unavailable')
        return video(studio.queue.root / doc['recording'] / jid / f'clip-{number:06d}.mp4', False)

    return studio
