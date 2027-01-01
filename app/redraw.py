"""Non-destructive seed variants of sealed native recordings."""

import asyncio
import contextlib
import json
import os
from pathlib import Path
import shutil
import time

from . import (clip_refresh, engine, exports, gpu_guard, handoff, idle, media, offline_gpu,
               production_media as movie, recordings, refine, render_profiles, storage)


def selection(count, indices):
    if indices is None:
        return list(range(1, count + 1))
    if (not indices or any(type(i) is not int or not 1 <= i <= count for i in indices)
            or len(set(indices)) != len(indices)):
        raise ValueError('Select distinct one-based clip numbers')
    return sorted(indices)


class NativeProfile:
    """Cold start only. Launch the matching native profile on a private port."""

    def __init__(self, cfg, library):
        self.cfg = cfg
        profile = render_profiles.selected(library, engine.base_key(cfg), cfg['steps'])
        self.base, self.lora = profile.base, profile.lora
        enabled = [row for row in cfg['loras'] if row.get('enabled', True)]
        if (len(enabled) != 1 or Path(enabled[0]['path']) != self.lora
                or enabled[0]['strength'] != 1 or enabled[0]['mode'] != 'fold'
                or self.base != Path(engine.CHECKPOINT)):
            raise render_profiles.ProfileMismatch('Restore the native engine before redrawing')

    def config(self):
        return self.cfg

    def args(self, port):
        engine.check_assets(self.cfg)
        render_profiles.verify_local(self.cfg)
        return engine.serve_args(self.cfg, checkpoint=self.base, port=port,
                                 shift=self.cfg['shift'], lora_mode='fold')


def check_engine(snapshot):
    cfg = engine.public_config(engine.load())
    current = dict(cfg, profile=cfg['ref_mode'], size=engine.size(),
                   checkpoint=Path(engine.CHECKPOINT).name, handoff=handoff.mode(),
                   loras=[dict(row, path=Path(row['path']).name) for row in cfg['loras']])
    keys = ('profile', 'size', 'checkpoint', 'loras', 'handoff', 'shift', 'video_decoder',
            'vae_dec', 'vae_enc', 'dit_quant', 'text_quant', 'encode_cache', 'cuda_graph', *engine.SPARK_KEYS)
    if any(snapshot[k] != current[k] for k in keys if k in snapshot):
        raise render_profiles.ProfileMismatch('Restore the recorded engine settings')
    return cfg


def copy_assets(source, folder, clip):
    source = source.resolve()
    spec = clip['request']
    for asset in (clip, clip.get('input'), clip.get('output'), *clip.get('prior_outputs', []),
                  *(row['asset'] for row in clip.get('prop_refs', [])),
                  spec.get('first_frame'), spec.get('last_frame'), spec.get('audio_file'), *spec.get('refs', [])):
        if isinstance(asset, dict):
            path = refine.recorded_path(source, asset)
            relative = path.relative_to(source)
            if Path(asset['file']) != relative:
                raise refine.InvalidRecipe('Expected a relative archive file')
            recordings.promote(folder, path, relative.as_posix(), digest=asset['sha256'])


def anchor_input(folder, previous, anchor, chain):
    if anchor['mode'] == 'capture':
        return dict(reference=None, strength=anchor['strength'])
    # Partial redraws can replace the capture. Match the original statistics
    # even across multiple edits, while a full redraw follows the new capture.
    for clip in reversed(previous):
        if (clip['request'].get('_anchor') or {}).get('mode') != 'capture':
            continue
        assets = [clip['output']]
        if not chain:
            assets.extend(clip.get('prior_outputs', []))
        for asset in assets:
            path = refine.recorded_path(folder, asset)
            value = handoff.anchor_reference(path.read_bytes())
            result = dict(reference=value, strength=anchor['strength'])
            if chain or handoff.request_log(dict(_anchor=result))['_anchor'] == anchor:
                return result
        break
    raise refine.InvalidRecipe('Missing anchor capture')


