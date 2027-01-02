"""Offline replay from a sealed recording. Never borrow a running Tela listener."""

import asyncio
import contextlib
import json
import os
import re
import socket
import subprocess
import threading
import time

import httpx

from . import character_pack, director, engine, h3_prompt, handoff, loras, media, recordings, refresh, storage
from . import production_media as movie, render_profiles as models


class InvalidRecipe(ValueError):
    pass


class ChangedReference(ValueError):
    pass


class OfflineEngineError(RuntimeError):
    pass


def recorded_path(folder, asset):
    """Allow only a checksum-verified file under this take or this export."""
    if not isinstance(asset, dict):
        raise InvalidRecipe('Missing archive entry')
    path = (folder / asset['file']).resolve()
    if not path.is_relative_to(folder.resolve()) or not path.is_file():
        raise ChangedReference('Recording asset unavailable')
    if movie.sha256(path) != asset['sha256']:
        raise ChangedReference('Recording asset changed')
    return path


def check_pack(clip, spec, family):
    pack = clip.get('pack')
    if 'cast_packs' in clip or '_cast_refs' in spec:
        try:
            if pack or family != models.REF or not spec.get('_cast_refs'):
                raise ValueError
            bindings = character_pack.check_references(spec)
            expected = [dict(row, portrait_hash=refresh.digest(ref.portrait), voice_hash=refresh.digest(ref.voice))
                        for row, ref in zip(spec['_cast_refs'], bindings.portraits)]
            if expected != clip.get('cast_packs'):
                raise ValueError
        except (KeyError, TypeError, ValueError) as exc:
            raise ChangedReference('The recorded cast or reference material changed') from exc
        return
    if pack:
        actor = director.active_catalog().get(pack['id'], {})
        ref = actor.get('ref')
        if (family != models.REF or not ref or clip['character'] != pack['id']
                or refresh.digest(ref.portrait) != pack['portrait_hash']
                or refresh.digest(ref.voice) != pack['voice_hash']):
            raise ChangedReference('The installed character pack changed')
    if any(isinstance(value, str) for value in spec.get('refs', ())):
        if not pack or character_pack.portrait_id(spec) != pack['id'] or len(spec['refs']) != 1:
            raise ChangedReference('Reference belongs to a different character')
    if 'ref_audio' in spec and not pack:
        raise ChangedReference('No matching pack for voice')


def history_plan(clips, size):
    """Resolve recorded roots only within the same uninterrupted shot."""
    # Two-slot history uses the normal parent canvas at every size. Only
    # recorded seven-slot pulses require the second native conditioning input.
    plan, available = {}, {}
    previous = None
    for clip in clips:
        state = clip['request'].get('_refresh') or {}
        scope = state.get('scope')
        key = (clip.get('character'), scope)
        if key != previous or not scope or not clip.get('input') or state.get('age') == 0:
            available.clear()
        previous = key
        if not scope:
            continue
        if state.get('n') == 2 and state.get('scheme') == refresh.TWO:
            # A recording can begin after the shot's first generated tail.
            root = available.get(state.get('root_sha256'))
            if root:
                plan[clip['index']] = dict(root=root, near=None, mode=refresh.TWO)
        elif state.get('n') and (size == refresh.SPLIT_SIZE or state.get('n') == handoff.PREFIX_STEPS):
            mode = 'current' if state.get('manual') else state.get('scheme')
            root = available.get(state.get('root_sha256'))
            near = available.get(state.get('near_sha256'))
            if (state['n'] != handoff.PREFIX_STEPS or mode not in refresh.SCHEMES or not root
                    or ('near_sha256' in state and not near)):
                raise InvalidRecipe('Split history is missing or outside the recorded shot')
            plan[clip['index']] = dict(root=root, near=near, mode=mode)
        for item in [clip['output'], *clip.get('prior_outputs', [])]:
            available[item['sha256']] = clip['index']
    return plan


