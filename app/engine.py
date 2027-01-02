"""Tela 引擎启动参数管理：保存配置、查看运行态、重启、重置。

启动级参数（改动后必须重启 Tela 才生效）：
  width / height   输出宽高，32 的倍数
  video_decoder  standard | fast8  视频 VAE 解码器（36 层或 8 层）
  vae_dec     int8 | int4        视频 VAE 解码精度
  cuda_graph  off | on | auto     CUDA Graph
  spark       off | on            稀疏注意力（仅启动设置）
  spark_min_rows / spark_topk / spark_warmup

启动默认值（可在生成选项中按段覆盖）：
  step_cache  off | reuse | tea
  ref_cache   off | on
  steps       4                   启动默认步数
  sampler     euler | euler_ancestral | piflow

生成选项存于 debug。对白、沉默与待机统一调用 generation_options。
"""
import functools, json, os, re, threading, math, subprocess, time, urllib.request, http.client
import logging
from copy import deepcopy
import hashlib
from pathlib import Path
from . import config, handoff, loras, render_profiles, storage

ROOT = Path(__file__).resolve().parent.parent
# The split executable published on Dec 19 still requires all 36 layers.
# Other builds share its version string and filename but accept short decoders.
FULL_DEPTH_SPLIT = (53_485_056, '0b40e14719fb676a8e0cb92f91fdaed09cbbf333e21b1044b1d081921ebeda29')

# Alternate video decoders share the same precision selector. Each entry
# supplies the checkpoint, transformer depth and expected file size in bytes.
VIDEO_DECODERS = {
    'standard': None,
    'fast8': (ROOT / 'runtime/models/h3-fast8-convrot.safetensors', 8, 564_402_728),
    'sol24': (Path('C:/H3LiveChat-isolated/vae-fast-20261221/vae/h3-24-convrot.safetensors'),
              24, 1_642_076_712),
}
CONF = ROOT / 'runtime' / 'engine.json'
LOG = ROOT / 'runtime' / 'tela-current.log'
REF2VA = config.ref2va()
PUBLIC_CONF, PUBLIC_LOG = CONF, LOG
PORT = 8766
LOCAL_URL = f'http://127.0.0.1:{PORT}'
URL = os.getenv('H3_TELA_URL', LOCAL_URL)
TELA = Path('C:/AI/ComfyUI_41/ComfyUI-Easy-Install/ComfyUI/custom_nodes/ComfyUI-Mie-Tela/.runtime/tela-v0.5.19/bin/tela.exe')
if handoff.mode() == 'latent':
    binary = 'tela-live7-split.exe' if os.getenv('H3_SPLIT_HISTORY') == '1' else 'tela-live7-anchor.exe'
    TELA = Path(os.getenv('H3_HANDOFF_TELA') or ROOT / 'bin' / binary)
CHECKPOINT = 'D:/AI/models/diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors'
TEXT_ENCODER = 'D:/GITHUB/H3LiveChat/runtime/models/qwen32-int4.safetensors'
MODELS = Path(os.getenv('COMFYUI_MODELS') or 'D:/AI/models')
PUBLIC_CHECKPOINT = CHECKPOINT
REF_CHECKPOINT = str(Path(os.getenv('H3_REF_CHECKPOINT') or
                          MODELS/'diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors').resolve())
REF_LORA = Path(os.getenv('H3_REF_LORA') or
                MODELS/'loras/h3/minimax_h3_ref2v_turbo_4step_v0.1_comfyui_bf16.safetensors').resolve()
_ref_process = None
_ref_verified = False
_ref_adapter = None
split_history_dynamic = None
_notices = {}
START_TIMEOUT = max(1, int(os.getenv('H3_ENGINE_START_TIMEOUT_S','120')))
_write_lock = threading.RLock()
STARTUP_GENERATION_KEYS = ('step_cache', 'ref_cache', 'sampler')
DEBUG_KEYS = {*STARTUP_GENERATION_KEYS, 'steps', 'crf', 'swiglu_quant', 'cfg', 'prompt-neg', 'world_cutscene_seconds', 'rtx_upscale', 'output_volume', 'prompt_version', 'encode_quality'}
DEFAULT_WORLD_SECONDS = 30
MAX_WORLD_SECONDS = 60
DEFAULT_CRF = 27


def portrait_bucket():
    """Default for new configurations. Explicit engine settings take precedence."""
    value = os.getenv('H3_PORTRAIT_BUCKET', '384x512')
    if re.fullmatch(r'[0-9]{3,4}x[0-9]{3,4}', value):
        w, h = map(int, value.split('x'))
        if 256 <= w < h <= 1280 and w % 32 == h % 32 == 0:
            return w, h
    raise ValueError('H3_PORTRAIT_BUCKET requires portrait WIDTHxHEIGHT on the 32-pixel grid (256..1280)')


def default_anchor(width, height, *, reference=None):
    # The three measured low-resolution Ref2VA optima agree. Taper only
    # above their area range, toward the 768x1024 control. See research notes.
    strength = 0.25
    if reference is None:
        reference = REF2VA
    if reference:
        area = width * height
        if area <= 512 * 512:
            strength = 0.65
        elif area <= 512 * 768:
            strength = 0.50
        elif area <= 640 * 960:
            strength = 0.40
    return dict(enabled=handoff.mode() == 'latent', strength=strength)


_DEFAULT_WIDTH, _DEFAULT_HEIGHT = portrait_bucket()