def request(folder, clips, clip, family, reads, chain):
    """Rebind private archive assets. Never turn a reference image into a cut or a parent."""
    spec = clip['request']
    refine.check_pack(clip, spec, family)
    index = clip['index']
    parent = clips[index - 2] if index > 1 else None
    if spec.get('audio') != clip['audio'] or any(k in spec for k in ('_context', '_candidate', 'canvas')):
        raise refine.InvalidRecipe('Invalid archived request')
    if clip.get('handoff') == 'first_frame':
        if not parent or not spec.get('first_frame'):
            raise refine.InvalidRecipe('Missing first frame')
        if chain:
            path = folder / f'references/{index:06d}-first.png'
            idle.tail(refine.recorded_path(folder, parent), path)
            spec['first_frame'] = dict(file=path.relative_to(folder).as_posix(), sha256=movie.sha256(path))
    body = dict(spec)
    for key in ('first_frame', 'last_frame', 'audio_file'):
        if spec.get(key):
            body[key] = str(refine.recorded_path(folder, spec[key]))
    if spec.get('refs'):
        body['refs'] = [ref if isinstance(ref, str) else str(refine.recorded_path(folder, ref))
                        for ref in spec['refs']]
    if clip.get('input'):
        if not parent or spec.get('_digest') != clip['input']['sha256']:
            raise refine.InvalidRecipe('Missing context')
        if chain:
            asset = parent['output']
            clip['input'] = recordings.promote(folder, refine.recorded_path(folder, asset),
                                                clip['input']['file'], digest=asset['sha256'])
            spec['_digest'] = body['_digest'] = asset['sha256']
        body['_context'] = str(refine.recorded_path(folder, clip['input']))
    elif spec.get('_digest') or clip.get('skip'):
        raise refine.InvalidRecipe('Missing context')
    state = body.pop('_refresh', None)
    if state and state['n'] and index in reads:
        read = reads[index]
        if chain:
            for key in ('root', 'near'):
                if read[key]:
                    state[key + '_sha256'] = clips[read[key] - 1]['output']['sha256']
        body['_refresh'] = refine.history_read(read, clip, folder, clips, True)
    anchor = spec.get('_anchor')
    if anchor:
        body['_anchor'] = anchor_input(folder, clips[:index - 1], anchor, chain)
        spec['_anchor'] = handoff.request_log(body)['_anchor']
    frames, skip = handoff.publication(body)
    if skip != clip['skip'] or (not clip['entry'] and frames != clip['frames']):
        raise refine.InvalidRecipe('Publication window changed')
    return body


