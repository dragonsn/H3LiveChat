"""Capture only promoted native segments. The call never waits on a muxer."""

import asyncio
import json
import logging
import time
import uuid
from pathlib import Path

from . import character_pack, director, engine, h3_prompt, handoff, postprocess, refresh, storage
from . import production_media as movie

LOG = logging.getLogger('uvicorn.error')
OPEN = {'armed', 'starting', 'awaiting_input', 'recording', 'stopping', 'joining'}


def snapshot(session):
    cfg = engine.public_config(engine.load())
    return dict(size=engine.size(), checkpoint=Path(engine.CHECKPOINT).name,
                profile='ref2va' if engine.REF2VA else 'fl2va', handoff=handoff.mode(),
                loras=[dict(row, path=Path(row['path']).name) for row in cfg['loras']],
                generation=engine.generation_options(session.debug), debug=session.debug,
                reanchor=session.reanchor, anchor=session.anchor, color=postprocess.enabled(), **engine.active_spark,
                **{k: cfg[k] for k in ('vae_dec', 'video_decoder', 'dit_quant', 'cuda_graph',
                                       'shift', 'vae_enc', 'text_quant', 'encode_cache')})


def reset_visuals(s, record, *, fields=None, versions=None, prompt=None, reason='continuity', parent=None):
    """Retire the temporal lineage. A compatible reframe retains its published image."""
    from fastapi import HTTPException
    from . import visuals
    if record['preset'] == director.cast.VACANT:
        raise HTTPException(409, 'Select a lead actor before redrawing')
    saved = visuals.clear_tail(s, record, fields=fields, versions=versions, force=True, reason=reason, replacement=parent)
    if s.reply_task and not s.reply_task.done():
        s.reply_task.cancel()
    s.new_revision(record['preset'], s.prompt if prompt is None else prompt)
    s.done = True
    s.seed = None
    s.root_pending = s.mode_cut_pending = False
    return saved


def busy(s):
    from . import lifecycle
    return lifecycle.foreground(s) or s.api_waiting or not s.done


def request_root(s, *, settings=False):
    """Coalesce saves into a queued opening or one successor to ongoing work."""
    if (s.closed or s.cid == director.cast.VACANT or getattr(s, 'performance_mode', None) == 'director'
            or (getattr(s, 'command_hold', False) and not settings)):
        return 'unavailable'
    if s.recording:
        if s.recording.status in ('armed', 'starting'):
            return 'queued'
        if not settings:
            return 'busy'
    if s.texts and (s.shot_record or {}).get('recording_opening'):
        return 'queued'
    if busy(s):
        if settings:
            s.root_pending = True
            s.pipeline_signal.set()
        return 'busy'
    queue_root(s, reset_visuals(s, director.load(s)))
    return 'started'


def queue_root(s, record, *, acknowledgement='', control=None, continuation=False):
    """Queue one local window. Only an explicit self-assignment supplies speech."""
    if record.get('preset') == director.cast.VACANT:
        return
    shot = dict(action_mode='keep', action='', action_name='', conflicts_active=False,
                fields=record['fields'], changes=[], edits={}, changed=False, reset=True,
                quiet_transition=True, language=s.language)
    if acknowledgement:
        shot.update(quiet_transition=False, acknowledgement=True)
    if record.get('camera_reset'):
        shot.update(camera_reset=True, reset=False, explicit_fields=['framing'])
    if record.get('director_preview') and s.performance_mode == 'director':
        shot.update(entry_frames=120, director_lead=True)
    if continuation:
        from . import camera_panel
        shot.update(fields=dict(record['fields']), reset=False)
        camera_panel.apply(shot)
    s.shot_record = dict(record, recording_opening=not continuation)
    if control:
        s.shot_record['control_render'] = control
    s.directed_parts = [dict(text=acknowledgement, shot=shot)]
    s.request_at = time.time()
    s.texts.append((s.revision, acknowledgement))
    s.pipeline_signal.set()
    s.emit('generation_done')


