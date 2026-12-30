"""CPU-only incremental discovery for the supported pruned H3 int8 layout."""
from functools import lru_cache
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import threading

from . import loras, storage

VERSION = 1
FLOAT = ('BF16', 'F16', 'F32')
WIDTH = dict(BF16=2, F16=2, F32=4, I8=1, U8=1)


def identity(path):
    return os.path.normcase(os.path.abspath(path))


def token(path):
    return hashlib.sha256(identity(path).encode()).hexdigest()[:32]


def layout(quantized_refiner=False):
    specs = {}

    def linear(name, out, channels):
        specs[name + '.weight'] = (FLOAT, [out, channels])
        specs[name + '.bias'] = (FLOAT, [out])

    specs['adaln_t_table'] = (FLOAT, [1025, 8])
    specs['rope.inv_freq'] = (FLOAT, [16])
    specs['final_layer.norm.weight'] = (FLOAT, [5376])
    specs['token_refiner.final_norm.weight'] = (FLOAT, [5376])
    linear('audio_patch_proj', 5376, 32)
    linear('video_patch_proj', 5376, 96)
    linear('condition_proj', 5376, 5120)
    linear('final_layer.adaln_proj.linear', 10752, 8)
    linear('final_layer.audio_out', 32, 5376)
    linear('final_layer.video_out', 96, 5376)
    for refiner in (False, True):
        for i in range(2 if refiner else 50):
            prefix = ('token_refiner.' if refiner else '') + f'blocks.{i}.'
            if not refiner:
                linear(prefix + 'adaln_proj.linear', 96768, 8)
            for key, dim in [('attn.k_norm', 128), ('attn.q_norm', 128), ('norm1', 5376), ('norm2', 5376)]:
                specs[prefix + key + '.weight'] = (FLOAT, [dim])
            for key, out, channels in [('attn.out_proj', 5376, 7168), ('attn.qkv_proj', 21504, 5376),
                                       ('mlp.fc1', 28672, 5376), ('mlp.fc2', 5376, 14336)]:
                quantized = not refiner or quantized_refiner
                specs[prefix + key + '.weight'] = (('I8',) if quantized else FLOAT, [out, channels])
                if quantized:
                    specs[prefix + key + '.weight_scale'] = (FLOAT, [out, 1])
                    specs[prefix + key + '.comfy_quant'] = (('U8',), None)
    return specs


SPECS = layout()
QUANTIZED_REFINER = layout(True)


def validate(tensors, length):
    if 'adaln_t_table' not in tensors:
        raise ValueError('Not a supported H3 checkpoint')
    spans = []
    specs = QUANTIZED_REFINER if 'token_refiner.blocks.0.attn.out_proj.comfy_quant' in tensors else SPECS
    for name, (allowed, shape) in specs.items():
        entry = tensors.get(name)
        if not isinstance(entry, dict):
            raise ValueError('Missing tensor ' + name)
        dtype, dims = entry.get('dtype'), entry.get('shape')
        if dtype not in allowed:
            raise ValueError('Unsupported dtype for ' + name)
        if (not isinstance(dims, list) or (shape is None and len(dims) != 1)
                or (shape is not None and dims != shape)
                or not all(type(n) is int and n > 0 for n in dims)):
            raise ValueError('Unsupported shape for ' + name)
        start, end = entry['data_offsets']
        if type(start) is not int or type(end) is not int or end - start != WIDTH[dtype] * math.prod(dims):
            raise ValueError('Invalid tensor span')
        spans.append((start, end))
    if len(tensors) != len(specs):
        raise ValueError('Unexpected extra tensors')
    cursor = 0
    for start, end in sorted(spans):
        if start != cursor:
            raise ValueError('Invalid tensor offsets')
        cursor = end
    if cursor != length:
        raise ValueError('Truncated or oversized payload')


def classify(stem, meta):
    hints = ' '.join([stem] + [str(v) for k, v in meta.items() if k.lower() in (
        'architecture', 'model_type', 'modelspec.architecture', 'modelspec.title', 'base_model', 'family', 'ref_mode')]).lower()
    families = set(re.findall(r'(?<![a-z0-9])(ref2va|fl2va)(?![a-z0-9])', hints))
    if len(families) != 1 or re.search('hybrid|dual', hints):
        raise ValueError('Unknown or ambiguous family')
    family = families.pop()
    if not loras.checkpoint_matches(hints, family, explicit=False):
        raise ValueError('Unknown or ambiguous family')
    if (re.search(r'turbo|distill|baked|fusion|accelerat|step|lightning', hints)
            or any(k.lower() in ('baked', 'steps', 'num_inference_steps', 'adapter') for k in meta)):
        raise ValueError('Unverified accelerator recipe')
    return family


def inspect(path, row):
    with path.open('rb') as stream:
        n = int.from_bytes(stream.read(8), 'little')
        if not 2 <= n <= min(8 << 20, row['size'] - 8):
            raise ValueError('Invalid or oversized header')
        header = stream.read(n)
        row['fingerprint'] = hashlib.sha256(header).hexdigest()
        tensors = json.loads(header)
        if not isinstance(tensors, dict):
            raise ValueError('Invalid header')
        meta = tensors.pop('__metadata__', {})
        validate(tensors, row['size'] - n - 8)
        family = classify(path.stem, meta)
        stream.seek(0)
        digest = hashlib.sha256()
        while chunk := stream.read(4 << 20):
            digest.update(chunk)
    row.update(state='ready', family=family, sha256=digest.hexdigest(), adapter='pinned',
               steps=4, shift='6/3' if family == 'fl2va' else '12/3', baked=False,
               label=path.stem + (' (FL2VA)' if family == 'fl2va' else ' (Ref2VA)'))


