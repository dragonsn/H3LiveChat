"""ComfyUI LoRA discovery. Keep full paths as stable IDs across scan roots."""
import os
import re
import threading
import time
from pathlib import Path

import yaml

DEFAULT_COMFYUI = 'C:/AI/ComfyUI_41/ComfyUI-Easy-Install/ComfyUI'
BASELINE = 'D:/AI/models/loras/h3/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors'
MODELS = Path(os.getenv('COMFYUI_MODELS') or 'D:/AI/models')
_lock = threading.Lock()
_cache = None


def suggestions():
    paths = {Path(DEFAULT_COMFYUI): None}
    for parent in (Path('C:/AI'), Path('D:/AI'), Path('D:/COMFY')):
        try:
            for pattern in ('ComfyUI', 'ComfyUI*/ComfyUI', 'ComfyUI*/ComfyUI*/ComfyUI'):
                for root in sorted(parent.glob(pattern)):
                    if (root / 'main.py').is_file():
                        paths[root] = None
        except OSError:
            continue  # An inaccessible optional install must not break engine settings.
    return [p.as_posix() for p in paths]


def discover(root, category='loras'):
    roots = {}
    file = root / 'extra_model_paths.yaml'
    fallback = root / 'models' / category
    if not file.exists():
        if not (root / 'main.py').is_file() and not any(
                (root / 'models' / name).is_dir() for name in ('loras', 'diffusion_models')):
            raise ValueError(f'请选择 ComfyUI 根目录，未找到 extra_model_paths.yaml 或 models/loras（{root}）')
        return fallback, [fallback]
    try:
        config = yaml.safe_load(file.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError, yaml.YAMLError, RecursionError) as exc:
        raise ValueError(f"无法读取 {file}: {exc}") from exc
    if config is not None and not isinstance(config, dict):
        raise ValueError(f'配置格式错误（{file}）')
    for group in (config or {}).values():
        if not isinstance(group, dict):
            continue
        base = root / os.path.expanduser(os.path.expandvars(str(group.get('base_path') or '')))
        paths = group.get(category, [])
        for entry in paths if isinstance(paths, list) else [paths]:
            for line in str(entry or '').splitlines():
                if line.strip():
                    path = (base / os.path.expanduser(os.path.expandvars(line.strip()))).resolve()
                    roots[path] = None
    if category == 'diffusion_models' and fallback.is_dir():
        roots[fallback.resolve()] = None
    # Explicit but missing directories must not silently select another catalog.
    return (file, list(roots)) if roots else (fallback, [fallback])


def catalog(comfyui_path):
    if not isinstance(comfyui_path, str) or not comfyui_path.strip():
        raise ValueError('请输入 ComfyUI 根目录')
    root = Path(comfyui_path.strip())
    if not root.is_absolute() or root.drive.startswith('\\') or '\0' in comfyui_path:
        raise ValueError('请输入本机 ComfyUI 根目录的绝对路径')
    try:
        if not root.is_dir():
            raise ValueError(f'ComfyUI 目录不存在或无法访问（{root}）')
        return _scan(root.resolve())
    except (OSError, RuntimeError, OverflowError) as exc:
        raise ValueError(f'无法扫描 ComfyUI 目录（{root}）{exc}') from exc


def _scan(root):
    global _cache
    with _lock:
        config = root / 'extra_model_paths.yaml'
        key = (root, config.stat().st_mtime_ns if config.exists() else None)
        if not _cache or key != _cache[0] or time.monotonic() >= _cache[1]:
            source, configured = discover(root)
            roots = [p for p in configured if p.is_dir()]
            missing = [p.as_posix() for p in configured if p not in roots]
            files, scanned = {}, []
            for folder in roots:
                if any(parent in roots for parent in folder.parents):
                    continue  # Already covered by a recursive scan.
                scanned.append(folder.as_posix())
                for path in folder.rglob('*.safetensors'):
                    if path.is_file():
                        files.setdefault(path.as_posix(), path.relative_to(folder).as_posix())
            items = sorted(files.items(), key=lambda pair: pair[1].casefold())
            info = dict(comfyui_path=root.as_posix(), source=source.as_posix(), scanned=scanned,
                        roots=[r.as_posix() for r in roots], missing=missing, count=len(items))
            _cache = key, time.monotonic() + 30, info, dict(items)
        return _cache[2:]


def search(q, offset, limit, comfyui_path, *, reference=None, ref_path=None, accelerator=None):
    info, files = catalog(comfyui_path)
    query = ''.join(q.casefold().split())
    exact, partial, fuzzy = [], [], []
    compatible = 0
    for path, name in files.items():
        if reference is not None and incompatible(path, reference, ref_path):
            continue
        if reference and accelerator is not None and is_accelerator(path, ref_path) != accelerator:
            continue
        compatible += 1
        s = name.casefold()
        if s.startswith(query):
            exact.append(path)
        elif query in s:
            partial.append(path)
        else:
            chars = iter(s)
            if all(c in chars for c in query):
                fuzzy.append(path)
    matches = exact + partial + fuzzy
    return dict(info, count=compatible, total=len(matches),
                items=[dict(path=p, name=files[p]) for p in matches[offset:offset+limit]])