def can_guide(manifest):
    """Only a text-only public opening can accept a new frame reference."""
    if manifest['library'] != 'public' or not manifest['segments'] or manifest['engine']['handoff'] != 'latent':
        return False
    first = manifest['segments'][0]
    spec = first.get('request', {})
    return bool(first.get('fresh_root') and first.get('audio')=='none' and not first.get('entry')
                and not first.get('pack') and not first.get('input')
                and not any(spec.get(k) for k in ('refs','ref_audio','first_frame','_context','_digest'))
                and spec.get('prompt','').startswith(h3_prompt.BASE+'[Shot 1] '))


def summary(manifest):
    rows = manifest['segments']
    clips = [dict(index=c['index'], frames=c['frames'], seconds=c['frames']/movie.FPS,
                  seed=c.get('seed'), revision=c.get('revision'), handoff=c.get('handoff'))
             for c in rows] if manifest['status'] == 'ready' else []
    return dict(id=manifest['id'], sid=manifest['sid'], library=manifest['library'],
                clips=clips, redraw=manifest.get('redraw'),
                native_size=manifest['engine']['size'], handoff=manifest['engine']['handoff'],
                status=manifest['status'], created=manifest['created'], stopped=manifest.get('stopped'),
                count=len(rows), seconds=sum(c['frames'] for c in rows) / movie.FPS, can_guide=can_guide(manifest),
                fresh_root=bool(rows and rows[0]['fresh_root']), result=manifest.get('result'),
                error=manifest.get('error'), interrupted=manifest.get('interrupted', False))


def promote(folder, source, name, *, digest=None):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    data = Path(source).read_bytes()
    actual = refresh.digest(data)
    if digest and actual != digest:
        raise ValueError('Recording input changed before archive')
    storage.atomic_bytes(path, data)
    return dict(file=name, sha256=actual)


def archive(folder, index, event, final, tail, payload, entry, character):
    """Keep the private recipe and input/output digests beside each published clip."""
    stem = f'{index:06d}'
    clip = {key: event[key] for key in ('sequence', 'revision', 'shot_version', 'character',
            'role', 'frames', 'audio', 'native_frames', 'director_prompt', 'segment_ready_at')}
    clip.update(index=index, fresh_root=index == 1, seed=payload['seed'], entry=entry,
                skip=event.get('skip_frames', 0), handoff=event.get('handoff_input', 'off'),
                **promote(folder, final, f'segments/{stem}.mp4'))
    if event.get('take_seconds'):
        clip.update({key: event[key] for key in ('take_seconds', 'segment_index', 'segment_count')})
    if event.get('replaces_revision') is not None:
        clip['replaces_revision'] = event['replaces_revision']
    recipe = dict(handoff.request_log(payload))
    if recipe.get('_prop_refs'):
        from . import prop_assets
        clip['prop_refs'] = [dict(row, picture=i, ref_mode='ref2va',
                                 asset=promote(folder, prop_assets.path(row['sha256']),
                                               f"references/{stem}-prop-{i}.png", digest=row['sha256']))
                             for i, row in enumerate(recipe['_prop_refs'], 1 + len(recipe.get('refs') or []))]
    # A split-history pulse reads a second, clean tail for denoising while
    # decoding the real parent. Bind it by digest, never by a session path.
    history = payload.get('_refresh')
    if history and history.get('scope'):
        state = recipe['_refresh']
        state['scope'] = history['scope']
        if history['n']:
            state.update(scheme=history.get('reanchor', 'current'), root_sha256=history['sha'])
            if history.get('near_sha') and not state['manual']:
                state['near_sha256'] = history['near_sha']
    parent = recipe.pop('_context', None)
    kind = recipe.get('_handoff')
    if index == 1 and (parent or recipe.get('first_frame') or recipe.get('_digest')
                       or (recipe.get('_anchor') or {}).get('mode') == 'apply'):
        raise ValueError('The opening shot inherited visual history')
    if kind in ('latent', 'video'):
        ext = 'safetensors' if kind == 'latent' else 'mp4'
        if parent:
            clip['input'] = promote(folder, parent, f'latents/{stem}.in.{ext}', digest=recipe['_digest'])
        marker = json.loads(tail.with_suffix('.handoff').read_bytes())
        clip['output'] = promote(folder, handoff.context_path(tail, kind),
                                 f'latents/{stem}.out.{ext}', digest=marker['sha256'])
    # A pack stays in the installed library. Never copy its portrait, voice or
    # resolved data URI into the recording. A later render checks its identity.
    if recipe.get('_cast_refs'):
        bindings = character_pack.check_references(recipe)
        clip['cast_packs'] = [
            dict(row, portrait_hash=refresh.digest(pack.portrait), voice_hash=refresh.digest(pack.voice))
            for row, pack in zip(recipe['_cast_refs'], bindings.portraits)]
    elif character.get('ref') and 'actors' not in ((event.get('director_prompt') or {}).get('state') or {}):
        clip['pack'] = dict(id=character['id'], portrait_hash=character['portrait_hash'],
                            voice_hash=refresh.digest(character['ref'].voice))
    if recipe.get('refs') and not (kind == 'video' and parent):
        refs = []
        for i, ref in enumerate(recipe['refs']):
            if ref.startswith('pack:'):
                refs.append(ref)
            else:
                refs.append(promote(folder, ref, f'references/{stem}-{i}.png'))
        recipe['refs'] = refs
    elif kind == 'video' and parent:
        recipe.pop('refs', None)
    for key, suffix in (('first_frame', 'first.png'), ('last_frame', 'last.png'), ('audio_file', 'audio.wav')):
        if recipe.get(key):
            recipe[key] = promote(folder, recipe[key], f'references/{stem}-{suffix}')
    clip['request'] = recipe
    return clip


