"""Built-in H3 weights, optional machine-local profiles and pinned export recipes."""

from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
import logging
import os
import re
import threading
from pathlib import Path

from . import base_discovery as discovery, handoff, loras, storage


@dataclass(frozen=True)
class Weight:
    filename: str
    size: int
    sha256: str
    directory: Path | None = None
    mtime_ns: int | None = None

    @property
    def checkpoint_path(self):
        return (self.directory or loras.MODELS / 'diffusion_models') / self.filename

    def present(self, path):
        try:
            stat = path.stat()
            return (stat.st_size == self.size and path.is_file()
                    and (self.mtime_ns is None or stat.st_mtime_ns == self.mtime_ns))
        except OSError:
            return False

    def verify(self, path, check):
        if not self.present(path):
            raise WeightsUnavailable(self.filename)
        digest = hashlib.sha256()
        with path.open('rb') as stream:
            while chunk := stream.read(4 << 20):
                check()
                digest.update(chunk)
        if digest.hexdigest() != self.sha256:
            raise WeightMismatch(self.filename)


class WeightsUnavailable(ValueError):
    pass


class WeightMismatch(ValueError):
    pass


class WrongLibrary(ValueError):
    pass


class ProfileMismatch(ValueError):
    pass


FL = 'fl2va'
REF = 'ref2va'
LOCAL_FILE = Path(__file__).resolve().parents[1] / '.local/render-presets.json'
BASES = {
    'minimax-fl': ('MiniMax H3 FL2VA', FL, Weight(
        'minimax_h3_fl2va_pruned_int8_convrot.safetensors', 20970379616,
        'e889202c41dafb67b10d67b97f0d8541508036a6090af23425a5c2615d03c47a')),
    'pink-fl': ('PinkCherry H3 FL2VA 0.5α', FL, Weight(
        'PinkCherry_h3_fl2va_pruned_int8_v0.5-alpha.safetensors', 20970380008,
        '81360b34506599ff23c8b693f7de77fbe553190fd028608a205eeb9e0f06f9fe')),
    'minimax-ref': ('MiniMax H3 Ref2VA', REF, Weight(
        'minimax_h3_ref2va_pruned_int8_convrot.safetensors', 20970379616,
        '9255f52b6677845ad238f20dfaafa94727053694127ab7f255c048f0f9365779')),
}
# A family and step count select exactly one adapter. Neither
# a saved Live LoRA set nor the startup H3_LORA_MODE can override this pair.
ADAPTERS = {
    (FL, 4): ('6/3', Weight(
        'minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors', 1956192992,
        'c396a9a06f58399e9df9754b18299818d84a2ddd371724ba48fe4a41221437dc')),
    (FL, 8): ('6/3', Weight(
        'minimax_h3_fl2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors', 1956193000,
        '08cfe946033af7d27719b964b6e0a0e50c32138daabbd6ce4137e23df6bf9980')),
    (REF, 4): ('6/3', Weight(
        'minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors', 1956193000,
        '5b9ab5ade15d0775676d01a907268a69a1468dc6033b3b0d3ded5502f3ebb84c')),
}


@dataclass(frozen=True)
class LocalPreset:
    family: str
    baked: bool
    label: str
    labels: dict
    weight: Weight
    settings: dict
    timeout: int