DEFAULTS = {
    'ref_mode': 'fl2va',
    'dialog_refresh': dict(mode='timed', seconds=180),
    'width': _DEFAULT_WIDTH, 'height': _DEFAULT_HEIGHT, 'keep_warm_enabled': True,
    'portrait_default_version': 1,
    'comfyui_path': loras.DEFAULT_COMFYUI,
    'loras': [dict(path=loras.BASELINE, strength=1, mode='fold', enabled=True)], 'shift': '6/3',
    'debug': {'prompt_version': 'v2'}, 'anchor_auto': True,
    'anchor': default_anchor(_DEFAULT_WIDTH, _DEFAULT_HEIGHT, reference=False),
    'video_decoder': 'fast8',
    'vae_dec': 'int8', 'vae_enc': 'int8', 'dit_quant': 'w4a4', 'text_quant': 'w4a8',
    'cuda_graph': 'auto', 'spark': 'on', 'spark_min_rows': 4096, 'spark_topk': 0.2, 'spark_warmup': 0.2,
    'step_cache': 'off', 'ref_cache': 'off', 'encode_cache': 'on',
    'steps': 4, 'sampler': 'euler',
    'base_model': 'minimax-fl',
}
PUBLIC_DEFAULTS = DEFAULTS
REF_DEFAULTS = dict(deepcopy(DEFAULTS), anchor=default_anchor(_DEFAULT_WIDTH, _DEFAULT_HEIGHT, reference=True),
                    ref_mode='ref2va', shift='12/3', base_model='minimax-ref',
                    loras=[dict(path=REF_LORA.as_posix(), strength=1, mode='fold', enabled=True)])


def default_base():
    return 'minimax-ref' if REF2VA else 'minimax-fl'


def base_ids():
    family = 'ref2va' if REF2VA else 'fl2va'
    return [key for key, (_, fam, _) in render_profiles.bases().items() if fam == family]


def base_key(cfg=None):
    key = (cfg or {}).get('base_model') or default_base()
    return key if key in base_ids() else default_base()


def checkpoint_for(cfg=None):
    key = base_key(cfg)
    if key == default_base():
        return Path(REF_CHECKPOINT if REF2VA else PUBLIC_CHECKPOINT)
    return render_profiles.bases()[key][2].checkpoint_path


def local_preset(cfg):
    key = cfg.get('base_model')
    return render_profiles.local_presets().get(key) if isinstance(key, str) else None


def standalone(cfg):
    preset = local_preset(cfg)
    return bool(preset and preset.baked)


def _base_available(key, path):
    weight = render_profiles.bases()[key][2]
    if preset := render_profiles.local_presets().get(key):
        if not preset.baked:
            _, adapter = render_profiles.ADAPTERS[preset.family, preset.settings['steps']]
            if not adapter.present(loras.MODELS/'loras/h3'/adapter.filename):
                return False
        return weight.present(path)
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def base_catalog():
    family = 'ref2va' if REF2VA else 'fl2va'
    default = base_key({'base_model': DEFAULTS.get('base_model')})
    result = []
    for key, (label, fam, _) in render_profiles.bases().items():
        if fam != family:
            continue
        path = checkpoint_for({'base_model': key})
        available = _base_available(key, path)
        entry = dict(id=key, label=label, default=key == default, available=available,
                     model_type='r2v' if fam == 'ref2va' else 't2v')
        if preset := render_profiles.local_presets().get(key):
            entry.update(labels=preset.labels, baked=preset.baked,
                         preset={k: preset.settings[k] for k in ('width', 'height', 'steps')})
        result.append(entry)
    for item in render_profiles.unsupported_bases():
        fam = item['family']
        result.append(dict(id=item['id'], label=item['label'], default=False, available=False,
                           model_type='r2v' if fam == 'ref2va' else 't2v' if fam == 'fl2va' else 'other',
                           unsupported=True, unsupported_reason=item['reason']))
    return sorted(result, key=lambda item: (not item['default'], bool(item.get('unsupported')), item['label']))


def discover_bases(refresh):
    cfg = load()
    scan = render_profiles.scan_status(cfg, refresh)
    if scan['running']:
        return dict(scan=scan)
    render_profiles.bind_catalog(cfg)
    return dict(scan=scan, base_models=base_catalog(), base_model=cfg['base_model'])


def active_base_key():
    current = Path(CHECKPOINT)
    try:
        current = current.resolve()
    except OSError:
        pass
    for key in base_ids():
        path = checkpoint_for({'base_model': key})
        try:
            path = path.resolve()
        except OSError:
            pass
        if path == current:
            return key
    return base_key()


def select_profile(reference):
    """Called under the lifecycle lock with all generation drained."""
    global REF2VA, CONF, LOG, CHECKPOINT, DEFAULTS
    if reference and (handoff.DWD or URL.rstrip('/') != LOCAL_URL):
        raise ValueError('Reference characters require a local Tela engine')
    REF2VA = reference
    CONF = PUBLIC_CONF.with_name('engine-ref2va.json') if reference else PUBLIC_CONF
    LOG = PUBLIC_LOG.with_name('tela-ref2va.log') if reference else PUBLIC_LOG
    if reference and os.getenv('H3_REFMOD') == '1':
        # Native model resolution logs paths. Web serves everything under runtime.
        LOG = ROOT / 'diagnostics/tela-ref2va.log'
    CHECKPOINT = REF_CHECKPOINT if reference else PUBLIC_CHECKPOINT
    DEFAULTS = REF_DEFAULTS if reference else PUBLIC_DEFAULTS


select_profile(REF2VA)