class Archive:
    """All mutations run serially on the write side of the archive queue."""

    def __init__(self, folder, manifest):
        self.folder, self.manifest = folder, manifest
        self.path = folder / ('recording-' + manifest['id'] + '.mp4')
        self.join = None
        self.next_asset = len(manifest['segments'])
        self.replacement = []

    def save(self):
        storage.atomic_json(self.folder / 'manifest.json', self.manifest)
        return summary(self.manifest)

    def append(self, item):
        rows = self.manifest['segments']
        self.next_asset += 1
        clip = archive(self.folder, self.next_asset, *item)
        target = clip.get('replaces_revision')
        if target is not None and rows and rows[-1]['revision'] == target:
            # Keep the old join and manifest until every replacement window exists.
            if clip['segment_index'] == 1:
                self.replacement = []
            self.replacement.append(clip)
            if clip['segment_index'] < clip['segment_count']:
                return summary(self.manifest)
            if len(self.replacement) != clip['segment_count']:
                raise ValueError('Incomplete director replacement')
            prior = [c for c in rows if c['revision'] != target]
            for index, part in enumerate(self.replacement, len(prior)+1):
                part.update(index=index, fresh_root=index==1, media=movie.probe(self.folder / part['file']))
            rows = prior + self.replacement
            self.replacement = []
            if self.join:
                self.join.abort()
            self.join = movie.replay(self.folder, dict(segments=rows), self.path)
            self.manifest.update(segments=rows, first_sequence=rows[0]['sequence'], last_sequence=clip['sequence'])
            return self.save()
        clip.update(index=len(rows)+1, fresh_root=not rows)
        if not self.join:
            self.join = movie.StreamJoin(self.path)
        try:
            clip['media'] = self.join.append(self.folder / clip['file'], clip['frames'], clip['audio'] == 'none')
        except movie.Normalize:
            self.join.abort()
            clip['media'] = movie.probe(self.folder / clip['file'])
            self.join = movie.replay(self.folder, dict(segments=[*rows, clip]), self.path, transcode=True)
        rows.append(clip)
        self.manifest.update(first_sequence=rows[0]['sequence'], last_sequence=clip['sequence'],
                             fresh_root=True, status='recording')
        return self.save()

    def finish(self):
        doc = self.manifest
        doc.update(stopped=time.time(), status='joining')
        self.save()
        if doc['segments']:
            if not self.join:
                self.join = movie.replay(self.folder, doc, self.path)
            doc.update(result=self.join.finish(), status='ready')
        else:
            doc['status'] = 'empty'
        return self.save()

    def fail(self, exc):
        if self.join:
            self.join.abort()
        self.manifest.update(status='failed', stopped=time.time(), error=type(exc).__name__)
        return self.save()