def _parse_local(key, row):
    from . import engine
    if key in BASES or key == 'default' or not re.fullmatch(r'[a-z][a-z0-9-]{0,63}', key):
        raise ValueError('Reserved or invalid model ID')
    if not isinstance(row, dict) or row.keys() - {
            'label', 'labels', 'checkpoint', 'size', 'sha256', 'settings', 'timeout', 'family', 'adapter'}:
        raise ValueError('Unexpected preset fields')
    label, labels = row['label'], row.get('labels', {})
    if not isinstance(labels, dict) or labels.keys() - {'zh', 'en', 'ja', 'ko'} or not all(
            isinstance(v, str) and v.strip() for v in (label, *labels.values())):
        raise ValueError('Invalid display names')
    path = Path(row['checkpoint'])
    if (not path.is_absolute() or path.suffix.lower() != '.safetensors'
            or path.drive.startswith('\\') or any(c in str(path)[len(path.drive):] for c in ':\r\n\0')):
        raise ValueError('Expected an absolute local checkpoint path')
    family = row.get('family', REF)  # Legacy rows were private only.
    if family not in (FL, REF) or not loras.checkpoint_matches(path.name, family, explicit='family' in row):
        raise ValueError('Incompatible checkpoint family')
    if row.get('adapter', 'pinned') not in ('pinned', 'baked'):
        raise ValueError('Invalid adapter policy')
    baked = row.get('adapter') == 'baked'
    if type(row['size']) is not int or row['size'] <= 0 or not re.fullmatch('[0-9a-fA-F]{64}', row['sha256']):
        raise ValueError('Invalid weight metadata')
    weight = Weight(path.name, row['size'], row['sha256'].lower(), path.parent)
    timeout = row.get('timeout', 0)
    if type(timeout) is not int or not 0 <= timeout <= 3600:
        raise ValueError('Invalid startup timeout')
    cfg = row['settings']
    allowed = {'width', 'height', 'steps', 'shift', 'dit_quant', 'text_quant', *engine.CHOICES, *engine.SPARK_KEYS}
    if not isinstance(cfg, dict) or cfg.keys() - allowed:
        raise ValueError('Unsupported startup settings')
    engine.dimensions(cfg)
    loras.shift(cfg['shift'])
    steps = cfg['steps']
    if baked and ('family' not in row or steps != 8):
        raise ValueError('Standalone presets require an explicit eight-step family')
    if type(steps) is not int or (not baked and (family, steps) not in ADAPTERS):
        raise ValueError('No compatible adapter')
    if not baked and re.search(r'8[ _-]*step', path.name, re.I):
        raise ValueError('Do not stack a pinned accelerator on an eight-step checkpoint')
    for name, choices in engine.CHOICES.items():
        if name in cfg and cfg[name] not in choices:
            raise ValueError(name)
    for name in ('dit_quant', 'text_quant'):
        if name in cfg and cfg[name] != (engine.REF_DEFAULTS if family == REF else engine.PUBLIC_DEFAULTS)[name]:
            raise ValueError(name)
    for name in ('spark_topk', 'spark_warmup'):
        if name in cfg and (type(cfg[name]) not in (int, float) or not 0 <= cfg[name] <= 1):
            raise ValueError(name)
    rows = cfg.get('spark_min_rows', 0)
    if cfg.get('spark_topk') == 0 or type(rows) is not int or not 0 <= rows <= 2147483647:
        raise ValueError('Invalid Spark settings')
    return LocalPreset(family, baked, label, labels, weight, cfg, timeout)


@lru_cache(maxsize=1)
def _read_local(path):
    try:
        rows = json.loads(path.read_text(encoding='utf-8-sig'))
        if not isinstance(rows, dict):
            raise ValueError('Expected a model dictionary')
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        logging.getLogger(__name__).warning('Cannot load local render presets')
        return {}
    result = {}
    for key, row in rows.items():
        try:
            result[key] = _parse_local(key, row)
        except (ValueError, TypeError, KeyError, OverflowError):
            logging.getLogger(__name__).warning('Skipped invalid local render preset')
    return result


def _scanner(cfg):
    root = cfg.get('comfyui_path')
    if not isinstance(root, str) or '\0' in root or not Path(root).is_absolute():
        return None
    return discovery.scanner(discovery.identity(root), LOCAL_FILE.parent / 'base-discovery')


def _reserved():
    from . import engine
    weights = [weight for _, _, weight in BASES.values()] + [p.weight for p in _read_local(LOCAL_FILE).values()]
    paths = {discovery.identity(w.checkpoint_path) for w in weights}
    paths.update(map(discovery.identity, (engine.PUBLIC_CHECKPOINT, engine.REF_CHECKPOINT)))
    return paths, {w.sha256 for w in weights}


def scan_status(cfg, refresh):
    if handoff.DWD:
        return dict(running=False)
    scanner = _scanner(cfg)
    if scanner is None:
        return dict(running=False, failed=True)
    return scanner.poll(_reserved()[0] if refresh else None)


def _automatic(rows):
    from . import engine
    if not rows:
        return {}
    paths, hashes = _reserved()
    result = {}
    for name, row in rows.items():
        if row.get('state') != 'ready' or row.get('reason') or name in paths or row['sha256'] in hashes:
            continue
        path, family = Path(name), row['family']
        weight = Weight(row['filename'], row['size'], row['sha256'], path.parent, row['mtime_ns'])
        defaults = engine.REF_DEFAULTS if family == REF else engine.PUBLIC_DEFAULTS
        settings = {k: defaults[k] for k in ('width', 'height', 'steps', 'shift')}
        key = 'auto-' + discovery.token(path)
        result[key] = LocalPreset(family, False, row['label'], {}, weight, settings, 240)
    return result


# Publish immutable snapshots at settings load boundaries. Background detection
# must never change the set of keys partway through building a command.
_snapshots = {}