_REF = re.compile(r'ref[ _-]*2[ _-]*v|(?:^|[^a-z0-9])r2va?(?![a-z0-9])', re.I)
_FL = re.compile(r'fl[ _-]*2[ _-]*v', re.I)


def checkpoint_matches(name, family, *, explicit):
    # Adapter rules (including Ref's four-step requirement) do not describe
    # checkpoints. A dual-tag hybrid needs an explicit, locally tested route.
    fl, ref = bool(_FL.search(name)), bool(_REF.search(name))
    if fl and ref:
        return explicit and 'hybrid' in name.lower()
    if fl or ref:
        return family == ('fl2va' if fl else 'ref2va')
    return True


def incompatible(path, reference, ref_path):
    # Untagged custom adapters remain selectable. Never infer a family from
    # the application mode ("ref" is also a valid mode for a public layer).
    if reference and _FL.search(path):
        return 'FL2VA LoRA cannot be used with private Ref2VA'
    if not reference and (_REF.search(path) or Path(path) == ref_path):
        return 'Ref2VA LoRA cannot be used with public FL2VA'
    if reference and re.search(r'8[ _-]*step', Path(path).name, re.I):
        return 'Ref2VA requires a four-step adapter'


def is_accelerator(path, ref_path):
    name = Path(path).name.lower()
    return Path(path) == ref_path or bool(_REF.search(name) and 'turbo' in name
                                          and re.search(r'(?<!\d)4[ _-]*step', name))


def shift(value):
    if (not isinstance(value, str) or not re.fullmatch(r'[0-9]+(?:\.[0-9]+)?/[0-9]+(?:\.[0-9]+)?', value)
            or not all(0 < float(n) <= 3.4028234e38 for n in value.split('/'))):
        raise ValueError('Shift requires two positive numbers, e.g. 12/3')
    return value


def _layer(row, reference, ref_path):
    if not isinstance(row, dict) or not isinstance(row.get('path'), str):
        raise ValueError('Expected a LoRA file path')
    path = row['path']
    reason = incompatible(path, reference, ref_path)
    if reason:
        raise ValueError(f'{reason} ({Path(path).name})')
    file = Path(path)
    if (not file.is_absolute() or file.drive.startswith('\\') or file.suffix.lower() != '.safetensors'
            or any(c in path[len(file.drive):] for c in ':\r\n\0')):
        raise ValueError(f'Invalid local LoRA path ({path})')
    strength, mode, enabled = row.get('strength', 1), row.get('mode', 'fold'), row.get('enabled', True)
    if type(strength) not in (float, int) or not -10 <= strength <= 10:
        raise ValueError('LoRA strength must be between -10 and 10')
    if mode not in ('fold', 'branch', 'ref') or type(enabled) is not bool:
        raise ValueError('Expected LoRA mode fold / branch / ref and a boolean enabled flag')
    if enabled and not file.is_file():
        raise ValueError(f'LoRA file unavailable ({path})')
    return dict(path=path, strength=strength, mode=mode, enabled=enabled)


def normalize(rows, reference, ref_path, fallback, *, warnings=None):
    """Recover individual legacy rows on disk. Reject invalid edits and launch inputs."""
    if not isinstance(rows, list):
        if warnings is None:
            raise ValueError('Expected a LoRA list')
        warnings.append('Invalid LoRA list. Using profile defaults.')
        rows = [fallback]
    result = []
    accelerated = False
    for index, row in enumerate(rows, 1):
        try:
            layer = _layer(row, reference, ref_path)
            if reference and is_accelerator(layer['path'], ref_path):
                if accelerated or not layer['enabled'] or not layer['strength']:
                    raise ValueError('Ref2VA requires one enabled four-step accelerator with nonzero strength')
                accelerated = True
            result.append(layer)
        except (ValueError, OSError) as exc:
            if warnings is None:
                raise ValueError(f'LoRA #{index} rejected. {exc}') from exc
            warnings.append(f'Skipped LoRA #{index}. {exc}')
    if (reference and not accelerated) or (rows and not result):
        if warnings is not None:
            warnings.append('Restored the profile accelerator.')
        result.insert(0, fallback.copy() if warnings is not None else _layer(fallback, reference, ref_path))
    return result


def validate_sources(rows, files, previous, defaults):
    retained = {row['path'] for row in previous + defaults}
    for row in rows:
        if row['path'] not in files and row['path'] not in retained:
            raise ValueError(f"Select a LoRA from the configured catalog ({row['path']})")
