"""ComfyUI LoRA discovery. Keep full paths as stable IDs across scan roots."""
import os
import threading
import time
from pathlib import Path

import yaml

MODELS = Path(os.getenv('COMFYUI_MODELS') or Path(__file__).resolve().parents[1]/'runtime/models').resolve()
DEFAULT_COMFYUI = MODELS.parent.as_posix()
BASELINE = (MODELS/'loras/h3/minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors').as_posix()
_lock = threading.Lock()
_cache = None


def suggestions():
    paths = {Path(DEFAULT_COMFYUI): None}
    if os.getenv('H3_PORTABLE') == '1':
        return [DEFAULT_COMFYUI]
    for parent in (Path(DEFAULT_COMFYUI).parent,):
        try:
            for pattern in ('ComfyUI', 'ComfyUI*/ComfyUI', 'ComfyUI*/ComfyUI*/ComfyUI'):
                for root in sorted(parent.glob(pattern)):
                    if (root / 'main.py').is_file():
                        paths[root] = None
        except OSError:
            continue  # An inaccessible optional install must not break engine settings.
    return [p.as_posix() for p in paths]


def discover(root):
    roots = {}
    file = root / 'extra_model_paths.yaml'
    fallback = (MODELS if root == Path(DEFAULT_COMFYUI) else root / 'models') / 'loras'
    if not file.exists():
        if not (root / 'main.py').is_file() and not fallback.is_dir():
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
        paths = group.get('loras', [])
        for entry in paths if isinstance(paths, list) else [paths]:
            for line in str(entry or '').splitlines():
                if line.strip():
                    path = (base / os.path.expanduser(os.path.expandvars(line.strip()))).resolve()
                    roots[path] = None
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


def search(q, offset, limit, comfyui_path):
    info, files = catalog(comfyui_path)
    query = ''.join(q.casefold().split())
    exact, partial, fuzzy = [], [], []
    for path, name in files.items():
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
    return dict(**info, total=len(matches),
                items=[dict(path=p, name=files[p]) for p in matches[offset:offset+limit]])


def validate(rows, files, previous):
    if not isinstance(rows, list):
        raise ValueError('LoRA 列表格式错误')
    retained = {row['path'] for row in previous} | {BASELINE}
    result = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError('LoRA 格式错误')
        path = row.get('path')
        if not isinstance(path, str) or (path not in files and path not in retained) or not Path(path).is_file():
            raise ValueError(f'LoRA 文件不可用，请重新选择 {path}')
        strength, mode = row.get('strength', 1), row.get('mode', 'fold')
        if type(strength) not in (float, int) or not -10 <= strength <= 10:
            raise ValueError('LoRA 强度范围为 -10 到 10')
        if mode not in ('fold', 'branch', 'ref'):
            raise ValueError('LoRA 模式应为 fold / branch / ref')
        result.append(dict(path=path, strength=strength, mode=mode))
    return result