class Take:
    """A single publication fence. A stop includes only the current admitted slot."""

    def __init__(self, root, s, owner):
        self.s, self.owner = s, owner
        self.id = uuid.uuid4().hex
        self.folder = root / self.id
        self.folder.mkdir(parents=True)
        record = director.load(s)
        manifest = dict(schema=1, id=self.id, sid=s.id, owner=owner, library=s.library,
                        created=time.time(), status='armed', character=record['preset'],
                        engine=snapshot(s), fresh_root=False, after_sequence=s.sequence, segments=[])
        self.archive = Archive(self.folder, manifest)
        self.info = self.archive.save()
        self.status = 'armed'
        self.boundary = asyncio.Event()
        self.record = reset_visuals(s, record)
        self.revision = s.revision
        self.last = s.sequence
        self.pending = None
        self.queue = asyncio.Queue()
        self.task = asyncio.create_task(self._write())
        s.recording = self

    def view(self):
        return dict(self.info, status=self.status, revision=self.revision)

    def roll(self, *, director_preview=False):
        if self.status != 'armed':
            return
        self.boundary.set()
        if self.s.revision != self.revision:
            # The latest typed direction during the drain owns the fresh root.
            # Its reply task is waiting at the same boundary.
            self.status = 'awaiting_input'
            return
        if getattr(self.s, 'performance_mode', None) == 'director':
            self.status = 'awaiting_input'
            # Only the explicit browser roll asks for a preview. A direct start
            # or a resumed connection must never generate an extra window.
            if director_preview:
                queue_root(self.s, dict(self.record, director_preview=True))
            return
        self.status = 'starting'
        self.pending = (self.revision, self.s.sequence + 1)
        self.s.track(self._prepare())

    async def _prepare(self):
        from . import lifecycle
        s = self.s
        try:
            await lifecycle.ensure(s)
            if s.recording is self and s.revision == self.revision and not s.closed:
                queue_root(s, self.record)
        except Exception as exc:
            self.end_work(self.revision)
            if s.revision == self.revision:
                s.emit('error', stage='recording_root', message=str(exc))

    def admit(self, revision, sequence):
        if (self.s.recording is self and self.status != 'stopping' and self.s.revision == revision
                and revision >= self.revision and sequence > self.last):
            self.pending = (revision, sequence)
            if self.status in ('armed', 'awaiting_input'):
                self.status = 'starting'

    def publish(self, event, final, tail, payload, entry, character):
        if self.pending != (event['revision'], event['sequence']) or self.s.revision != event['revision']:
            return
        self.pending = None
        self.last = event['sequence']
        self.queue.put_nowait((event, final, tail, payload, entry, character))
        if self.status == 'stopping':
            self.close()
        else:
            self.status = 'recording'

    def end_work(self, revision):
        if self.pending and self.pending[0] == revision:
            self.pending = None
            if self.status == 'stopping':
                self.close()
            elif self.status == 'starting':
                self.status = 'awaiting_input'

    def stop(self):
        if self.pending:
            self.status = 'stopping'
        else:
            self.close()

    def close(self):
        if self.s.recording is self:
            self.boundary.set()
            self.s.recording = None
            self.status = 'joining'
            self.queue.put_nowait(None)

    async def _write(self):
        try:
            while (item := await self.queue.get()) is not None:
                self.info = await asyncio.to_thread(self.archive.append, item)
            self.info = await asyncio.to_thread(self.archive.finish)
            self.status = self.info['status']
        except Exception as exc:
            LOG.exception('Cannot write recording %s', self.id)
            self.close()
            self.status = 'failed'
            self.info = dict(self.info, error=type(exc).__name__)
            try:
                self.info = await asyncio.to_thread(self.archive.fail, exc)
            except OSError:
                LOG.exception('Cannot save recording failure')
        finally:
            self.s.emit('recording_closed', recording=self.id, status=self.status)