class Redraw(exports.Export):
    """Stage a complete independent recording, then publish it with one rename."""

    def __init__(self, studio, row, indices, identity):
        super().__init__(studio.redraws.root, studio.source(row['id']), row,
                         dict(mode='redraw', preset='source', indices=indices))
        self.studio, self.identity = studio, identity
        self.count = row['count']
        self.indices = indices
        self.previous_seeds = {s['seed'] for job in row['redraws'] for s in job.get('seeds', [])}
        self.stage = self.folder / 'candidate'
        self.cpu = None
        self.doc.update(total=len(indices), completed=0, seeds=[])

    def prepare(self):
        source = self.source.parent
        take = json.loads((source / 'manifest.json').read_bytes())
        if (take['status'] != 'ready' or take['id'] != self.doc['recording']
                or take['owner'] != self.identity or take['library'] != self.library
                or take['result'] != self.meta or movie.sha256(self.source) != self.doc['source_sha256']):
            raise refine.InvalidRecipe('Source recording changed')
        clips = take['segments']
        if len(clips) != self.count or sum(c['frames'] for c in clips) != self.meta['frames']:
            raise refine.InvalidRecipe('Recording timeline changed')
        self.chain = self.indices == selection(len(clips), None)
        self.stage.mkdir()
        self.reads = refine.history_plan(clips, take['engine']['size'])
        avoid = self.previous_seeds | {c['seed'] for c in clips}
        seeds = []
        for i, clip in enumerate(clips, 1):
            self.check()
            if (clip['index'] != i or clip['seed'] != clip['request']['seed']
                    or (i > 1 and clip['sequence'] <= clips[i - 2]['sequence'])):
                raise refine.InvalidRecipe('Invalid timeline')
            if self.chain:
                clip.pop('prior_outputs', None)
            copy_assets(source, self.stage, clip)
            if i in self.indices:
                seed = clip_refresh.random_seed(avoid)
                avoid.add(seed)
                change = dict(index=i, previous_seed=clip['seed'], seed=seed)
                seeds.append(change)
                clip['redraw'] = dict(change, source=take['id'], source_sha256=clip['sha256'])
                clip['seed'] = clip['request']['seed'] = seed
        lineage = dict(source=take['id'], indices=self.indices, chain=self.chain, accepted=False)
        take.update(id=self.id, redraw=lineage, created=self.doc['created'])
        self.take = take
        self.doc['seeds'] = seeds
        self.save()

    def enough(self):
        health = engine.health(1)
        self.warm = bool(health and health.get('ready'))
        if self.warm:
            if health.get('jobs_in_progress') or health.get('jobs_queued'):
                return False
            metrics = gpu_guard.device_metrics() if os.name == 'nt' else None
            return not gpu_guard.pressure(dict(tela_free_mb=health.get('vram_free_mb'),
                                               driver_free_mb=metrics[2]-metrics[1] if metrics else None,
                                               degraded_reason=health.get('residency', {}).get('degraded_reason')))
        if health:
            return False
        if os.getenv('H3_WEB_ONLY') == '1':
            raise refine.OfflineEngineError('Native engine unavailable in web-only mode')
        return refine.enough_vram()

    async def generate(self):
        snapshot = self.take['engine']
        cfg = await asyncio.to_thread(check_engine, snapshot)
        clips = self.take['segments']
        async with contextlib.AsyncExitStack() as stack:
            if os.name == 'nt':
                stack.enter_context(offline_gpu.worker_scope())
            gpu = None
            if not self.warm:
                self.doc['stage'] = 'loading'
                gpu = await stack.enter_async_context(
                    refine.Engine(NativeProfile(cfg, self.library), self.folder).running())
            for index in self.indices:
                self.check()
                clip = clips[index - 1]
                self.doc.update(stage='generating', current=index)
                body = await self.disk(request, self.stage, clips, clip, snapshot['profile'], self.reads, self.chain)
                self.check()
                raw = self.folder / f'{index:06d}.mp4'
                start = time.monotonic()
                result = await media.render(gpu.url if gpu else engine.URL, body, raw, priority='offline',
                                            session_id=self.id, timeout_s=900, offline=gpu)
                self.check()
                first = clip['request'].get('first_frame') or {}
                clip['redraw'].update(job=result['job']['id'], render_s=round(time.monotonic()-start, 3),
                                      input_sha256=body.get('_digest') or first.get('sha256'))
                self.doc['stage'] = 'encoding'
                await self.disk(self.publish_clip, clip, raw, result)
                self.doc['completed'] += 1
                self.update(self.doc['completed'], len(self.indices)+1)
                self.save()

    async def disk(self, fn, *args):
        # A preemption must release the GPU lock without racing scratch cleanup.
        self.cpu = asyncio.create_task(asyncio.to_thread(fn, *args))
        return await asyncio.shield(self.cpu)

    def publish_clip(self, clip, raw, result):
        spec, snapshot = clip['request'], self.take['engine']
        path = refine.recorded_path(self.stage, clip)
        target = clip['frames'] if clip['skip'] or clip['entry'] or clip['frames'] == 100 else None
        color = self.folder / 'color.npz'
        post = None
        if snapshot['color'] and spec.get('_handoff') == 'latent':
            post = (color if self.chain and clip.get('input') else None, color)
        published = media._publish_video(raw, path, target=target, skip=clip['skip'], entry=clip['entry'],
                                         post=post, crf=spec['crf'], encode_quality=spec.get('encode_quality'),
                                         offline_volume=snapshot['debug'].get('output_volume', 50), native_replay=True)
        if 'fallback' in published.get('postprocess', {}):
            color.unlink(missing_ok=True)
        meta = movie.probe(path)
        if (meta['frames'] != clip['frames'] or (clip['audio'] != 'none' and not meta['audio'])
                or any(meta[k] != clip['media'][k] for k in ('width', 'height'))):
            raise refine.InvalidRecipe('Changed clip geometry or missing audio')
        clip.update(media=meta, sha256=movie.sha256(path), segment_ready_at=time.time())
        if clip.get('output'):
            old = clip['output']
            tail = refine.recorded_path(self.stage, old)
            if not self.chain:
                # Unchanged successors still own their original inputs and split reads.
                saved = recordings.promote(self.stage, tail, 'latents/' + old['sha256'] + tail.suffix)
                if saved not in clip.setdefault('prior_outputs', []):
                    clip['prior_outputs'].append(saved)
            if spec['_handoff'] == 'latent':
                handoff.read_tail(result['tail_bytes'], spec['size'])
                storage.atomic_bytes(tail, result['tail_bytes'])
            else:
                handoff.video_tail(raw, tail)
            clip['output'] = dict(file=old['file'], sha256=movie.sha256(tail))
        raw.unlink()

    async def _encode(self, busy):
        self.doc.update(started=time.time(), status='running', stage='checking')
        await asyncio.to_thread(self.prepare)
        while True:
            try:
                await self._gpu(busy, self.generate, enough=self.enough, shared_engine=True)
                break
            except offline_gpu.YieldGPU:
                # The cross-process offline mutex was held before the first render.
                self.doc.update(status='waiting', stage='offlineBusy')
                await asyncio.sleep(1)
        self.check()
        self.doc['stage'] = 'joining'
        await asyncio.to_thread(self.join)

    def join(self):
        result = movie.replay(self.stage, self.take, self.temp, check=self.check).finish()
        self.take.update(status='ready', stopped=time.time(), result=result)
        storage.atomic_json(self.stage / 'manifest.json', self.take)

    def promote(self):
        summary = recordings.summary(self.take)
        self.temp.rename(self.stage / f'recording-{self.id}.mp4')
        self.stage.rename(self.studio.recordings / self.id)
        self.studio.catalog[self.id] = self.identity, summary
        self.doc.update(candidate=self.id, accepted=False)

    async def run(self, lock, busy):
        try:
            await super().run(lock, busy)
        finally:
            if self.cpu:
                await asyncio.gather(self.cpu, return_exceptions=True)
            await asyncio.to_thread(self.cleanup)

    def cleanup(self):
        if self.stage.exists():
            shutil.rmtree(self.stage)
        for pattern in ('*.mp4', '*.npz', '*.submitted.json'):
            for path in self.folder.glob(pattern):
                path.unlink(missing_ok=True)