def bind_catalog(cfg):
    if handoff.DWD:
        return
    family = cfg['ref_mode']
    scanner = _scanner(cfg)
    rows = scanner.rows if scanner else None
    source, previous, _ = _snapshots.get(family, (None, None, {}))
    if source != LOCAL_FILE or previous is not rows:
        _snapshots[family] = (LOCAL_FILE, rows, _automatic(rows))


def local_presets():
    from . import engine
    if handoff.DWD:
        return {}
    family = REF if engine.REF2VA else FL
    source, _, auto = _snapshots.get(family, (None, None, {}))
    presets = (auto if source == LOCAL_FILE else {}) | _read_local(LOCAL_FILE)
    return {key: p for key, p in presets.items() if p.family == family}


def bases():
    return BASES | {key: (p.label, p.family, p.weight) for key, p in local_presets().items()}


@lru_cache(maxsize=1)
def _load_errors(path):
    """Optional local diagnostics for failed probes. Never a source of model IDs."""
    try:
        data = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def _measured_reason(key, row):
    record = _load_errors(LOCAL_FILE.with_name('base-load-errors.json')).get(key)
    if not isinstance(record, dict) or not row.get('fingerprint'):
        return None
    if any(record.get(k) != row.get(k) for k in ('size', 'mtime_ns', 'fingerprint')):
        return None
    # Only publish a short diagnostic fragment, never a log line containing a path.
    reason = record.get('reason')
    if isinstance(reason, str) and re.fullmatch(r'[a-zA-Z0-9 .,:_()=+\[\]-]{1,190}', reason) and reason.strip():
        return 'Tela: ' + reason
    return None


def unsupported_bases():
    """H3-looking local checkpoints rejected by format validation; shown disabled, never selectable."""
    from . import engine
    if handoff.DWD:
        return []
    family = REF if engine.REF2VA else FL
    source, rows, _ = _snapshots.get(family, (None, None, {}))
    if source != LOCAL_FILE or not rows:
        return []
    reserved, _ = _reserved()
    result = []
    for path, row in rows.items():
        if row.get('state') != 'skipped' or path in reserved:
            continue
        name = Path(path).stem
        lower = name.lower()
        reason = row.get('reason') or ''
        hinted = {f for f in (FL, REF)
                  if re.search(r'(?<![a-z0-9])' + f + r'(?![a-z0-9])', lower)}
        looks_h3 = ('h3' in lower or bool(hinted) or re.search(
            r'Unsupported (?:dtype|shape)|Missing tensor|Unexpected extra tensors|Invalid tensor|Truncated', reason))
        if not looks_h3 or (hinted and family not in hinted):
            continue
        key = discovery.token(path)
        result.append(dict(id='unsupported-' + key, label=name,
                           family=next(iter(hinted)) if len(hinted) == 1 else None,
                           reason=_measured_reason(key, row) or reason[:200]))
    return sorted(result, key=lambda item: item['label'].lower())


_VERIFICATION_LIMIT = 32
_VERIFICATION_BYTES = 256 * 1024
_verification_lock = threading.Lock()


def _verified_weights(cache):
    """Return an empty cache for missing or invalid data, None for inaccessible state."""
    try:
        with cache.open('rb') as stream:
            if not os.access(cache.parent, os.W_OK) or not os.access(cache, os.W_OK):
                return None
            raw = stream.read(_VERIFICATION_BYTES + 1)
        if len(raw) > _VERIFICATION_BYTES:
            return {}
        rows = json.loads(raw)
        if not isinstance(rows, dict) or len(rows) > _VERIFICATION_LIMIT:
            return {}
        return {name: row for name, row in rows.items()
                if isinstance(row, dict) and row.keys() == {'stamp', 'sha256'}
                and isinstance(row['stamp'], list) and len(row['stamp']) == 5
                and all(type(n) is int for n in row['stamp'])
                and isinstance(row['sha256'], str) and re.fullmatch('[0-9a-f]{64}', row['sha256'])}
    except (FileNotFoundError, ValueError, RecursionError):
        return {}
    except OSError:
        return None


def _remember_verified(cache, name, row):
    # Merge after hashing so concurrent checks need only serialize the small update.
    with _verification_lock:
        try:
            rows = _verified_weights(cache)
            if rows is None:
                return
            rows.pop(name, None)
            rows[name] = row
            if len(rows) > _VERIFICATION_LIMIT:
                del rows[next(iter(rows))]
            cache.parent.mkdir(parents=True, exist_ok=True)
            storage.atomic_json(cache, rows)
        except (OSError, ValueError):
            pass  # Verification succeeded even if the local cache cannot be saved.