CHOICES = {
    'video_decoder': tuple(VIDEO_DECODERS),
    'vae_dec': ('int8', 'int4'), 'vae_enc': ('int8', 'fp16'),
    'cuda_graph': ('off', 'on', 'auto'), 'spark': ('off', 'on'),
    'step_cache': ('off', 'reuse', 'tea'), 'ref_cache': ('off', 'on'),
    'encode_cache': ('on', 'off'), 'sampler': ('euler', 'euler_ancestral', 'piflow'),
    'encode_quality': ('fast', 'quality'),
}


def valid_dialog_refresh(value):
    return (isinstance(value, dict) and value.keys() == {'mode', 'seconds'}
            and value['mode'] in ('timed', 'every_turn')
            and type(value['seconds']) is int and 30 <= value['seconds'] <= 300)


def _stored(*, initialize=False):
    cfg = deepcopy(DEFAULTS)
    notices = []
    try:
        saved = json.loads(CONF.read_text(encoding='utf-8-sig'))
        if not isinstance(saved, dict):
            raise ValueError('Expected a settings object')
        # Migrate the former default once, preserving every other saved field.
        # The version also allows users to select 384x640 again after migration.
        if ('portrait_default_version' not in saved
                and (saved.get('width'), saved.get('height')) == (384, 640)):
            with _write_lock:
                saved = json.loads(CONF.read_text(encoding='utf-8-sig'))
                if ('portrait_default_version' not in saved
                        and (saved.get('width'), saved.get('height')) == (384, 640)):
                    saved.update(width=384, height=512, portrait_default_version=1)
                    try:
                        storage.atomic_json(CONF, saved)
                    except OSError as exc:
                        notices.append(f'Cannot persist portrait default migration. {exc}')
        cfg.update(saved)
        # Old versions wrote their factory pair even on unrelated saves.
        if 'anchor_auto' not in saved and 'anchor' in saved:
            cfg['anchor_auto'] = saved['anchor'] == dict(enabled=False, strength=0.25)
            # An old enabled switch with untouched numeric default has no
            # provenance. Honor it at its saved size, not as a global preset.
            if saved['anchor'] == dict(enabled=True, strength=0.25):
                cfg['legacy_anchor_grid'] = [cfg['width'], cfg['height']]
        if not valid_dialog_refresh(cfg['dialog_refresh']):
            cfg['dialog_refresh'] = DEFAULTS['dialog_refresh'].copy()
            notices.append('Invalid Dialog Refresh setting. Using the profile default.')
        if saved.get('ref_mode') not in (None, DEFAULTS['ref_mode']):
            notices.append('Wrong model in saved settings. Restored profile LoRAs and shift.')
            cfg.update(loras=DEFAULTS['loras'], shift=DEFAULTS['shift'], comfyui_path=DEFAULTS['comfyui_path'],
                       base_model=DEFAULTS.get('base_model', default_base()))
        elif 'loras' not in saved or 'shift' not in saved:
            notices.append('Missing LoRAs or shift. Filled missing fields from profile defaults.')
    except FileNotFoundError:
        notices.append('Missing settings file. Using profile defaults.')
        if initialize and REF2VA:
            with _write_lock:
                if CONF.exists():
                    return _stored()
                try:
                    CONF.parent.mkdir(exist_ok=True)
                    storage.atomic_json(CONF, cfg)
                    notices[-1] = f'Created {CONF.name} with private defaults.'
                except OSError as exc:
                    notices.append(f'Cannot initialize settings. {exc}')
    except (OSError, ValueError, RecursionError) as exc:
        notices.append(f'Cannot read {CONF.name}. Using profile defaults. {exc}')
    cfg['ref_mode'] = DEFAULTS['ref_mode']
    render_profiles.bind_catalog(cfg)
    key = cfg.get('base_model')
    if key not in base_ids() or (local_preset(cfg) and not _base_available(key, checkpoint_for(cfg))):
        if key:
            notices.append('Unknown or unavailable base model. Restored the profile default.')
        cfg.update(base_model=default_base(), steps=DEFAULTS['steps'], shift=DEFAULTS['shift'],
                   loras=deepcopy(DEFAULTS['loras']))
    if standalone(cfg):
        preset = local_preset(cfg)
        if cfg['loras'] or cfg['steps'] != preset.settings['steps']:
            notices.append('Restored standalone steps and removed external adapters.')
        cfg.update(loras=[], steps=preset.settings['steps'])
    else:
        cfg['loras'] = loras.normalize(cfg['loras'], REF2VA, REF_LORA, DEFAULTS['loras'][0], warnings=notices)
    try:
        loras.shift(cfg['shift'])
    except ValueError:
        cfg['shift'] = DEFAULTS['shift']
        notices.append(f"Invalid shift. Restored {cfg['shift']}.")
    if notices and _notices.get(CONF) != notices:
        logging.getLogger(__name__).warning('%s: %s', CONF.name, ' '.join(notices))
        _notices[CONF] = notices
    if not isinstance(cfg.get('debug'), dict):
        cfg['debug'] = {}
    cfg['debug'] = {**DEFAULTS.get('debug', {}), **(cfg.get('debug') or {})}
    if standalone(cfg) or key != cfg['base_model']:
        cfg['debug'].pop('steps', None)
    try:
        dimensions(cfg)
    except ValueError:
        cfg.update(width=DEFAULTS['width'], height=DEFAULTS['height'])
    for key in ('video_decoder', 'vae_dec'):
        if cfg[key] not in CHOICES[key]:
            cfg[key] = DEFAULTS[key]
    if os.getenv('H3_DIT_QUANT'):
        cfg['dit_quant'] = os.environ['H3_DIT_QUANT']
    return cfg


