"""Replay a published recipe without advancing the turn queue."""
import asyncio
import json
from pathlib import Path
import re
import tempfile
import time

import httpx

from . import clip_refresh, director, engine, handoff, lifecycle, media, orientation, pipeline, postprocess, visuals, worldcam
from .gpu_guard import guard

RecipeError = clip_refresh.RecipeError


def source(s, token, version):
    from . import idle
    if match := re.fullmatch(r'speech:([1-9]\d{0,8})', token):
        seq = int(match[1])
        item = next((e for e in reversed(s.events) if e['event'] == 'segment'
                     and e.get('sequence') == seq and e.get('character') == s.cid
                     and e.get('shot_version') == version), None)
        if not item or seq <= s.visual_floor:
            raise RecipeError('stale_clip')
        original = destination = s.directory / f'{seq:04d}.mp4'
        path = original.with_suffix('.attempt0.h3.request.json')
    else:
        item = idle.cached(token, s.cid)
        if (not item or item['kind'] != 'h3idle' or item.get('version') != version
                or item.get('session') != (s.id if version else None)):
            raise RecipeError('stale_clip')
        original = idle.cache_dir(s.cid) / (token + '.mp4')
        path = original.with_suffix('.request.json')
        # Never replace a shared cache entry or mutate its conditioning parent.
        destination = s.directory / 'display-redraw.mp4'
    if any(p.is_symlink() or not p.is_file() for p in (path, original)):
        raise RecipeError('recipe_missing')
    payload = json.loads(path.read_bytes())
    if not isinstance(payload, dict) or not payload.get('prompt') or 'seed' not in payload:
        raise RecipeError('invalid_recipe')
    if payload['size'] != engine.size():
        raise RecipeError('grid_changed')
    previous_seed = payload['seed']
    if s.performance_mode == 'dialogue' and any(k in payload for k in
            ('_context', '_candidate', 'canvas', 'first_frame', 'last_frame', '_digest')):
        record = director.load(s)
        actor = record.get('guest') or director.active_catalog()[s.cid]
        root = clip_refresh.root_inputs(record, actor, payload)
        for key in ('_handoff', 'ref_audio', 'audio_file', 'audio_prompt'):
            if key in payload:
                root[key] = payload[key]
        # The continuation-only 141-frame window contains a frozen prefix.
        # Publish the original number of frames from a normal independent take.
        if payload['frames'] == 141 and payload.get('_context'):
            root['frames'] = 124
        payload = root
    for key in ('_refresh', '_anchor'):
        payload.pop(key, None)
    for key in ('_context', 'first_frame', 'last_frame', 'audio_file'):
        if payload.get(key) and not Path(payload[key]).is_file():
            raise RecipeError('reference_changed')
    orientation.prepare(payload)
    payload['seed'] = clip_refresh.new_seed(s, previous_seed)
    return item, payload, original, destination


async def publish(folder, payload, item, original):
    raw = folder / 'raw.mp4'
    video = folder / 'video.mp4'
    final = folder / 'clip.mp4'
    native, skip = handoff.publication(payload)
    frames = item['frames']
    fps = item.get('fps', media.FPS)
    post = postprocess.paths(payload, original.with_suffix('.tail.png'))
    if post:
        post = post[0], folder / 'redraw.soft.npz'
    # Match pipeline.publish: ordinary full-length windows require no retiming.
    entry = frames < native and not item.get('id')
    target = frames if entry or skip or frames == 100 or fps != media.FPS else None
    await pipeline.settle(asyncio.to_thread(media.publish_video, raw, video, target=target, fps=fps,
                          skip=skip, entry=entry, post=post, crf=payload.get('crf'),
                          encode_quality=payload.get('encode_quality')))
    # A fresh seed also changes generated audio. Preserve the actual original track,
    # including its timing, dialogue, voice and gain. Do not synthesize another line.
    await pipeline.settle(media.command(['ffmpeg', '-v', 'error', '-i', video, '-i', original,
                         '-map', '0:v:0', '-map', '1:a?', '-c', 'copy', '-movflags', '+faststart', final]))
    return final