def history_read(plan, clip, folder, clips, saved):
    """Address the matching recorded or regenerated tail on the requested grid."""
    state = clip['request']['_refresh']

    def asset(index, key):
        source = clips[index - 1]
        item = source['output' if saved else 'tail']
        if saved and source.get('prior_outputs') and item['sha256'] != state[key]:
            item = next((old for old in source.get('prior_outputs', []) if old['sha256'] == state[key]), None)
        return str(recorded_path(folder, item)), item['sha256']

    root, sha = asset(plan['root'], 'root_sha256')
    data = dict(n=state['n'], age=state['age'], auto=state['automatic'],
                ticket=bool(state['manual']), root=root, sha=sha, reanchor=plan['mode'])
    if plan['near']:
        data['near'], data['near_sha'] = asset(plan['near'], 'near_sha256')
    return data


def recipe(clip, folder, profile, size, parent, continuity, opening=None):
    """Rebuild only model input. No saved filesystem paths go on the wire."""
    spec = clip['request']
    check_pack(clip, spec, profile.family)
    if spec.get('_handoff') != 'latent' or spec.get('audio') != clip['audio']:
        raise InvalidRecipe('Expected a native latent recording')
    if 'audio_file' in spec or spec['audio'] not in ('none', 'generate'):
        raise InvalidRecipe('Only generated H3 audio is supported')
    body = {k: spec[k] for k in ('prompt', 'seed', 'frames', 'audio', 'ref_audio', '_cast_refs',
                                 'prompt-neg', '_publish_frames', '_pose_view') if k in spec}
    body.update(_handoff='latent', size=size, cfg=1., steps=profile.steps,
                sampler='euler', crf=17, step_cache='off', ref_cache='off')
    if spec.get('_prop_refs') or clip.get('prop_refs'):
        from . import prop_assets
        props = spec.get('_prop_refs', [])
        saved = clip.get('prop_refs', [])
        if not props or not prop_assets.valid(props) or len(props) != len(saved) or profile.family != models.REF:
            raise ChangedReference('Missing recorded prop')
        for i, (row, entry) in enumerate(zip(props, saved), 1 + len(spec.get('refs') or [])):
            if (entry.get('picture') != i or entry.get('sha256') != row['sha256']
                    or entry.get('ref_mode') != 'ref2va'):
                raise ChangedReference('Prop reference changed')
            try:
                prop_assets.recover(row, recorded_path(folder, entry['asset']).read_bytes())
            except (KeyError, ValueError, OSError) as exc:
                raise ChangedReference('Prop reference changed') from exc
        body['_prop_refs'] = props
    if spec.get('refs'):
        body['refs'] = [item if isinstance(item, str) else str(recorded_path(folder, item))
                        for item in spec['refs']]
    if spec.get('first_frame'):
        body['first_frame'] = str(recorded_path(folder, spec['first_frame']))
    if continuity == 'guided' and clip['index'] == 1:
        if not opening or parent or profile.family != models.FL or clip.get('input') or body.get('refs'):
            raise InvalidRecipe('Incompatible opening frame')
        body['first_frame'] = str(recorded_path(*opening))
        # Keep the directed scene and camera. Only bind the actual first frame
        # for this standalone offline opening. Later windows use latent parents.
        text = body['prompt'].removeprefix(h3_prompt.BASE+'[Shot 1] ')
        header, text = h3_prompt.reference_header(dict(refs=[body['first_frame']], first_frame=True), text)
        header, text = h3_prompt.locate_camera(header, text)
        body['prompt'] = header + '[Shot 1] ' + text
    if clip.get('input'):
        if not parent or clip['fresh_root'] or spec.get('_digest') != clip['input']['sha256']:
            raise InvalidRecipe('Invalid latent link')
        if continuity == 'saved':
            if spec['size'] != size:
                raise InvalidRecipe('Saved latent grids require their native resolution')
            path = recorded_path(folder, clip['input'])
        else:
            path = recorded_path(*parent)
        handoff.read_tail(path.read_bytes(), size)
        body.update(_context=str(path), _digest=movie.sha256(path))
    elif spec.get('_digest') or clip['skip']:
        raise InvalidRecipe('Missing latent input')
    frames, skip = handoff.publication(body)
    if skip != clip['skip'] or (not clip['entry'] and frames != clip['frames']):
        raise InvalidRecipe('Publication window changed')
    return body


