"""Tela 引擎启动参数管理：保存配置、查看运行态、重启、重置。

启动级参数（改动后必须重启 Tela 才生效）：
  width / height   输出宽高，32 的倍数
  video_decoder  standard | fast8 | sol24  视频 VAE 解码器（36、8 或 24 层）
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
import functools, json, os, threading, math, subprocess, time, urllib.request
from pathlib import Path
from . import config, handoff, loras, storage

ROOT = Path(__file__).resolve().parent.parent
# Alternate video decoders share the same precision selector. Each entry
# supplies the checkpoint, transformer depth and expected file size in bytes.
VIDEO_DECODERS = {
    'standard': None,
    'fast8': (ROOT / 'runtime/models/h3-fast8-convrot.safetensors', 8, 564_402_728),
    'sol24': (Path('C:/H3LiveChat-isolated/vae-fast-20261221/vae/h3-24-convrot.safetensors'),
              24, 1_642_076_712),
}
CONF = ROOT / 'runtime' / ('engine-dwd.json' if handoff.DWD else 'engine.json')
LOG = ROOT / 'runtime' / ('tela-dwd.log' if handoff.DWD else 'tela-current.log')
PORT = int(os.getenv('H3_TELA_PORT') or (8767 if handoff.DWD else 8766))
LOCAL_URL = f'http://127.0.0.1:{PORT}'
URL = os.getenv('H3_TELA_URL', LOCAL_URL)
if handoff.DWD:
    TELA = Path(os.getenv('H3_TELA_EXE') or ROOT / 'bin' / 'tela-dwd.exe')
elif handoff.mode() == 'latent':
    binary = 'tela-live7-split.exe' if os.getenv('H3_SPLIT_HISTORY') == '1' else 'tela-live7-anchor.exe'
    TELA = Path(os.getenv('H3_HANDOFF_TELA') or ROOT / 'bin' / binary)
else:
    TELA = Path(os.getenv('H3_TELA_EXE') or ROOT / 'bin' / 'tela.exe')
TELA = TELA.resolve()
CHECKPOINT = os.getenv('H3_CHECKPOINT') or str(loras.MODELS/'diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors')
TEXT_ENCODER = str(Path(os.getenv('H3_TEXT_ENCODER') or ROOT/'runtime/models/qwen32-int4.safetensors').resolve())
START_TIMEOUT = max(1, int(os.getenv('H3_ENGINE_START_TIMEOUT_S','120')))
_write_lock = threading.Lock()
STARTUP_GENERATION_KEYS = ('step_cache', 'ref_cache', 'sampler')
DEBUG_KEYS = {*STARTUP_GENERATION_KEYS, 'steps', 'crf', 'swiglu_quant', 'cfg', 'prompt-neg', 'world_cutscene_seconds', 'rtx_upscale', 'output_volume', 'prompt_version'}
DEFAULT_WORLD_SECONDS = 30
MAX_WORLD_SECONDS = 60
DEFAULT_CRF = 27
DWD_OPTIONS = dict(steps=2, sampler='piflow', cfg=1.0, shift='12/3', dwd_adapter='startup')
DWD_FIXED = ('steps', 'sampler', 'spark', 'loras', 'anchor', 'comfyui_path', 'vae_dec', 'video_decoder')

DEFAULTS = {
    **config.VIDEO_DEFAULTS, 'keep_warm_enabled': True,
    'comfyui_path': loras.DEFAULT_COMFYUI,
    'loras': [dict(path=loras.BASELINE, strength=1, mode='fold')],
    'debug': {'prompt_version': 'v2'}, 'anchor': dict(enabled=False, strength=0.25),
    'video_decoder': 'fast8',
    'vae_dec': 'int8', 'vae_enc': 'int8', 'dit_quant': os.getenv('H3_DIT_QUANT') or 'w4a4', 'text_quant': 'w4a8',
    'attn_quant': '',
    'cuda_graph': 'auto', 'spark': 'on', 'spark_min_rows': 4096, 'spark_topk': 0.2, 'spark_warmup': 0.2,
    'step_cache': 'off', 'ref_cache': 'off', 'encode_cache': 'on',
    'sampler': 'euler',
}
if handoff.DWD:
    DEFAULTS.update(vae_dec='int8', steps=DWD_OPTIONS['steps'], sampler=DWD_OPTIONS['sampler'], loras=[],
                    dit_quant=os.getenv('H3_DIT_QUANT') or 'w4a8')
CHOICES = {
    'video_decoder': tuple(VIDEO_DECODERS),
    'vae_dec': ('int8', 'int4'), 'vae_enc': ('int8', 'fp16'),
    'cuda_graph': ('off', 'on', 'auto'), 'spark': ('off', 'on'),
    'step_cache': ('off', 'reuse', 'tea'), 'ref_cache': ('off', 'on'),
    'encode_cache': ('on', 'off'), 'sampler': ('euler', 'euler_ancestral', 'piflow'),
    'attn_quant': ('', 'fp4'),
}


def profile(cfg):
    if not handoff.DWD:
        return cfg
    fixed = {k: DEFAULTS[k] for k in DWD_FIXED}
    return dict(cfg, **fixed, debug={k: v for k, v in (cfg.get('debug') or {}).items() if k not in DWD_OPTIONS})


def _stored():
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(CONF.read_text(encoding='utf-8-sig')))
    except Exception:
        pass
    cfg['debug'] = {**DEFAULTS.get('debug', {}), **(cfg.get('debug') or {})}
    try:
        dimensions(cfg)
    except ValueError:
        cfg.update(width=DEFAULTS['width'], height=DEFAULTS['height'])
    for key in ('video_decoder', 'vae_dec'):
        if cfg[key] not in CHOICES[key]:
            cfg[key] = DEFAULTS[key]
    if os.getenv('H3_DIT_QUANT'):
        cfg['dit_quant'] = os.environ['H3_DIT_QUANT']
    if os.getenv('H3_ATTN_QUANT'):
        cfg['attn_quant'] = os.environ['H3_ATTN_QUANT']
    if os.getenv('H3_PORTABLE') == '1':
        if os.getenv('H3_VAE_ENCODER') in CHOICES['vae_enc']:
            cfg['vae_enc'] = os.environ['H3_VAE_ENCODER']
        # A saved settings file may predate a move of the whole portable folder.
        for row in cfg['loras']:
            if Path(row['path']).name == Path(loras.BASELINE).name:
                row['path'] = loras.BASELINE
        if not Path(cfg['comfyui_path']).is_dir():
            cfg['comfyui_path'] = loras.DEFAULT_COMFYUI
    return profile(cfg)


def _effective(cfg):
    overrides = config.video_overrides()
    if 'steps' in overrides and 'steps' in cfg.get('debug', {}):
        cfg = dict(cfg, debug={k: v for k, v in cfg['debug'].items() if k != 'steps'})
    cfg = profile({**cfg, **overrides})
    dimensions(cfg)
    return cfg


def load():
    return _effective(_stored())


def dimensions(cfg):
    pair = cfg['width'], cfg['height']
    if any(type(n) is not int or not 256 <= n <= 1280 or n % 32 for n in pair):
        raise ValueError('宽和高必须为 256 到 1280 之间的 32 的倍数')
    return pair


# Tela takes width x height on every request, not on the serve command.
# Keep a single immutable pair until the next successful engine start.
def activate(cfg):
    global resolution, active_spark, active_steps, active_generation
    cfg = profile(cfg)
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
    opts = dict(active_generation, steps=active_steps, cfg=1.0, crf=DEFAULT_CRF) | overrides
    if handoff.DWD:
        opts.update(DWD_OPTIONS)
    return opts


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


activate(load())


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


def save(cfg):
    data = {}
    for k, v in (cfg or {}).items():
        if handoff.DWD and k in DWD_FIXED:
            continue
        if k == 'debug':
            if isinstance(v, dict) and v and v.keys() <= set(SPARK_KEYS):
                continue  # A legacy Spark-only POST must not clear saved steps.
            v = validate_debug(v)
        if k == 'keep_warm_enabled' and type(v) is not bool:
            raise ValueError('保温开关必须为布尔值')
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
        if k in CHOICES and v not in CHOICES[k]:
            raise ValueError(f'{k} 只能是 {CHOICES[k]}')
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
    if not data:
        return load()
    with _write_lock:
        current = _stored()
        if 'comfyui_path' in data or 'loras' in data:
            info, files = loras.catalog(data.get('comfyui_path', current['comfyui_path']))
            data['comfyui_path'] = info['comfyui_path']
            if 'loras' in data:
                data['loras'] = loras.validate(data['loras'], files, current['loras'])
        if 'debug' in data:
            data['debug'].update({k: v for k, v in current['debug'].items() if k in SPARK_KEYS})
        cfg = profile({**current, **data})
        dimensions(cfg)
        CONF.parent.mkdir(exist_ok=True)
        storage.atomic_json(CONF, cfg)
    return _effective(cfg)


@functools.lru_cache(maxsize=1)
def default_budgets():
    """Size Tela budgets to this machine when H3_VRAM_BUDGET / H3_RAM_BUDGET are unset.

    Fixed budgets written for a 16 GB card (12gb/24gb) make Tela evict the text
    encoder on bigger cards (heap_parks, mmap streaming) and VAE encode grows from
    ~1 s to ~25 s per segment. Reserve 4 GB of VRAM for the desktop and hand Tela
    75% of installed host RAM.
    """
    vram, ram = 18, 64
    try:
        out = subprocess.run(
            ['nvidia-smi', '--query-gpu=memory.total', '--format=csv,noheader,nounits'],
            capture_output=True, text=True, timeout=5).stdout
        vram = max(8, round(int(out.split()[0]) / 1024) - 4)
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        pass
    try:
        if os.name == 'nt':
            import ctypes
            kb = ctypes.c_ulonglong()
            if not ctypes.windll.kernel32.GetPhysicallyInstalledSystemMemory(ctypes.byref(kb)):
                raise OSError('GetPhysicallyInstalledSystemMemory failed')
            total = kb.value * 1024
        else:
            with open('/proc/meminfo', encoding='ascii') as f:
                total = int(next(l for l in f if l.startswith('MemTotal:')).split()[1]) * 1024
        ram = max(16, int(round(total / 2**30 * 0.75)))
    except (OSError, ValueError, StopIteration):
        pass
    return f'{vram}gb', f'{ram}gb'


def check_decoder(cfg):
    decoder = VIDEO_DECODERS[profile(cfg).get('video_decoder', 'standard')]
    if decoder:
        path, depth, size = decoder
        if not path.is_file() or path.stat().st_size != size:
            raise RuntimeError(f'{cfg["video_decoder"].upper()} 权重缺失或大小不符，请检查 {path}')
        if depth == 24 and dimensions(cfg) != (384, 640):
            raise RuntimeError('Sol-24L 仅支持 384×640，请调整分辨率或切换解码器')
    return decoder


def args(cfg):
    cfg = profile(cfg)
    shift = DWD_OPTIONS['shift'] if handoff.DWD else '6/3'
    a = [str(TELA), 'serve', '--listen', f'127.0.0.1:{PORT}']
    decoder = VIDEO_DECODERS[cfg.get('video_decoder', 'standard')]
    if decoder:
        # Tela resets precision when parsing a decoder path. Set quantization afterwards.
        a += ['--video-vae-decode', str(decoder[0])]
    a += [
         '--checkpoint', CHECKPOINT, '--text-encoder', TEXT_ENCODER,
         '--quant', f"dit={cfg['dit_quant']}", '--quant', f"text={cfg['text_quant']}",
         '--quant', f"vae-video-dec={cfg['vae_dec']}", '--quant', f"vae-video-enc={cfg['vae_enc']}",
         '--steps', str(cfg['steps']), '--cfg', '1', '--sampler', cfg['sampler'], '--shift', shift,
         '--spark', cfg['spark']]
    if cfg.get('attn_quant'):
        a += ['--quant', f"attn={cfg['attn_quant']}"]
    if handoff.DWD:
        adapter = Path(os.getenv('H3_DWD_ADAPTER') or '').expanduser()
        if not adapter.is_file():
            raise ValueError('H3_DWD=1 需要设置 H3_DWD_ADAPTER 指向 pi-H3 1.5 两步 DWD 适配器文件')
        a += ['--lora', 'none', '--dwd-adapter', str(adapter.resolve())]
    else:
        lora_mode = os.getenv('H3_LORA_MODE')
        for row in cfg.get('loras', DEFAULTS['loras']):
            a += ['--lora', f"{row['path']}:{row['strength']}:{lora_mode or row['mode']}"]
    a += ['--spark-min-rows', str(cfg['spark_min_rows']), '--spark-topk', str(cfg['spark_topk']),
          '--spark-warmup', str(cfg['spark_warmup'])]
    vram_budget, ram_budget = default_budgets()
    a += ['--cuda-graph', cfg['cuda_graph'], '--step-cache', cfg['step_cache'],
          '--encode-cache', cfg['encode_cache'], '--ref-cache', cfg['ref_cache'],
          '--vram-budget', os.getenv('H3_VRAM_BUDGET') or vram_budget, '--preview', 'off',
          '--ram-budget', os.getenv('H3_RAM_BUDGET') or ram_budget]
    return a


def check_profile(h):
    if handoff.DWD and not h.get('dwd_single_pass'):
        raise RuntimeError('当前 Tela 未启用 DWD 单遍，请检查 dwd-single-pass 版本及 --dwd-adapter 启动参数')


def health(timeout=3):
    try:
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
    $model = $parts[$encoder+1]
    return [IO.Path]::IsPathRooted($model) -and
        [IO.Path]::GetFullPath($model) -eq [IO.Path]::GetFullPath($env:H3_STOP_ENCODER)
}
"""