async def run(s, token, version, obsolete, sessions, lock, tela, request):
    deadline = time.monotonic() + 330

    def busy():
        return (s.pending or s.playout.captures or s.api_waiting or s.redraw_pending
                or s.mode_cut_pending or s.root_pending or s.refreshing_idle
                or any(lifecycle.foreground(x) for x in sessions.values() if not x.closed))

    def cancelled():
        return obsolete() or time.monotonic() >= deadline or bool(busy())

    item, payload, original, destination = await asyncio.to_thread(source, s, token, version)
    seed = payload['seed']
    dialogue = s.performance_mode == 'dialogue'
    if dialogue:
        s.playout.yield_pending()
    s.emit('idle_refresh_queued', trigger='manual_redraw')
    s.emit('redraw_queued', clip=token, seed=seed, trigger='manual_redraw')
    with tempfile.TemporaryDirectory(dir=s.directory, prefix='redraw-') as work:
        folder = Path(work)
        while True:
            if obsolete() or await request.is_disconnected():
                raise RecipeError('stale_clip')
            if time.monotonic() >= deadline:
                raise RecipeError('failed')
            if not busy() and not lock.locked():
                await lifecycle.ensure(s)
                if not cancelled() and not lock.locked():
                    async with lock:
                        await guard.ensure()
                        if not cancelled():
                            s.emit('idle_refresh_started', trigger='manual_redraw')
                            s.emit('redraw_started', clip=token, seed=seed, trigger='manual_redraw')
                            s.emit('orientation_decision', source='redraw', **orientation.decision(payload))
                            try:
                                result = await media.render(tela, payload, folder / 'raw.mp4', cancelled=cancelled,
                                                            priority='dialogue' if dialogue else 'idle', session_id=s.id)
                                break
                            except media.Superseded:
                                if not cancelled():
                                    raise
            await asyncio.sleep(.15)
        final = await publish(folder, payload, item, original)
        if obsolete() or await request.is_disconnected():
            raise RecipeError('stale_clip')
        # Only the current speech endpoint may become the parent of future turns.
        # Older in-place replacements must not rewind a newer branch.
        root = None
        if dialogue and item.get('sequence') == s.sequence:
            record = director.load(s)
            from . import idle
            if idle.speech_parent(record, token):
                root = s.directory / f'{s.sequence:04d}.redraw-{seed}.tail.png'
                raw = folder / 'raw.mp4'
                await pipeline.settle(asyncio.to_thread(idle.tail, raw, root))
                kind = payload.get('_handoff')
                if kind and kind != 'off':
                    scope = worldcam.scope(s.cid, record['fields'])
                    await pipeline.settle(asyncio.to_thread(handoff.save, root, kind, raw, result,
                                                            payload['size'], None, scope))
                    # Future windows inherit only this take's new correction statistics.
                    soft = folder / 'redraw.soft.npz'
                    if kind == 'latent' and soft.is_file():
                        soft.replace(handoff.context_path(root, kind).with_suffix('.soft.npz'))
                if await request.is_disconnected() or obsolete() or director.load(s)['version'] != record['version']:
                    raise RecipeError('stale_clip')
        final.replace(destination)
        if root:
            previous = director.tail(record)
            record = visuals.clear_tail(s, record, force=True, notify=False, replacement=root, reason='manual_redraw')
            if previous and previous.parent == s.directory and '.redraw-' in previous.name:
                clip_refresh.clear_context(previous)
                clip_refresh.remove(previous)
    s.last_refresh_seed = seed
    s.emit('redraw_ready', clip=token, seed=seed, sequence=item.get('sequence'))
    url = (f"/api/sessions/{s.id}/segments/{item['sequence']}.mp4?revision={item['revision']}&seed={seed}"
           if item.get('sequence') else f'/media/{s.id}/{destination.name}?seed={seed}')
    response = dict(queued=True, seed=seed, clip=token, url=url, root_version=record['version'] if root else None)
    return response, item.get('duration', 0)


async def submit(s, body, attachment, sessions, lock, tela, request, reject):
    token = body.get('clip')
    if not isinstance(token, str) or not token:
        return reject('no_clip')
    revision, mode, cid = s.revision, s.mode_version, s.cid
    if body.get('revision') != revision:
        return reject('stale_clip')

    def obsolete():
        return (s.closed or s.attachment != attachment or s.revision != revision or s.mode_version != mode
                or s.cid != cid or lifecycle.switching or not lifecycle.current(s))

    if getattr(s, 'display_redraw', None):
        return dict(queued=True, pending=True)
    task = s.display_redraw = s.track(run(s, token, body.get('version'), obsolete, sessions, lock, tela, request))
    try:
        response, duration = await task
    except asyncio.CancelledError:
        if obsolete():
            return reject('stale_clip')
        raise
    except RecipeError as exc:
        return reject(str(exc), exc)
    except FileNotFoundError as exc:
        return reject('recipe_missing', exc)
    except (KeyError, TypeError, ValueError) as exc:
        return reject('invalid_recipe', exc)
    except (OSError, RuntimeError, httpx.HTTPError, TimeoutError, media.Superseded) as exc:
        return reject('failed', exc)
    finally:
        s.display_redraw = None
    if body.get('continuous', True) and not obsolete():
        from . import idle
        idle.resume_redraw(s, token, response['root_version'], duration)
    return response