def free_port():
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        return listener.getsockname()[1]


def enough_vram():
    """Let an idle-but-resident Live model leave on its own schedule."""
    result = subprocess.run(['nvidia-smi', '-i', '0', '--query-gpu=memory.total,memory.free',
                             '--format=csv,noheader,nounits'], capture_output=True, text=True,
                            timeout=5, check=True)
    total, free = map(int, result.stdout.strip().split(','))
    return free >= min(19000, max(8192, total - 3072))


class Engine:
    def __init__(self, profile, folder):
        self.profile = profile
        self.spark = {k: profile.config()[k] for k in engine.SPARK_KEYS}
        self.port = free_port()
        self.url = f'http://127.0.0.1:{self.port}'
        self.log = folder / f'tela-{self.port}.log'
        self.child = None
        self.verified = False

    def check_profile(self, url, health):
        if not self.child or self.child.poll() is not None or self.url != url or not health.get('ready'):
            raise OfflineEngineError('Offline engine is not ready')
        if not self.verified:
            log = self.log.read_text(encoding='utf8', errors='replace')
            ready = 'tela serve: ready model=' + self.profile.base.name + ' '
            adapter = r'\bLoRAs\s+' + re.escape(self.profile.lora.stem) + r'\s+1(?:\.0+)?\s+fold\b'
            if ready not in log or not re.search(adapter, log):
                raise models.ProfileMismatch('Could not confirm the requested base and folded adapter')
            self.verified = True

    @contextlib.asynccontextmanager
    async def running(self):
        env = dict(os.environ, COMFYUI_MODELS=str(loras.MODELS))
        env.setdefault('TELA_MODELS', str(engine.ROOT / 'runtime/models'))
        env.pop('H3_VAE_DEPTH', None)
        decoder = engine.check_decoder(self.profile.config())
        if decoder:
            env['H3_VAE_DEPTH'] = str(decoder[1])
        # This synchronous spawn has no cancellation point between creating
        # the process and obtaining the only handle that can terminate it.
        args = await asyncio.to_thread(self.profile.args, self.port)
        with self.log.open('wb') as output:
            self.child = subprocess.Popen(args, cwd=engine.ROOT, env=env, stdin=subprocess.DEVNULL,
                                          stdout=output, stderr=output,
                                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            async with asyncio.timeout(max(engine.START_TIMEOUT, 240)):
                async with httpx.AsyncClient(timeout=2, trust_env=False) as client:
                    while True:
                        if self.child.poll() is not None:
                            raise OfflineEngineError('Offline Tela exited during startup')
                        try:
                            response = await client.get(self.url + '/health')
                            if response.is_success and response.json().get('ready'):
                                self.check_profile(self.url, response.json())
                                break
                        except httpx.TransportError:
                            pass
                        await asyncio.sleep(.25)
            yield self
        finally:
            if self.child.poll() is None:
                with contextlib.suppress(ProcessLookupError):
                    self.child.terminate()
            await asyncio.to_thread(self.child.wait, timeout=15)


class Replay:
    """Keep complete windows across preemption and discard the interrupted one."""

    def __init__(self, job, library):
        self.job = job
        self.library = library
        self.folder = job.source.parent
        self.options = job.doc['options']
        self.size = '%dx%d' % job.size
        self.shots = []
        self.render_seconds = 0.
        self.opening = None
        self.clips = []
        self.preview = None
        self.early = os.getenv('H3_EXPORT_EARLY_PREVIEW', '1') == '1'
        self.match_color = os.getenv('H3_EXPORT_COLOR', '1') == '1'
        self.history = os.getenv('H3_EXPORT_REANCHOR', '1') == '1'
        self.profile = self.selection()
        self.tmp = job.folder / 'work'
        self.tmp.mkdir()

    def selection(self):
        return models.selected(self.library, self.options['model'], self.options['steps'])

    def prepare_opening(self):
        import av
        doc = self.snapshot()
        if self.profile.family != models.FL or not recordings.can_guide(doc):
            raise InvalidRecipe('A text-only public opening is required')
        source = recorded_path(self.folder, doc['segments'][0])
        path = self.tmp/'opening.png'
        with av.open(str(source)) as video:
            frame = next(video.decode(video=0))
            picture = movie.fit(frame, *self.job.size)
            media.write_png(path, picture.to_ndarray(format='bgr24'))
        self.opening = self.tmp, dict(file=path.name, sha256=movie.sha256(path))
        self.job.doc['opening_sha256'] = self.opening[1]['sha256']

    def snapshot(self):
        doc = json.loads((self.folder / 'manifest.json').read_bytes())
        if (doc['id'] != self.job.doc['recording'] or doc['status'] != 'ready'
                or doc['library'] != self.library or doc['engine']['handoff'] != 'latent'
                or doc['result']['sha256'] != self.job.doc['source_sha256']
                or not doc['segments'] or not doc['segments'][0]['fresh_root']):
            raise InvalidRecipe('Missing sealed recording')
        previous = None
        for index, clip in enumerate(doc['segments'], 1):
            self.job.check()
            if index != clip['index'] or (previous and previous['sequence'] >= clip['sequence']):
                raise InvalidRecipe('Invalid segment order')
            if clip.get('input') and (not previous or clip['input']['sha256'] not in {
                    a['sha256'] for a in [previous['output'], *previous.get('prior_outputs', [])]}):
                raise InvalidRecipe('Missing parent in recording')
            previous = clip
        return doc

    async def verify(self):
        # Hash in a disk worker. Stop at the next 4 MiB boundary on a call.
        abort = threading.Event()

        def check():
            self.job.check()
            if abort.is_set():
                raise InterruptedError()
        task = asyncio.create_task(asyncio.to_thread(self.profile.verify, check))
        try:
            await asyncio.shield(task)
        finally:
            abort.set()
            await asyncio.gather(task, return_exceptions=True)

    async def generate(self):
        job = self.job
        if self.selection() != self.profile:
            raise models.WrongLibrary()
        job.doc.update(stage='checking', profile=self.profile.info())
        await self.verify()
        self.take = await asyncio.to_thread(self.snapshot)
        clips = self.take['segments']
        saved = self.options['continuity'] == 'saved'
        reads = history_plan(clips, self.size) if self.history else {}
        job.doc['split_reads'] = sorted(reads)
        keep = {}
        if not saved:
            for index, ref in reads.items():
                for number in (ref['root'], ref['near']):
                    if number:
                        keep[number] = index
        job.doc.update(stage='loading', total=len(clips), completed=len(self.shots))
        self.progress()
        if len(self.shots) == len(clips):
            return
        async with Engine(self.profile, job.folder).running() as gpu:
            job.doc['stage'] = 'generating'
            while len(self.shots) < len(clips):
                job.check()
                clip = clips[len(self.shots)]
                parent = (self.tmp, self.shots[-1]['tail']) if self.shots else None
                body = await asyncio.to_thread(recipe, clip, self.folder, self.profile,
                                               self.size, parent, self.options['continuity'], self.opening)
                index = clip['index']
                read = reads.get(index)
                if read:
                    body['_refresh'] = await asyncio.to_thread(
                        history_read, read, clip, self.folder if saved else self.tmp,
                        clips if saved else self.shots, saved)
                stem = f"{clip['index']:06d}"
                raw = self.tmp / (stem + '.mp4')
                tail = self.tmp / (stem + '.safetensors')
                started = time.monotonic()
                rendered = await media.render(gpu.url, body, raw, priority='offline',
                    session_id=job.id, timeout_s=900, offline=gpu)
                job.check()
                value = rendered['tail_bytes']
                handoff.read_tail(value, self.size)
                storage.atomic_bytes(tail, value)
                native = rendered['job']['tela']
                if native['steps'] != self.profile.steps:
                    raise models.ProfileMismatch('Wrong denoising step count')
                # Bound scratch use to one publisher and the next GPU window.
                # A call may preempt the new render without cancelling the
                # CPU encoder that owns the last complete window.
                await self.flush_preview()
                job.check()
                self.shots.append(dict(index=clip['index'], seed=body['seed'], raw=raw.name,
                    frames=body['frames'], skip=clip['skip'], steps=native['steps'],
                    parent_sha256=body.get('_digest'), tail=dict(file=tail.name, sha256=refresh.digest(value)),
                    elapsed_s=round(time.monotonic()-started, 3), job=rendered['job']['id']))
                if read:
                    condition = body['_refresh']
                    self.shots[-1]['history'] = dict(
                        **read, root_sha256=condition['sha'], near_sha256=condition.get('near_sha'))
                self.render_seconds += self.shots[-1]['elapsed_s']
                job.doc.update(completed=len(self.shots),
                               seconds_per_clip=round(self.render_seconds / len(self.shots), 2))
                self.progress()
                storage.atomic_json(job.folder / 'shots.json', self.shots)
                job.save()
                if self.early:
                    self.preview = asyncio.create_task(self.publish_one(clip, self.shots[-1]))
                # Keep an extra tail only until the last scheduled split read.
                expired = {index - 1}
                if read and not saved:
                    expired.update((read['root'], read['near']))
                for number in expired:
                    if number and keep.get(number, 0) <= index:
                        (self.tmp / self.shots[number - 1]['tail']['file']).unlink(missing_ok=True)

    def progress(self):
        self.job.update(8 * len(self.shots) + len(self.clips), 10 * len(self.take['segments']))

    async def flush_preview(self):
        if self.preview is not None:
            await asyncio.shield(self.preview)
            self.preview = None

    def encode(self, clip, shot):
        job = self.job
        volume = self.take['engine']['debug'].get('output_volume', 50)
        raw = self.tmp / shot['raw']
        path = job.folder / ('clip-' + raw.name)
        temp = storage.temporary(path)
        target = clip['frames'] if clip['entry'] or clip['skip'] or clip['frames'] == 100 else None
        # Publishers run in order. Keep one private grade state, reset on
        # independent openings, and never condition H3 with corrected pixels.
        state = self.tmp / 'color.npz'
        post = None
        if self.match_color and self.take['engine'].get('color', True):
            post = (state if clip.get('input') else None, state)
        job.check()
        try:
            published = media._publish_video(raw, temp, target=target, skip=clip['skip'], crf=17,
                                             post=post, entry=clip['entry'], offline_volume=volume)
            color = published.get('postprocess')
            if color and 'fallback' in color:
                state.unlink(missing_ok=True)
            info = movie.probe(temp)
            if ((info['width'], info['height']) != job.size or info['frames'] != clip['frames']
                    or (clip['audio'] == 'generate' and not info['audio'])):
                raise InvalidRecipe('Rendered window disagrees with requested timeline')
            job.check()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
        raw.unlink(missing_ok=True)
        return dict(file=path.name, frames=clip['frames'], audio=clip['audio'], sha256=movie.sha256(path),
                    color=color)

    async def publish_one(self, clip, shot):
        result = await asyncio.to_thread(self.encode, clip, shot)
        self.job.check()
        self.clips.append(result)
        self.job.doc['previews'] = len(self.clips)
        self.progress()
        self.job.save()

    async def publish(self):
        job = self.job
        await self.flush_preview()
        for i in range(len(self.clips), len(self.shots)):
            await self.publish_one(self.take['segments'][i], self.shots[i])
        if len(self.clips) != len(self.take['segments']):
            raise InvalidRecipe('Incomplete replay')
        job.check()
        job.doc['stage'] = 'joining'
        doc = dict(segments=self.clips)
        await asyncio.to_thread(storage.atomic_json, job.folder / 'clips.json', doc)
        await asyncio.to_thread(self.join, doc)

    def join(self, doc):
        job = self.job
        movie.replay(job.folder, doc, job.temp, check=job.check).finish()

    def clean(self):
        # Scratch filenames are created exclusively by this job.
        for path in self.tmp.iterdir():
            if path.is_file():
                path.unlink(missing_ok=True)
        self.tmp.rmdir()