def decoder_override():
    if handoff.DWD:
        return None
    value = os.getenv('H3_VIDEO_DECODER') or None
    if value and value not in VIDEO_DECODERS:
        raise ValueError('H3_VIDEO_DECODER must be one of ' + ', '.join(VIDEO_DECODERS))
    return value


def resolve_anchor(cfg):
    size = dimensions(cfg)
    legacy = cfg.get('legacy_anchor_grid')
    if legacy and legacy != list(size):
        cfg['anchor_auto'] = True
        cfg.pop('legacy_anchor_grid')
    if cfg.get('anchor_auto'):
        cfg['anchor'] = default_anchor(*size)


def _effective(cfg):
    overrides = config.video_overrides()
    if decoder := decoder_override():
        overrides = {**overrides, 'video_decoder': decoder}
    if 'steps' in overrides and 'steps' in cfg.get('debug', {}):
        cfg = dict(cfg, debug={k: v for k, v in cfg['debug'].items() if k != 'steps'})
    cfg = {**cfg, **overrides}
    resolve_anchor(cfg)
    return cfg


def load():
    return _effective(_stored(initialize=True))


def dimensions(cfg):
    pair = cfg['width'], cfg['height']
    if any(type(n) is not int or not 256 <= n <= 1280 or n % 32 for n in pair):
        raise ValueError('宽和高必须为 256 到 1280 之间的 32 的倍数')
    return pair


# Tela takes width x height on every request, not on the serve command.
# Keep a single immutable pair until the next successful engine start.
def activate(cfg):
    global resolution, active_spark, active_steps, active_generation, active_vae_enc, CHECKPOINT
    global active_loras
    active_loras = deepcopy(cfg.get('loras', DEFAULTS['loras']))
    CHECKPOINT = str(checkpoint_for(cfg))
    active_vae_enc = cfg.get('vae_enc', DEFAULTS['vae_enc'])
    resolution = dimensions(cfg)
    active_steps = int(cfg.get('steps') or DEFAULTS['steps'])
    active_generation = {k: cfg.get(k) or DEFAULTS[k] for k in STARTUP_GENERATION_KEYS}
    active_spark = {k: cfg.get(k, DEFAULTS[k]) for k in SPARK_KEYS}


SPARK_KEYS = ('spark', 'spark_min_rows', 'spark_topk', 'spark_warmup')


def generation_options(debug=None):
    # Snapshot once per request. The publisher uses this same clip's CRF.
    overrides = validate_debug(debug or {})
    overrides.pop('prompt_version', None)  # Text assembly only.
    overrides.pop('rtx_upscale', None)  # Publication only.
    overrides.pop('output_volume', None)  # Publication audio gain only.
    overrides.pop('world_cutscene_seconds', None)  # Director budget, never a Tela option.
    return dict(active_generation, steps=active_steps, cfg=1.0, crf=DEFAULT_CRF) | overrides


def resolve_spark(payload):
    """Use the startup snapshot even for legacy clients sending overrides."""
    payload.update(active_spark)
    return payload


def public_config(cfg):
    # Legacy clients could persist unvalidated values. Ignore a bad field
    # without losing other valid overrides or rewriting the user's file.
    debug = {}
    for key, value in (cfg.get('debug') or {}).items():
        if key == 'swiglu_quant' and type(value) is bool:
            value = 'on' if value else 'off'
        try:
            debug.update(validate_debug({key: value}))
        except (ValueError, TypeError, OverflowError):
            continue
    return dict(cfg, debug=debug)


def size():
    w, h = resolution
    return f'{w}x{h}'


activate(_effective(_stored()))


def validate_debug(options):
    if not isinstance(options, dict):
        raise ValueError('调试选项格式错误')
    result = {}
    for key, value in options.items():
        if key not in DEBUG_KEYS or value is None or (isinstance(value, str) and not value.strip()):
            continue
        if key in CHOICES and value not in CHOICES[key]:
            raise ValueError(f'{key} 只能是 {CHOICES[key]}')
        if key == 'prompt_version' and value not in ('v1', 'v2'):
            raise ValueError('Prompt version must be v1 or v2')
        if key == 'rtx_upscale':
            from .upscale import normalize
            value = normalize(value)
            if value == 'off':
                continue
        if key == 'swiglu_quant' and value not in ('on', 'off'):
            raise ValueError('swiglu_quant 只能是 on 或 off')
        if key == 'prompt-neg' and not isinstance(value, str):
            raise ValueError('prompt-neg 必须是文本')
        if key == 'cfg':
            if type(value) not in (int, float, str):
                raise ValueError('CFG 必须为非负数')
            value = float(value)
            if not math.isfinite(value) or not 0 <= value <= 3.4028234e38:
                raise ValueError('CFG 必须为有限非负数')
        if key == 'output_volume':
            if type(value) is bool or (type(value) is not int and not (isinstance(value, str) and value.isdecimal())):
                raise ValueError('output_volume 必须是 0–100 的整数')
            value = int(value)
            if not 0 <= value <= 100:
                raise ValueError('output_volume 必须在 0–100 之间')
        if key in ('steps','crf','world_cutscene_seconds'):
            if type(value) is not int and not (isinstance(value, str) and value.isdecimal()):
                raise ValueError(f'{key} 必须是整数')
            value = int(value)
            if key == 'world_cutscene_seconds' and not 5 <= value <= MAX_WORLD_SECONDS:
                raise ValueError(f'世界过场时长范围为 5 到 {MAX_WORLD_SECONDS} 秒')
            if key == 'crf' and not 0 <= value <= 51:
                raise ValueError('CRF 范围为 0 到 51')
            if key == 'steps' and not 1 <= value <= 16:
                raise ValueError('步数范围为 1 到 16')
        result[key] = value
    return result