def files(root):
    if not root.is_absolute() or root.drive.startswith('\\') or root == root.parent:
        raise ValueError('Invalid local root')
    found = {}
    for folder in loras.discover(root, 'diffusion_models')[1]:
        folder = folder.resolve()
        if folder == folder.parent or folder.drive.startswith('\\'):
            continue
        for base, dirs, names in os.walk(folder):
            parent = Path(base)
            # Do not recurse through child junctions or symlink cycles.
            safe = []
            for child in dirs:
                try:
                    if (parent / child).resolve() == parent / child:
                        safe.append(child)
                except (OSError, RuntimeError):
                    continue
            dirs[:] = safe
            for name in names:
                path = parent / name
                if path.suffix.lower() == '.safetensors' and not path.is_symlink() and path.is_file():
                    found[identity(path)] = path
    return found


def valid_record(key, row):
    if not isinstance(row, dict):
        return False
    if row.get('state') != 'ready':
        return row.get('state') in ('manual', 'retry', 'skipped')
    filename = row.get('filename')
    path = Path(key)
    return (isinstance(filename, str) and Path(filename).name == filename
            and path.is_absolute() and not path.drive.startswith('\\') and '\0' not in key
            and path.suffix.lower() == '.safetensors' and os.path.normcase(filename) == path.name
            and row.get('family') in ('fl2va', 'ref2va') and isinstance(row.get('label'), str)
            and isinstance(row.get('sha256'), str) and re.fullmatch('[a-f0-9]{64}', row['sha256'])
            and type(row.get('size')) is int and type(row.get('mtime_ns')) is int)


class Scanner:
    def __init__(self, root, directory):
        self.root = Path(root)
        self.cache = directory / (token(root) + '.json')
        self.lock = threading.Lock()
        self.status = dict(running=False, done=0, total=0, changed=0, skipped=0, failed=False)
        self.rows = {}
        try:
            data = json.loads(self.cache.read_text('utf8'))
            if data['version'] == VERSION and data['root'] == identity(root) and isinstance(data['rows'], dict):
                self.rows = {k: v for k, v in data['rows'].items() if valid_record(k, v)}
        except (KeyError, TypeError, ValueError, OSError, RecursionError):
            pass

    def poll(self, known=None):
        with self.lock:
            if known is not None and not self.status['running']:
                self.status.update(running=True, done=0, total=0, changed=0, skipped=0, failed=False)
                threading.Thread(target=self.scan, args=(known,), daemon=True, name='base-scan').start()
            return self.status.copy()

    def record(self, path, key, known):
        stat = path.stat()
        stamp = dict(size=stat.st_size, mtime_ns=stat.st_mtime_ns)
        old = self.rows.get(key, {})
        if key in known:
            return dict(stamp, state='manual', reason='Built-in or curated preset')
        if (old.get('state') in ('ready', 'skipped') and stamp.items() <= old.items()
                and old.get('filename') == path.name):
            return old
        self.status['changed'] += 1
        row = dict(stamp, state='skipped', filename=path.name)
        try:
            inspect(path, row)
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
            row['reason'] = str(exc)[:160] or 'Malformed header'
        after = path.stat()
        if (stat.st_size, stat.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            return dict(stamp, state='retry', reason='Changed during inspection')
        return row

    def scan(self, known):
        try:
            paths = files(self.root)
            self.status['total'] = len(paths)
            rows = {}
            for key, path in paths.items():
                try:
                    row = self.record(path, key, known)
                except OSError as exc:
                    row = dict(state='retry', reason=type(exc).__name__)
                rows[key] = row
                self.status['done'] += 1
                self.status['skipped'] += row['state'] in ('skipped', 'retry')
            # Identical weights with conflicting family tags cannot establish
            # two supported workflows. Recompute this decision even on deletes.
            families = {}
            for row in rows.values():
                if row.get('state') == 'ready':
                    families.setdefault(row['sha256'], set()).add(row['family'])
            for key, row in rows.items():
                if row.get('state') == 'ready':
                    if len(families[row['sha256']]) > 1:
                        rows[key] = dict(row, reason='Conflicting families for identical weights')
                        self.status['skipped'] += 1
                    elif 'reason' in row:
                        rows[key] = {k: v for k, v in row.items() if k != 'reason'}
            if rows != self.rows:
                self.cache.parent.mkdir(parents=True, exist_ok=True)
                storage.atomic_json(self.cache, dict(version=VERSION, root=identity(self.root), rows=rows))
                self.rows = rows
        except Exception:
            logging.getLogger(__name__).exception('Base discovery failed')
            self.status['failed'] = True
        finally:
            with self.lock:
                self.status['running'] = False


@lru_cache(maxsize=8)
def scanner(root, directory):
    return Scanner(root, directory)