def stop_listener(pid):
    check = _OWNER_CHECK + r"""
    $ErrorActionPreference='Stop'
    $p=Get-Process -Id $env:H3_STOP_PID
    $null=$p.Handle
    $c=Get-CimInstance Win32_Process -Filter "ProcessId=$($p.Id)"
    if (!(Test-TelaOwner $p.Path $c.CommandLine)) {throw 'Unknown Tela listener'}
    $p.Kill()
    if (!$p.WaitForExit(15000)) {throw 'Tela exit timeout'}
    """
    try:
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',check],
                       env=dict(os.environ, H3_STOP_PID=str(pid), H3_STOP_EXE=str(TELA.resolve()),
                                H3_STOP_LISTEN=f'127.0.0.1:{PORT}', H3_STOP_ENCODER=TEXT_ENCODER),
                       check=True, timeout=25, creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.SubprocessError as exc:
        raise RuntimeError('无法确认或停止当前 Tela 进程，请检查引擎和文本编码器的完整路径。') from exc


def stop():
    pid = pid_on_port()
    if pid:
        stop_listener(pid)
    return pid_on_port() is None


def launch(cfg=None):
    if os.getenv('H3_WEB_ONLY') == '1':
        raise RuntimeError('Tela is disabled in web-only mode')
    cfg = cfg or load()
    decoder = check_decoder(cfg)
    env = dict(os.environ)
    if decoder:
        env['H3_VAE_DEPTH'] = str(decoder[1])
    else:
        env.pop('H3_VAE_DEPTH', None)
    env.setdefault('COMFYUI_MODELS', str(loras.MODELS))
    env.setdefault('TELA_MODELS', str(ROOT/'runtime/models'))
    LOG.parent.mkdir(exist_ok=True)
    with LOG.open('ab') as f:
        return subprocess.Popen(args(cfg), stdout=f, stderr=f, stdin=subprocess.DEVNULL,
                                env=env, cwd=str(ROOT), creationflags=0x00000008)