def _startup_preset(key):
    preset = render_profiles.local_presets().get(key) if isinstance(key, str) else None
    if preset is None:
        raise ValueError('Unknown startup preset for this library')
    if preset.baked:
        return dict(preset.settings, base_model=key, loras=[])
    profile = render_profiles.recipe('private' if REF2VA else 'public', key, preset.settings['steps'])
    if not profile.adapter.present(profile.lora):
        raise ValueError(f'Missing preset adapter: {profile.lora}')
    layer = dict(path=profile.lora.as_posix(), mode='fold', strength=1, enabled=True)
    return dict(preset.settings, base_model=key, loras=[layer])


def save(cfg):
    if cfg and set(cfg) == {'base_model'} and standalone(cfg):
        cfg = {'startup_preset': cfg['base_model']}
    preset = 'startup_preset' in (cfg or {})
    if preset:
        if len(cfg) != 1:
            raise ValueError('Apply a startup preset separately')
        cfg = _startup_preset(cfg['startup_preset'])
    data = {}
    for k, v in (cfg or {}).items():
        if k == 'ref_mode' and v != DEFAULTS['ref_mode']:
            raise ValueError('Settings belong to a different model')
        if k == 'shift':
            v = loras.shift(v)
        if k == 'debug':
            if isinstance(v, dict) and v and v.keys() <= set(SPARK_KEYS):
                continue  # A legacy Spark-only POST must not clear saved steps.
            v = validate_debug(v)
        if k == 'dialog_refresh' and not valid_dialog_refresh(v):
            raise ValueError('Expected timed or every_turn and an integer interval of 30–300 seconds')
        if k == 'keep_warm_enabled' and type(v) is not bool:
            raise ValueError('Expected boolean keep_warm_enabled')
        if k == 'anchor_auto' and type(v) is not bool:
            raise ValueError('anchor_auto must be boolean')
        if k == 'anchor':
            if not isinstance(v, dict) or type(v.get('enabled')) is not bool:
                raise ValueError('Anchor 开关必须为布尔值')
            strength = v.get('strength', 0.25)
            if type(strength) not in (int,float) or not 0 <= strength <= 1:
                raise ValueError('Anchor 强度范围为 0 到 1')
            if v['enabled'] and handoff.mode() != 'latent':
                raise ValueError('Anchor 需要 latent 续接')
            v = dict(enabled=v['enabled'], strength=strength)
        if k not in DEFAULTS:
            continue
        if k == 'base_model' and v not in base_ids():
            raise ValueError(f'{k} 只能是 {base_ids()}')
        if k == 'base_model' and local_preset(cfg) and not _base_available(v, checkpoint_for(cfg)):
            raise ValueError('Selected local checkpoint or adapter unavailable')
        if k in CHOICES and v not in CHOICES[k]:
            raise ValueError(f'{k} 只能是 {CHOICES[k]}')
        if k == 'video_decoder' and decoder_override():
            continue  # Older clients may send back the entire effective profile.
        if k == 'steps':
            v = max(1, min(16, int(v)))
        if k == 'spark_min_rows':
            v = int(v)
            if not 0 <= v <= 2147483647:
                raise ValueError(k)
        if k in ('spark_topk', 'spark_warmup'):
            v = float(v)
            if not math.isfinite(v) or not (0 < v < 1 if k == 'spark_topk' else 0 <= v <= 1):
                raise ValueError(k)
        data[k] = v
    if not data and (cfg or {}).get('restore_default_adapters') is not True:
        return load()
    with _write_lock:
        current = _stored()
        target = dict(current, **data)
        baked = standalone(target)
        if baked and not preset:
            if target['loras'] != [] or cfg.get('restore_default_adapters'):
                raise ValueError('Standalone checkpoints do not accept external adapters')
            if target['steps'] != local_preset(target).settings['steps'] or 'steps' in target['debug']:
                raise ValueError('Use the standalone preset step count')
            if not standalone(current):
                raise ValueError('Apply the standalone preset separately')
        if standalone(current) and not baked and not preset:
            # Never carry the empty adapter stack into a standard checkpoint.
            data.setdefault('steps', DEFAULTS['steps'])
            data.setdefault('shift', DEFAULTS['shift'])
            data.setdefault('loras', DEFAULTS['loras'])
        # Factory rollback must work even before the bundled model is installed.
        if preset:
            # The preset supplies the pinned adapter, never a client-supplied path.
            data['debug'] = {k: v for k, v in current['debug'].items()
                             if k not in ('steps', 'cfg', *STARTUP_GENERATION_KEYS)}
        elif cfg.get('restore_default_adapters') is True:
            data.update(comfyui_path=DEFAULTS['comfyui_path'], loras=DEFAULTS['loras'])
        elif 'comfyui_path' in data or 'loras' in data:
            if 'loras' in data and not baked:
                fallback = ref_adapter(current) if REF2VA and not standalone(current) else DEFAULTS['loras'][0]
                data['loras'] = loras.normalize(data['loras'], REF2VA, REF_LORA, fallback)
            info, files = loras.catalog(data.get('comfyui_path', current['comfyui_path']))
            data['comfyui_path'] = info['comfyui_path']
            if 'loras' in data:
                loras.validate_sources(data['loras'], files, current['loras'], DEFAULTS['loras'])
        if 'debug' in data:
            data['debug'].update({k: v for k, v in current['debug'].items() if k in SPARK_KEYS})
        if 'anchor' in data:
            data.setdefault('anchor_auto', False)
        cfg = {**current, **data}
        if 'anchor_auto' in data:
            cfg.pop('legacy_anchor_grid', None)
        resolve_anchor(cfg)
        CONF.parent.mkdir(exist_ok=True)
        storage.atomic_json(CONF, cfg)
        render_profiles.bind_catalog(cfg)
        _notices.pop(CONF, None)
    return _effective(cfg)


