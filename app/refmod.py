"""Private, opt-in wire substitution for the pinned local Tela split build."""
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path

from . import config

SPLIT_SHA256 = '34e0a408d4886678dc13fd4034fe3ce80893728a64ef1093146eb219643ed5c9'
SIZE = '384x640'
MAX_IMAGES = 8
MAX_BYTES = 4 * 1024 * 1024
# Raw standalone audio is cropped to the rounded native duration at 24 fps.
WINDOWS = {100: 107, 107: 107, 124: 124, 141: 141}


def directory():
    root = Path(os.environ.get('TELA_MODELS', ''))
    if not root.is_absolute():
        raise ValueError('Set TELA_MODELS to an absolute private model directory')
    root = root.resolve()
    path = root / 'refmods'
    # The entire release runtime is served by Web. Never cache inside the release.
    if path.resolve() != path or path.is_relative_to(config.ROOT.resolve()):
        raise ValueError('Use an external, private refmods directory')
    return path


@lru_cache(maxsize=4)
def _binary_digest(path, size, mtime):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def compatible(path):
    info = path.stat()
    return _binary_digest(path, info.st_size, info.st_mtime_ns) == SPLIT_SHA256


def recipe(cid, pack, frames):
    if not pack.refmod_available:
        raise ValueError('Invalid optional reference set')
    if pack.stack:
        # Visual only. Raw timbre remains duration-aware in Tela.
        return dict(revision=2, character=cid, inputs=pack.refmod_hashes, native_frames=0,
                    size=SIZE, source='stack', dtype='f16', tela_sha256=SPLIT_SHA256)
    return dict(revision=1, character=cid, inputs=pack.refmod_hashes, native_frames=frames,
                size=SIZE, vae_enc='int8', dtype='f32', tela_sha256=SPLIT_SHA256)


def identifier(spec):
    key = json.dumps(spec, sort_keys=True, separators=(',', ':')).encode()
    return 'h3-' + hashlib.sha256(key).hexdigest()


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError('Duplicate RefMod field')
    return fields


def validate(data, name, voice, images=1, *, stack=False):
    """Accept native ordered pictures plus optional final voice, or one pinned identity stack."""
    if len(data) > MAX_BYTES or not 1 <= images <= MAX_IMAGES:
        raise ValueError('Unexpected RefMod size')
    length = int.from_bytes(data[:8], 'little')
    if not 0 < length <= 65536 or 8 + length >= len(data):
        raise ValueError('Invalid RefMod header length')
    header = json.loads(data[8:8+length], object_pairs_hook=unique_fields)
    meta = json.loads(header.pop('__metadata__')['refmod_meta'], object_pairs_hook=unique_fields)
    count = images + int(voice)
    bundle = count > 1
    if type(meta['_format_version']) is not int or meta['_format_version'] != (5 if bundle else 4):
        raise ValueError('Unexpected RefMod version')
    if stack:
        # The exporter owns the internal label. The recipe pins every byte instead.
        if (bundle or not isinstance(meta['name'], str) or not meta['name'].strip()
                or meta['kind'] != 'video' or meta['source'] != 'stack'
                or meta['concept_type'] != 'identity' or meta['mode'] != 'encode'
                or not meta['pool'].startswith('full-res ') or 'members' in meta):
            raise ValueError('Expected a Full Reference identity stack')
    elif meta['name'] != name or (bundle and meta['kind'] != 'bundle'):
        raise ValueError('Unexpected RefMod name or kind')
    members = meta['members'] if bundle else [meta]
    keys = [f'ref_{i}' for i in range(count)] if bundle else ['latent']
    if set(header) != set(keys) or not isinstance(members, list) or len(members) != count:
        raise ValueError('Unexpected RefMod members')
    offset = 0
    for index, key in enumerate(keys):
        item, tensor = members[index], header[key]
        shape = tensor['shape']
        if (tensor['dtype'] != ('F16' if stack else 'F32') or not isinstance(shape, list)
                or not all(type(n) is int and 0 < n <= 4096 for n in shape)):
            raise ValueError('Unexpected RefMod tensor')
        if stack:
            if (len(shape) != 5 or shape[:2] != [1, 24] or shape[2] > MAX_IMAGES
                    or shape[3] % 2 or shape[4] % 2 or math.prod(shape[2:]) > 4 * 10240
                    or shape[2:] != [meta['latent_t'], meta['latent_h'], meta['latent_w']]):
                raise ValueError('Unexpected stack dimensions')
        elif index < images:
            if (item['kind'] != 'image' or len(shape) != 5 or shape[:3] != [1, 24, 1]
                    or shape[3] % 2 or shape[4] % 2):
                raise ValueError('Expected one still image')
        elif item['kind'] != 'audio' or len(shape) != 4 or shape[:3] != [1, 32, 2]:
            raise ValueError('Expected one voice')
        end = offset + (2 if stack else 4) * math.prod(shape)
        if tensor['data_offsets'] != [offset, end] or not all(type(n) is int for n in tensor['data_offsets']):
            raise ValueError('Invalid RefMod tensor offsets')
        offset = end
    if offset + length + 8 != len(data):
        raise ValueError('Incorrect RefMod length')


def read_artifact(path, spec):
    with path.open('rb') as stream:
        data = stream.read(MAX_BYTES + 1)
    inputs = spec['inputs']
    stack = spec.get('source') == 'stack'
    validate(data, identifier(spec), bool(spec['native_frames']),
             1 + len(inputs.get('extra_images', [])), stack=stack)
    digest = hashlib.sha256(data).hexdigest()
    if stack and digest != inputs['stack']:
        raise ValueError('Stack does not match the configured source')
    return digest


def lookup(folder, spec):
    name = identifier(spec)
    path = folder / (name + '.safetensors')
    sidecar = path.with_suffix('.manifest.json')
    if path.resolve() != path or sidecar.resolve() != sidecar or sidecar.stat().st_size > 4096:
        return None
    saved = json.loads(sidecar.read_bytes(), object_pairs_hook=unique_fields)
    if saved['recipe'] == spec and saved['sha256'] == read_artifact(path, spec):
        return name


def select(payload, pack):
    from . import character_pack, engine
    if (os.getenv('H3_REFMOD') != '1' or not engine.REF2VA or not pack.refmod_available
            or engine.active_vae_enc != 'int8'
            or payload.get('size') != SIZE or payload.get('first_frame') or payload.get('last_frame')):
        return None
    frames = WINDOWS.get(payload.get('frames')) if payload.get('ref_audio') and not pack.stack else 0
    if frames is None:
        return None
    try:
        # A late environment change must not expose native resolution logs under /media.
        if engine.LOG.resolve().is_relative_to((engine.ROOT / 'runtime').resolve()):
            return None
        if compatible(engine.TELA):
            return lookup(directory(), recipe(character_pack.portrait_id(payload), pack, frames))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, OverflowError):
        # Optional private cache. Never send its validation errors to Web or the director.
        return None
