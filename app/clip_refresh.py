"""Replay a published silent clip from its recipe, with no temporal inputs."""
import json
import logging
import re
import secrets
from typing import Callable, NamedTuple

from . import character_pack, engine, h3_prompt, handoff, latent, media, refresh


class RecipeError(ValueError):
    pass


class SpeechClip(ValueError):
    pass


class Clip(NamedTuple):
    token: str
    payload: dict
    beat: str
    frames: int
    fps: int
    obsolete: Callable[[], bool] | None


def recipe(s, record, actor, token, obsolete):
    from . import idle
    version = record['version']
    if not isinstance(token, str) or not token:
        raise RecipeError('no_clip')
    if idle.speech_parent(record, token):
        seq = int(token[7:])
        item = next((e for e in reversed(s.events) if e['event'] == 'segment'
                     and e.get('sequence') == seq and e.get('shot_version') == version
                     and e.get('character') == s.cid), None)
        if not item or seq <= s.visual_floor:
            raise RecipeError('stale_clip')
        if item.get('audio') != 'none' or item.get('text'):
            raise SpeechClip()
        path = s.directory / f'{seq:04d}.attempt0.h3.request.json'
    else:
        item = idle.cached(token, s.cid)
        if (not item or item.get('kind') != 'h3idle' or item.get('version') != version
                or item.get('session') != (s.id if version else None)
                or item.get('shot_scope') != refresh.scope(s.cid, record['fields'])
                or (s.displayed and s.displayed != token)):
            raise RecipeError('stale_clip')
        if item.get('audible') is not False:
            raise SpeechClip()
        path = idle.cache_dir(s.cid) / (token + '.request.json')
    if path.is_symlink():
        raise RecipeError('recipe_missing')
    saved = json.loads(path.read_bytes())
    if saved['audio'] != 'none' or '<d>' in saved['prompt']:
        raise SpeechClip()
    if saved['size'] != engine.size() or item.get('size',saved['size']) != saved['size']:
        raise RecipeError('grid_changed')
    frames, fps = item['frames'], item.get('fps', media.FPS)
    native = saved['frames']
    if not (fps == media.FPS and (native == frames or (native, frames) in handoff.WINDOWS.values()
                                 or (native in (124, 141) and 72 <= frames <= 119))
            or (native, frames, fps) in (handoff.IDLE_WINDOW, handoff.CONTINUOUS_WINDOW, handoff.FIRST_WINDOW)):
        raise RecipeError('geometry')

    payload = root_inputs(record, actor, saved)
    return Clip(token, dict(payload, seed=new_seed(s, saved['seed'])), item.get('beat', 'silent'), frames, fps, obsolete)