def default_budgets():
    return '18gb', '64gb'


def full_depth_only():
    size, sha = FULL_DEPTH_SPLIT
    if not TELA.is_file() or TELA.stat().st_size != size:
        return False
    with TELA.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest() == sha


def check_decoder(cfg):
    decoder = VIDEO_DECODERS[cfg.get('video_decoder', 'standard')]
    if decoder:
        if full_depth_only():
            raise RuntimeError('This Tela build requires the standard video decoder. '
                               'Set H3_VIDEO_DECODER=standard before launching Web.')
        path, depth, size = decoder
        if not path.is_file() or path.stat().st_size != size:
            raise RuntimeError(f'{cfg["video_decoder"].upper()} 权重缺失或大小不符，请检查 {path}')
        if depth == 24 and dimensions(cfg) != (384, 640):
            raise RuntimeError('Sol-24L 仅支持 384×640，请调整分辨率或切换解码器')
    return decoder


def ref_adapter(cfg):
    if standalone(cfg):
        return None
    rows = cfg.get('loras', [])
    if not isinstance(rows, list):
        raise ValueError('Expected a LoRA list')
    for row in rows:
        if (isinstance(row, dict) and isinstance(row.get('path'), str)
                and loras.is_accelerator(row['path'], REF_LORA)):
            return dict(strength=1, mode='fold') | row
    return REF_DEFAULTS['loras'][0].copy()


def check_assets(cfg=None):
    cfg = load() if cfg is None else cfg
    key = cfg.get('base_model', default_base())
    if key not in base_ids():
        raise ValueError('Unknown checkpoint for this library')
    checkpoint = Path(checkpoint_for(cfg))
    if preset := local_preset(cfg):
        if not _base_available(key, checkpoint):
            raise ValueError('Invalid local checkpoint or adapter')
        if preset.baked and (cfg.get('loras') != [] or cfg.get('steps') != preset.settings['steps']
                             or 'steps' in cfg.get('debug', {})):
            raise ValueError('Expected standalone settings without adapters or step overrides')
    if REF2VA:
        assets = [] if preset else [('H3_REF_CHECKPOINT', checkpoint)]
        if row := ref_adapter(cfg):
            assets.append(('H3_REF_LORA', Path(row['path'])))
        for name, path in assets:
            if not path.is_file() or not path.stat().st_size:
                raise ValueError(f'Missing Ref2VA asset {name}: {path}')
            if loras.incompatible(str(path), True, REF_LORA):
                raise ValueError(f'{name} must be a Ref2VA asset: {path}')
    elif not checkpoint.is_file() or not checkpoint.stat().st_size:
        raise ValueError(f'Missing base model: {checkpoint}')


def args(cfg):
    if cfg.get('ref_mode') not in (None, DEFAULTS['ref_mode']):
        raise ValueError('Startup settings belong to a different model')
    check_assets(cfg)
    rows = [] if standalone(cfg) else loras.normalize(
        cfg.get('loras', DEFAULTS['loras']), REF2VA, REF_LORA, DEFAULTS['loras'][0])
    shift = loras.shift(cfg.get('shift', DEFAULTS['shift']))
    return serve_args(cfg, checkpoint=checkpoint_for(cfg), port=PORT, shift=shift,
                      lora_mode='fold' if REF2VA else os.getenv('H3_LORA_MODE'), rows=rows)


def serve_args(cfg, *, checkpoint, port, shift, lora_mode, rows=None):
    """Serialize one resolved launch profile without activating or saving it."""
    a = [str(TELA), 'serve', '--listen', f'127.0.0.1:{port}']
    decoder = VIDEO_DECODERS[cfg.get('video_decoder', 'standard')]
    if decoder:
        # Tela resets precision when parsing a decoder path. Set quantization afterwards.
        a += ['--video-vae-decode', str(decoder[0])]
    a += [
         '--checkpoint', str(checkpoint), '--text-encoder', TEXT_ENCODER,
         '--quant', f"dit={cfg['dit_quant']}", '--quant', f"text={cfg['text_quant']}",
         '--quant', f"vae-video-dec={cfg['vae_dec']}", '--quant', f"vae-video-enc={cfg['vae_enc']}",
         '--steps', str(cfg['steps']), '--cfg', '1', '--sampler', cfg['sampler'], '--shift', shift,
         '--spark', cfg['spark']]
    if cfg.get('attn_quant'):
        a += ['--quant', f"attn={cfg['attn_quant']}"]
    rows = cfg.get('loras', DEFAULTS['loras']) if rows is None else rows
    for row in rows:
        if row.get('enabled', True):
            a += ['--lora', f"{row['path']}:{row['strength']}:{lora_mode or row['mode']}"]
    a += ['--spark-min-rows', str(cfg['spark_min_rows']), '--spark-topk', str(cfg['spark_topk']),
          '--spark-warmup', str(cfg['spark_warmup'])]
    vram_budget, ram_budget = default_budgets()
    a += ['--cuda-graph', cfg['cuda_graph'], '--step-cache', cfg['step_cache'],
          '--encode-cache', cfg['encode_cache'], '--ref-cache', cfg['ref_cache'],
          '--vram-budget', os.getenv('H3_VRAM_BUDGET') or vram_budget, '--preview', 'off',
          '--ram-budget', os.getenv('H3_RAM_BUDGET') or ram_budget]
    return a