def start(cfg=None):
    cfg = cfg or load()
    proc = launch(cfg)
    deadline = time.monotonic() + START_TIMEOUT
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Tela 启动失败，请查看 {LOG}")
        h = health()
        if h and h.get('ready'):
            check_profile(h)
            activate(cfg)
            return h
        time.sleep(0.5)
    raise TimeoutError(f'Tela 未在 {START_TIMEOUT} 秒内就绪')


def restart(cfg=None):
    cfg = cfg or load()
    check_decoder(cfg)
    if not stop():
        raise RuntimeError('Tela listener still active')
    return start(cfg)


def generation_status(ready, cfg=None):
    cfg = cfg or load()
    spark = active_spark if ready else {k: cfg[k] for k in SPARK_KEYS}
    return dict(spark=dict(source='startup', values=spark, pending=any(cfg[k] != spark[k] for k in SPARK_KEYS)),
                ready=ready, default_steps=active_steps if ready else cfg['steps'],
                **({'dwd': True} if handoff.DWD else {}))


def status():
    h = health()
    cfg = public_config(load())
    ready = bool(h and h.get('ready') and (not handoff.DWD or h.get('dwd_single_pass')))
    return {'resolution': size(), 'port': PORT, 'pid': pid_on_port(), 'health': h,
            **generation_status(ready, cfg),
            'config': cfg, 'defaults': DEFAULTS, 'comfyui_paths': loras.suggestions(),
            'choices': {k: list(v) for k, v in CHOICES.items()}, 'log': str(LOG)}