def root_inputs(record, actor, saved):
    from . import idle
    # Rebind references from the active catalogue. Saved request paths may
    # point to a predecessor PNG, a previous video, or an old latent canvas.
    keys = {'prompt', 'audio', 'size', 'frames', *engine.DEBUG_KEYS, *engine.SPARK_KEYS}
    payload = {k: v for k, v in saved.items() if k in keys}
    props = record['fields'].get('prop_refs')
    pose = record['fields'].get('pose_view')
    if pose or saved.get('_pose_view'):
        if not pose or saved.get('_pose_view', {}).get('state') != pose:
            raise RecipeError('reference_changed')
        payload['_pose_view'] = saved['_pose_view']
    if props or saved.get('_prop_refs'):
        from . import prop_assets
        if not engine.REF2VA or saved.get('_prop_refs') != props or not prop_assets.valid(props):
            raise RecipeError('reference_changed')
        try:
            for row in props:
                prop_assets.read(row)
        except (OSError, ValueError) as exc:
            raise RecipeError('reference_changed') from exc
        payload['_prop_refs'] = props
    if saved.get('_cast_refs'):
        character_pack.bind_cast(payload, actor, dict(fields=record['fields']))
        if any(payload.get(k) != saved.get(k) for k in ('refs', '_cast_refs')):
            raise RecipeError('reference_changed')
    elif actor.get('ref'):
        portrait = character_pack.portrait_ref(actor)
        if saved.get('refs') == [portrait]:
            payload['refs'] = [portrait]
        elif not actor.get('temporary') or saved.get('refs'):
            raise RecipeError('reference_changed')
        if actor.get('temporary') and saved.get('last_frame'):
            photo = idle.talk_photo_anchor(record, record['preset'], actor, enabled=True)
            if not photo or saved.get('first_frame') != str(photo) or saved['last_frame'] != str(photo):
                raise RecipeError('reference_changed')
            payload.update(first_frame=str(photo), last_frame=str(photo))
    elif not record['fields'].get('world') and actor.get('image'):
        image = latent.portrait_path(idle.ROOT / 'characters/images' / actor['image'])
        payload['refs'] = [str(image)]
        if saved.get('first_frame'):
            payload['first_frame'] = str(image)
        if saved.get('_context') and h3_prompt.structured(saved['prompt']):
            # A latent continuation has no picture slot. Rebuild only its
            # reference header, preserving the saved visual direction.
            windows = []
            for window in saved['prompt'].split(h3_prompt.WINDOW):
                body = window.partition(h3_prompt.DETAIL)[2] or window.removeprefix(h3_prompt.BASE)
                body = body.replace('Continue from <Video 1>. ', '').replace('<Video 1>', '<Picture 1>')
                header, body = h3_prompt.reference_header(payload, body)
                header, body = h3_prompt.locate_camera(header, body)
                windows.append(header + body)
            payload['prompt'] = h3_prompt.WINDOW.join(windows)
        else:
            payload['prompt'] = payload['prompt'].replace('<Video 1>', '<Picture 1>')
    elif saved.get('_handoff') == 'video' and saved.get('_context') and saved.get('refs') == [saved['_context']]:
        payload['prompt'] = payload['prompt'].replace('Continue from <Video 1>. ', '').replace('<Video 1>', 'the scene')
    elif saved.get('refs') or saved.get('first_frame'):
        raise RecipeError('reference_changed')

    payload.update(crf=saved.get('crf', engine.DEFAULT_CRF))
    return payload


def new_seed(s, previous):
    return random_seed({previous, s.seed, s.last_refresh_seed, s.last_segment_seed})


def random_seed(avoid):
    seed = secrets.randbelow(1 << 31)
    while seed in avoid:
        seed = (seed + 1) % (1 << 31)
    return seed


def remove(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        logging.getLogger(__name__).warning('Retired visual file still in use')


def retire_video(directory, key):
    if re.fullmatch('[0-9a-f]{24}', key):
        for suffix in ('.json', '.mp4', '.request.json'):
            remove(directory / (key + suffix))


def purge(sid, session_dir, directory, displayed, version):
    """Only generated session-owned files. Keep the playing MP4 until replacement ACK."""
    if directory.is_symlink() or session_dir.is_symlink():
        return
    for path in directory.glob('*.json'):
        key = path.stem
        if not re.fullmatch('[0-9a-f]{24}', key) or path.is_symlink():
            continue
        try:
            item = json.loads(path.read_bytes())
            if (not isinstance(item, dict) or item.get('session') != sid or item.get('id') != key
                    or item.get('kind') != 'h3idle' or item['version'] > version):
                continue
        except (OSError, ValueError, KeyError, TypeError):
            continue
        tail = directory / (key + '.tail.png')
        clear_context(tail)
        remove(tail)
        for suffix in ('.raw.mp4', '.raw.submitted.json'):
            remove(directory / (key + suffix))
        if key != displayed:
            retire_video(directory, key)
    # Speech media, its diagnostics and recordings are durable. Only its
    # derived context is invalidated. The new root never uses its tail.
    for derived in session_dir.glob('*.tail.*'):
        if re.fullmatch(r'\d+(?:\.redraw-\d+)?\.tail\.(png|handoff)', derived.name):
            tail = derived.with_suffix('.png')
            clear_context(tail)
            remove(tail)


def clear_context(tail):
    if tail.is_symlink():
        return
    remove(tail.with_suffix('.handoff'))
    for kind in ('latent', 'video'):
        path = handoff.context_path(tail, kind)
        remove(path)
        remove(path.with_suffix('.soft.npz'))
