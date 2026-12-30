"""One portable instance per folder. Its Windows job owns only its descendants."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import threading
import time
import webbrowser

import win32api
import win32event
import win32job
import winerror

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / 'runtime'
sys.path.insert(0, str(ROOT))


def configure(args):
    from app import config
    from scripts.download_models import CHECKPOINTS, COMMON
    config.load()
    env = os.environ
    for key in config.VIDEO_DEFAULTS:
        value = getattr(args, key, None)
        if value is not None:
            env['H3_' + key.upper()] = str(value)
    version = ROOT / 'VERSION'
    if version.is_file():
        env['H3_PORTABLE_VERSION'] = version.read_text(encoding='ascii').strip()
    env.update(H3_PORTABLE='1', H3_EXTERNAL_LLM='1', H3_WEB_ONLY=str(int(args.web_only)),
               PATH=os.pathsep.join([str(ROOT / d) for d in ('tools', 'bin', 'python')] + [env['PATH']]),
               TELA_CACHE=str(RUN / 'cache'), TELA_OUTPUT_DIR=str(RUN / 'output'))
    for k, v in dict(H3_HANDOFF='off', H3_CPU_PARTITION='0', H3_MIC_ENABLED='1',
                     H3_ASR_MIC='sensevoice', H3_ENGINE_START_TIMEOUT_S='600').items():
        env.setdefault(k, v)
    dwd = env.get('H3_DWD') == '1'
    ref = config.ref2va()
    port = args.tela_port or int(env.get('H3_TELA_PORT') or (8767 if dwd else 8766))
    if port == args.port or not 1 <= port <= 65535:
        raise ValueError('Choose two different valid TCP ports.')
    env.update(H3_TELA_PORT=str(port), H3_TELA_URL=f'http://127.0.0.1:{port}')
    choice = RUN / 'portable-models.json'
    installed = json.loads(choice.read_text(encoding='utf-8')) if choice.exists() else {}
    models = (ROOT / env.get('H3_MODELS_DIR', installed.get('dest', 'runtime/models'))).resolve()
    variant = env.get('H3_VARIANT', installed.get('variant', 'int8'))
    if variant not in CHECKPOINTS:
        raise ValueError('H3_VARIANT must be int8 or int4.')
    checkpoint = CHECKPOINTS[variant]
    env.update(TELA_MODELS=str(models), COMFYUI_MODELS=str(models))
    env.setdefault('H3_CHECKPOINT', str(models / checkpoint.path))
    env.setdefault('H3_TEXT_ENCODER', str(models / COMMON[0].path))
    # W4A4 is unsupported on Blackwell. W4A8 also accepts INT8 source weights.
    env.setdefault('H3_DIT_QUANT', 'w4a8')
    if not dwd:
        env.setdefault('H3_TELA_EXE', str(ROOT / 'bin/stock/tela.exe'))
    if args.web_only:
        (models / 'loras').mkdir(parents=True, exist_ok=True)
        return
    if not env.get('H3_LLM_URL') or not env.get('H3_LLM_MODEL'):
        raise ValueError('Copy .env.example to .env and set H3_LLM_URL and H3_LLM_MODEL.')
    if env['H3_LLM_URL'].startswith('https://api.deepseek.com') and not env.get('H3_LLM_KEY'):
        raise ValueError('Set H3_LLM_KEY or H3_LLM_KEY_FILE in .env.')
    from app import engine, providers
    providers.configuration()
    required = [engine.TELA, ROOT / 'tools/ffmpeg.exe', RUN / 'asr/model.int8.onnx',
                RUN / 'asr/tokens.txt', ROOT / 'app/data/silero_vad.onnx',
                Path(engine.CHECKPOINT), Path(engine.TEXT_ENCODER)]
    required.extend(models / x.path for x in COMMON[1:] if not ((dwd or ref) and x.path.startswith('loras/')))
    engine.check_assets()
    if env.get('H3_VAE_ENCODER') == 'fp16':
        from scripts.download_models import FP16
        required.append(models / FP16.path)
    for f in required:
        if not f.is_file():
            raise ValueError(f'Missing {f}. Run download_models.cmd or check your overrides.')
    engine.args(engine.load())
    with socket.socket() as check:
        check.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            check.bind(('127.0.0.1', port))
        except OSError:
            raise ValueError(f'Tela port {port} is busy. Set H3_TELA_PORT to a free port.') from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8870)
    parser.add_argument('--tela-port', type=int)
    parser.add_argument('--width', type=int)
    parser.add_argument('--height', type=int)
    parser.add_argument('--steps', type=int)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--web-only', action='store_true', help='Test UI without starting Tela')
    parser.add_argument('--stop', action='store_true')
    args = parser.parse_args()
    os.chdir(ROOT)
    name = 'Local\\H3LiveChat-' + hashlib.sha256(str(ROOT).casefold().encode()).hexdigest()
    event = win32event.CreateEvent(None, True, False, name)
    running = win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS
    if args.stop:
        if running:
            win32event.SetEvent(event)
        print('Stop requested.' if running else 'This copy is already stopped.')
        return
    if running:
        raise ValueError('This copy is already running. Use stop.cmd first.')
    # The last handle closes on process exit, including closing the console.
    job = win32job.CreateJobObject(None, name + '-job')
    info = win32job.QueryInformationJobObject(job, win32job.JobObjectExtendedLimitInformation)
    info['BasicLimitInformation']['LimitFlags'] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    win32job.SetInformationJobObject(job, win32job.JobObjectExtendedLimitInformation, info)
    win32job.AssignProcessToJobObject(job, win32api.GetCurrentProcess())
    job.Detach()  # Keep the only handle until Windows closes it at process exit.
    RUN.mkdir(exist_ok=True)
    configure(args)
    import uvicorn
    from app.server import app
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=args.port,
                                            access_log=False, timeout_graceful_shutdown=8))
    url = f'http://127.0.0.1:{args.port}/v2/'

    def watch():
        while not server.started and not server.should_exit:
            time.sleep(.1)
        if server.started:
            print(f'Open {url}   |   Stop with Ctrl+C or stop.cmd', flush=True)
            if not args.no_browser:
                webbrowser.open(url)
        win32event.WaitForSingleObject(event, win32event.INFINITE)
        server.should_exit = True

    threading.Thread(target=watch, daemon=True).start()
    server.run()


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, win32api.error) as exc:
        sys.exit(f'H3LiveChat: {exc}')