def check_profile(h, cfg=None):
    global _ref_verified, split_history_dynamic
    advertised = h.get('split_history_dynamic')
    split_history_dynamic = (h.get('ready') is True and advertised
                             if type(advertised) is bool else None)
    if REF2VA and h.get('ready'):
        if _ref_process is None or _ref_process.poll() is not None:
            raise RuntimeError('Ref2VA cannot reuse an unverified Tela listener')
        if not _ref_verified:
            # Tela 0.5.19 health omits the weights. Check this process's fresh
            # ready banner, including adapters after the first row. Never
            # match the launch arguments or a subsequently edited setting.
            log = LOG.read_text(encoding='utf8', errors='replace')
            model = 'tela serve: ready model=' + Path(checkpoint_for(cfg)).name + ' '
            native = log.partition('\n')[2]
            banner = native.partition(model)[0].partition('LoRAs')[2]
            row = _ref_adapter
            if row is None:
                if not cfg or not standalone(cfg) or model not in native or not re.match(r'\s*none\s*(?:\n|$)', banner):
                    raise RuntimeError('Cannot verify standalone checkpoint and empty adapter stack')
                _ref_verified = True
                return
            adapter = (r'(?<!\w)' + re.escape(Path(row['path']).stem)
                       + r'\s+(-?\d+(?:\.\d+)?)\s+' + row['mode'] + r'\b')
            applied = re.search(adapter, banner)
            if model not in native or not applied or float(applied[1]) != row['strength']:
                detail = 'folded' if row['mode'] == 'fold' else row['mode']
                raise RuntimeError(f'Cannot verify Ref2VA checkpoint and {detail} ref2v LoRA in {LOG}')
            _ref_verified = True


def fast_start_probe(proc):
    return proc is not None and os.getenv('H3_FAST_ENGINE_PROBE', '1') == '1'


def health(timeout=3, *, starting=False):
    try:
        if starting:
            # Only a Web-owned child can take this path. A refused Windows
            # loopback connect may retry for seconds before returning. Once
            # connected, preserve the caller's full response timeout.
            conn = http.client.HTTPConnection('127.0.0.1', PORT, timeout=.05)
            try:
                conn.connect()
                conn.sock.settimeout(timeout)
                conn.request('GET', '/health')
                with conn.getresponse() as response:
                    if response.status == 200:
                        return json.loads(response.read().decode())
                    return None
            finally:
                conn.close()
        with urllib.request.urlopen(f'http://127.0.0.1:{PORT}/health', timeout=timeout) as r:
            return json.loads(r.read().decode())
    except Exception:
        return None


def pid_on_port():
    try:
        out = subprocess.run(['netstat', '-ano'], capture_output=True, text=True,
                             encoding='locale', errors='replace', timeout=10).stdout
        for line in out.splitlines():
            cols = line.split()
            if (len(cols) == 5 and cols[0] == 'TCP' and cols[1] == f'127.0.0.1:{PORT}'
                    and cols[2] == '0.0.0.0:0' and cols[-1].isdigit()):
                return int(cols[-1])
    except Exception:
        pass
    return None


# Keep the process handle open while checking the executable and exact command
# arguments. A reused PID or another listener with the same basename is unsafe.
_OWNER_CHECK = r"""
function Test-TelaOwner([string]$Path, [string]$CommandLine) {
    if (!$Path -or !$CommandLine) { return $false }
    if ([IO.Path]::GetFullPath($Path) -ne [IO.Path]::GetFullPath($env:H3_STOP_EXE)) { return $false }
    $parts = @([regex]::Matches($CommandLine, '(?:[^\s"]+|"[^"]*")+') | ForEach-Object { $_.Value.Trim('"') })
    if ($parts.Count -lt 6 -or $parts[1] -ne 'serve') { return $false }
    $listen = [array]::IndexOf($parts, '--listen')
    $encoder = [array]::IndexOf($parts, '--text-encoder')
    if ($listen -ne [array]::LastIndexOf($parts, '--listen') -or
        $encoder -ne [array]::LastIndexOf($parts, '--text-encoder') -or
        $listen -lt 2 -or $encoder -lt 2 -or $encoder+1 -ge $parts.Count -or
        $parts[$listen+1] -ne $env:H3_STOP_LISTEN) { return $false }
    if ($env:H3_OWNER_CHECKPOINT) {
        $checkpoint = [array]::IndexOf($parts, '--checkpoint')
        if ($checkpoint -lt 2 -or $checkpoint+1 -ge $parts.Count -or
            $checkpoint -ne [array]::LastIndexOf($parts, '--checkpoint') -or
            [IO.Path]::GetFullPath($parts[$checkpoint+1]) -ne [IO.Path]::GetFullPath($env:H3_OWNER_CHECKPOINT)) { return $false }
    }
    $model = $parts[$encoder+1]
    return [IO.Path]::IsPathRooted($model) -and
        [IO.Path]::GetFullPath($model) -eq [IO.Path]::GetFullPath($env:H3_STOP_ENCODER)
}
"""


def stop_ref():
    if _ref_process is not None and _ref_process.poll() is None:
        _ref_process.terminate()
        _ref_process.wait(timeout=15)