def _stamp(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _verify_file(weight, path):
    cache = LOCAL_FILE.parent / 'weight-verification/verified.json'
    name = discovery.identity(path)
    try:
        stamp = _stamp(path)
        row = dict(stamp=list(stamp), sha256=weight.sha256)
        rows = _verified_weights(cache)
        hit = rows is not None and rows.get(name) == row and weight.present(path)
        if not hit:
            weight.verify(path, lambda: None)
        if _stamp(path) != stamp:
            raise WeightMismatch(weight.filename)
    except OSError as exc:
        raise WeightsUnavailable(weight.filename) from exc
    if not hit and rows is not None:
        _remember_verified(cache, name, row)


def verify_local(cfg):
    # Called off the event loop, including while a library switch has already
    # restored the original global profile. Never take a path from a request.
    key = cfg.get('base_model')
    preset = _read_local(LOCAL_FILE).get(key)
    if not preset and isinstance(key, str) and key.startswith('auto-'):
        scanner = _scanner(cfg)
        preset = _automatic(scanner.rows).get(key) if scanner else None
        if not preset:
            raise WeightsUnavailable('Discovered checkpoint no longer available')
    if not preset:
        return
    if preset.family != cfg.get('ref_mode'):
        raise WrongLibrary('Wrong local preset family')
    path = preset.weight.checkpoint_path
    _verify_file(preset.weight, path)
    if not preset.baked:
        _, adapter = ADAPTERS[preset.family, preset.settings['steps']]
        path = loras.MODELS/'loras/h3'/adapter.filename
        if any(Path(row['path']) == path and row.get('enabled', True) for row in cfg['loras']):
            _verify_file(adapter, path)


def selected(library, model, steps):
    from . import engine
    if library != ('private' if engine.REF2VA else 'public'):
        raise WrongLibrary('The source library must stay active for this export')
    if handoff.mode() != 'latent' or model not in bases():
        raise ProfileMismatch('A recorded H3 latent profile is required')
    return recipe(library, model, steps)


def recipe(library, model, steps):
    """Resolve shared weights and shift independently of the export transport."""
    name, family, checkpoint = bases()[model]
    if family != (REF if library == 'private' else FL) or (family, steps) not in ADAPTERS:
        raise ProfileMismatch('Incompatible H3 family or step count')
    shift, adapter = ADAPTERS[family, steps]
    if local := local_presets().get(model):
        if local.baked or steps != local.settings['steps']:
            raise ProfileMismatch('No pinned export recipe for this configuration')
        shift = local.settings['shift']
    return Profile(name, family, checkpoint, adapter, steps, shift)


@dataclass(frozen=True)
class Profile:
    name: str
    family: str
    checkpoint: Weight
    adapter: Weight
    steps: int
    shift: str

    @property
    def base(self):
        return self.checkpoint.checkpoint_path

    @property
    def lora(self):
        return loras.MODELS / 'loras/h3' / self.adapter.filename

    def available(self):
        from . import engine
        return (engine.TELA.is_file() and Path(engine.TEXT_ENCODER).is_file()
                and self.checkpoint.present(self.base) and self.adapter.present(self.lora))

    def verify(self, check):
        self.checkpoint.verify(self.base, check)
        self.adapter.verify(self.lora, check)

    def info(self):
        return dict(name=self.name, family=self.family, checkpoint=self.checkpoint.filename,
                    sha256=self.checkpoint.sha256, adapter=self.adapter.filename,
                    adapter_sha256=self.adapter.sha256, steps=self.steps, shift=self.shift,
                    sampler='euler', decoder='standard', lora_mode='fold', audio=True)

    def config(self):
        from . import engine
        # Keep the complete VAE decoder. The engine is never activated in Web.
        return dict(engine.PUBLIC_DEFAULTS, steps=self.steps, sampler='euler', spark='on',
                    step_cache='off', ref_cache='off', cuda_graph='off',
                    video_decoder='standard', vae_dec='int8',
                    loras=[dict(path=self.lora.as_posix(), mode='fold', strength=1)])

    def args(self, port):
        from . import engine
        return engine.serve_args(self.config(), port=port, shift=self.shift,
                                 checkpoint=self.base, lora_mode='fold')


def available(library):
    if os.getenv('H3_WEB_ONLY') == '1' or handoff.mode() != 'latent':
        return []
    rows = []
    for model, (name, family, _) in bases().items():
        if family != (REF if library == 'private' else FL):
            continue
        local = local_presets().get(model)
        # Standalone startup recipes have no validated full-depth export pair.
        if local and local.baked:
            continue
        options = []
        for mode, steps in ADAPTERS:
            if mode == family and (not local or local.settings['steps'] == steps):
                profile = selected(library, model, steps)
                if profile.available():
                    options.append(profile.info())
        if options:
            rows.append(dict(model=model, name=name, profiles=options))
    return rows