def verify_listener(pid, *, stop=False):
    if REF2VA:
        if _ref_process is None or _ref_process.poll() is not None or _ref_process.pid != pid:
            raise RuntimeError('Refusing to stop an unrelated Tela listener')
        return stop_ref() if stop else True
    check = _OWNER_CHECK + r"""
    $ErrorActionPreference='Stop'
    $p=Get-Process -Id $env:H3_STOP_PID -ErrorAction SilentlyContinue
    if (!$p) {exit 3}
    $null=$p.Handle
    $c=Get-CimInstance Win32_Process -Filter "ProcessId=$($p.Id)"
    if (!(Test-TelaOwner $p.Path $c.CommandLine)) {throw 'Unknown Tela listener'}
    if ($env:H3_OWNER_STOP -eq '1') {
        $p.Kill()
        if (!$p.WaitForExit(15000)) {throw 'Tela exit timeout'}
    }
    """
    try:
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',check],
                       env=dict(os.environ, H3_STOP_PID=str(pid), H3_STOP_EXE=str(TELA.resolve()),
                                H3_OWNER_CHECKPOINT=CHECKPOINT, H3_OWNER_STOP=str(int(stop)),
                                H3_STOP_LISTEN=f'127.0.0.1:{PORT}', H3_STOP_ENCODER=TEXT_ENCODER),
                       check=True, timeout=25, creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.SubprocessError as exc:
        if isinstance(exc, subprocess.CalledProcessError) and exc.returncode == 3:
            return False
        raise RuntimeError('Could not verify the local Tela process, checkpoint and text encoder.') from exc
    return True


def stop_listener(pid):
    verify_listener(pid, stop=True)


def stop():
    pid = pid_on_port()
    if pid:
        stop_listener(pid)
    return pid_on_port() is None


def launch(cfg=None):
    global _ref_process, _ref_verified, _ref_adapter
    if os.getenv('H3_WEB_ONLY') == '1':
        raise RuntimeError('Tela is disabled in web-only mode')
    cfg = cfg or load()
    command = args(cfg)
    render_profiles.verify_local(cfg)
    decoder = check_decoder(cfg)
    env = dict(os.environ)
    if decoder:
        env['H3_VAE_DEPTH'] = str(decoder[1])
    else:
        env.pop('H3_VAE_DEPTH', None)
    env.setdefault('COMFYUI_MODELS', str(MODELS))
    env.setdefault('TELA_MODELS', str(ROOT/'runtime/models'))
    LOG.parent.mkdir(exist_ok=True)
    if pid_on_port():
        raise RuntimeError(f'The local Tela port is busy ({PORT})')
    with LOG.open('wb' if REF2VA else 'ab') as f:
        flags = ' '.join(f'{flag} {command[i+1]}' for i, flag in enumerate(command)
                         if flag in ('--shift', '--lora'))
        f.write(f'profile={"ref2va" if REF2VA else "fl2va"} checkpoint={checkpoint_for(cfg)} {flags}\n'.encode())
        f.flush()
        proc = subprocess.Popen(command, stdout=f, stderr=f, stdin=subprocess.DEVNULL,
                                env=env, cwd=str(ROOT), creationflags=0x00000008)
    if REF2VA:
        _ref_adapter = ref_adapter(cfg)
        _ref_process, _ref_verified = proc, False
    return proc


def start(cfg=None):
    cfg = cfg or load()
    proc = launch(cfg)
    try:
        return wait_ready(proc, cfg)
    except Exception:
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=15)
        raise


def startup_timeout(cfg):
    if not os.getenv('H3_ENGINE_START_TIMEOUT_S'):
        preset = local_preset(cfg)
        if preset:
            return max(START_TIMEOUT, preset.timeout)
    return START_TIMEOUT


def wait_ready(proc, cfg):
    timeout = startup_timeout(cfg)
    deadline = time.monotonic() + timeout
    fast = fast_start_probe(proc)
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Tela 启动失败，请查看 {LOG}")
        h = health(starting=True) if fast else health()
        if h and h.get('ready'):
            check_profile(h, cfg)
            activate(cfg)
            return h
        time.sleep(.06 if fast else .5)
    raise TimeoutError(f'Tela 未在 {timeout} 秒内就绪')


def restart(cfg=None):
    cfg = cfg or load()
    args(cfg)
    check_decoder(cfg)
    render_profiles.verify_local(cfg)
    if not stop():
        raise RuntimeError('Tela listener still active')
    return start(cfg)


def generation_status(ready, cfg=None):
    cfg = cfg or load()
    spark = active_spark if ready else {k: cfg[k] for k in SPARK_KEYS}
    return dict(resolution=size(), saved_resolution=f"{cfg['width']}x{cfg['height']}",
                decoder_override=decoder_override(),
                spark=dict(source='startup', values=spark, pending=any(cfg[k] != spark[k] for k in SPARK_KEYS)),
                cache_defaults={key: (active_generation if ready else cfg)[key]
                                for key in ('step_cache', 'ref_cache')},
                ready=ready, default_steps=active_steps if ready else cfg['steps'],
                **({'ref_mode': 'ref2va'} if REF2VA else {}))


def status():
    h = health()
    cfg = public_config(load())
    ready = bool(h and h.get('ready'))
    if REF2VA:
        ready = ready and _ref_verified and _ref_process.poll() is None
    catalog = base_catalog()
    return {'port': PORT, 'pid': pid_on_port(), 'health': h,
            **generation_status(ready, cfg),
            'base_model': cfg.get('base_model'), 'active_base_model': active_base_key(),
            'base_models': catalog, 'base_default': base_key({'base_model': DEFAULTS.get('base_model')}),
            'config': cfg, 'defaults': DEFAULTS, 'comfyui_paths': loras.suggestions(),
            'config_warnings': _notices.get(CONF, []),
            'required_lora': (ref_adapter(cfg) or {}).get('path') if REF2VA else None,
            'choices': {k: list(v) for k, v in CHOICES.items()}, 'log': str(LOG)}
