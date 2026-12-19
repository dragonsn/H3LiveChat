"""Install pinned H3 files. No shell, pip, Git or model hub client required."""
import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import shutil
import sys
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass

ROOT = Path(__file__).resolve().parents[1]
H3 = 'https://huggingface.co/Comfy-Org/MiniMax-H3/resolve/4b53a35191437de05370da548e59aeabe2a5a09a/'
INT4 = 'https://huggingface.co/sfumato-ai/MiniMax-H3-INT4/resolve/8d84e5ea06fcb341efb78478c2f5a947452f34d9/'
FORK = 'https://github.com/dragonsn/tela/releases/download/tela-v0.5.19-h3livechat-20261219/'


@dataclass(frozen=True)
class Asset:
    path: str
    size: int
    sha: str
    url: str


CHECKPOINTS = {
    'int8': Asset('diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors',
                  20970379616, 'e889202c41dafb67b10d67b97f0d8541508036a6090af23425a5c2615d03c47a',
                  H3 + 'diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors'),
    'int4': Asset('diffusion_models/minimax-h3-fl2va-int4.safetensors',
                  11773627872, '6ec95525090051baf6f2611c8ded5829141aea41534d50f51641f0c3ec36646c',
                  INT4 + 'dit/minimax-h3-fl2va-int4.safetensors'),
}
LORA = 'minimax_h3_fl2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors'
COMMON = [
    Asset('qwen32-int4.safetensors', 14725124160,
          '55aa13b2a012ca32f09f1c898e93f66344f3b897559068d11733dabff6ac0a6b',
          INT4 + 'text_encoders/qwen3vl_32b_minimax_h3_int4.safetensors'),
    Asset('vae/minimax_h3_video_vae_int8_convrot.safetensors', 2811065184,
          '52a2c8c73583c86e4f41cdcce3a6ad0ea562987bc0bf3d60a0cef5f5c8e60c0e',
          H3 + 'vae/minimax_h3_video_vae_int8_convrot.safetensors'),
    Asset('vae/minimax_h3_audio_vae_fp32.safetensors', 605254808,
          '8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48',
          H3 + 'vae/minimax_h3_audio_vae_fp32.safetensors'),
    Asset('loras/h3/' + LORA, 1956192992,
          'c396a9a06f58399e9df9754b18299818d84a2ddd371724ba48fe4a41221437dc',
          H3 + 'loras/' + LORA),
]
FP16 = Asset('vae/minimax_h3_video_vae_fp16.safetensors', 5207808496,
             '7c1f131492e7eddacaac9069a61b81bdd39de5cc96561e677c5eab1cdce5e522',
             H3 + 'vae/minimax_h3_video_vae_fp16.safetensors')
FFMPEG = Asset('runtime/imageio-ffmpeg.whl', 31246824,
               '02fa47c83703c37df6bfe4896aab339013f62bf02c5ebf2dce6da56af04ffc0a',
               'https://files.pythonhosted.org/packages/2c/c6/fa760e12a2483469e2bf5058c5faff664acf66cadb4df2ad6205b016a73d/imageio_ffmpeg-0.6.0-py3-none-win_amd64.whl')
FFMPEG_SHA = '2ce797a0f88d7f067180338fb227f7b1928ea727bd9a4d7a1d022f7c52af71a3'
MSVC = Asset('runtime/msvc-runtime.whl', 1921911,
             'aba7fbe71897d25ed53fbb7f391e9f50289378a8a9ae218ba18530c663448391',
             'https://files.pythonhosted.org/packages/ce/92/5a10262c2a489d5854f96d69e287923d6f720c4935dd26634deb7a5426e9/msvc_runtime-14.44.35112-cp311-cp311-win_amd64.whl')
FORK_FILES = [
    Asset('bin/' + name, size, sha, FORK + name) for name, size, sha in [
        ('tela.exe', 53455872, '9f1299e0454df66e3102832b66d5ad6d6892711bf34490099b8566f6778085ca'),
        ('tela-live7.exe', 53457408, 'fb6bf923902d71793a852b929bc441a78a2ead715e3cb89709c9ec8a20e6535d'),
        ('tela-live7-anchor.exe', 53482496, 'c9f9ee80ce04226e8cad3cbfcca97a9ed5629388e167123d411604991f83e6d9'),
        ('tela-live7-split.exe', 53485056, '0b40e14719fb676a8e0cb92f91fdaed09cbbf333e21b1044b1d081921ebeda29'),
        ('h3.dll', 52419072, '46c780dd610e30d07d989cd4243555b0a8d5fe11ff32b05263500822b5d2b0a3'),
    ]
]


def digest(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def transfer(client, asset, partial):
    start = partial.stat().st_size if partial.exists() else 0
    headers = {'Accept-Encoding': 'identity', 'User-Agent': 'H3LiveChat/0.6'}
    if start:
        headers['Range'] = f'bytes={start}-'
    req = urllib.request.Request(asset.url, headers=headers)
    with client.open(req, timeout=90) as response:
        if response.status == 206:
            expected = f'bytes {start}-{asset.size - 1}/{asset.size}'
            if response.headers.get('Content-Range') != expected:
                raise ValueError('Server returned the wrong byte range')
        elif response.status == 200:
            start = 0  # A server ignoring Range supplied a whole new copy.
        else:
            raise ValueError(f'Unexpected HTTP status {response.status}')
        length = response.headers.get('Content-Length')
        if length and int(length) != asset.size - start:
            raise ValueError('Unexpected response size')
        done, last = start, 0
        with partial.open('ab' if start else 'wb') as out:
            while chunk := response.read(1024 * 1024):
                done += len(chunk)
                if done > asset.size:
                    raise ValueError('Download exceeded declared size')
                out.write(chunk)
                if time.monotonic() - last > 1 or done == asset.size:
                    print(f'\r{done / asset.size:7.2%}  {done:,} / {asset.size:,} bytes', end='', flush=True)
                    last = time.monotonic()
        if done != asset.size:
            raise EOFError('Incomplete response')


def fetch(client, root, asset):
    path = root / asset.path
    print(f'\n{path}', flush=True)
    if path.exists():
        if path.stat().st_size == asset.size and digest(path) == asset.sha:
            print('Verified existing file.')
            return path
        raise ValueError(f'Existing file has unexpected size or SHA-256. Move it aside first: {path}')
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + '.part')
    for attempt in range(8):
        size = partial.stat().st_size if partial.exists() else 0
        if size >= asset.size:
            break
        if shutil.disk_usage(path.parent).free < asset.size - size:
            raise ValueError(f'Insufficient free space for {path}')
        try:
            transfer(client, asset, partial)
            break
        except (OSError, EOFError, http.client.HTTPException) as exc:
            if attempt == 7 or isinstance(exc, urllib.error.HTTPError) and exc.code == 404:
                raise
            print(f'\n{type(exc).__name__}. Retrying from disk ({attempt+1}/7)...')
            time.sleep(min(2 ** attempt, 15))
    print('\nChecking SHA-256...', flush=True)
    if partial.stat().st_size != asset.size or digest(partial) != asset.sha:
        bad = partial.with_name(partial.name + f'.bad-{time.time_ns()}')
        partial.rename(bad)
        raise ValueError(f'Checksum mismatch. Quarantined as {bad}. Run again to retry.')
    partial.rename(path)
    return path


def install_ffmpeg(client):
    exe = ROOT / 'tools/ffmpeg.exe'
    if exe.is_file() and digest(exe) == FFMPEG_SHA:
        return
    if exe.exists():
        raise ValueError(f'Unexpected FFmpeg. Move it aside first: {exe}')
    wheel = fetch(client, ROOT, FFMPEG)
    exe.parent.mkdir(parents=True, exist_ok=True)
    tmp = exe.with_suffix('.tmp')
    with zipfile.ZipFile(wheel) as archive:
        with archive.open('imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v7.1.exe') as src, tmp.open('wb') as out:
            shutil.copyfileobj(src, out)
    if digest(tmp) != FFMPEG_SHA:
        raise ValueError('Invalid FFmpeg executable')
    tmp.rename(exe)
    wheel.unlink()


def install_vc_runtime(client):
    # Keep the Windows runtime app-local. Do not install or replace system DLLs.
    wheel = fetch(client, ROOT, MSVC)
    with zipfile.ZipFile(wheel) as archive:
        prefix = 'msvc_runtime-14.44.35112'
        for name in ('msvcp140.dll', 'msvcp140_1.dll', 'msvcp140_2.dll',
                     'msvcp140_atomic_wait.dll', 'vcomp140.dll', 'vcruntime140.dll',
                     'vcruntime140_1.dll', 'vcruntime140_threads.dll', 'concrt140.dll'):
            data = archive.read(f'{prefix}.data/data/Scripts/{name}')
            target = ROOT / 'python' / name
            if not target.exists():
                temp = target.with_suffix('.tmp')
                temp.write_bytes(data)
                temp.rename(target)
        (ROOT / 'python/MSVC-LICENSE.txt').write_bytes(archive.read(f'{prefix}.dist-info/licenses/LICENSE'))
    wheel.unlink()


def setting(name, default=None):
    if name in os.environ:
        return os.environ[name]
    env = ROOT / '.env'
    if env.is_file():
        for line in env.read_text(encoding='utf-8-sig').splitlines():
            key, sep, value = line.partition('=')
            if sep and key.strip() == name:
                return value.strip().strip('"').strip("'")
    return default


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--variant', choices=CHECKPOINTS, default='int8')
    parser.add_argument('--dest', type=Path, help='Model root (default runtime/models)')
    parser.add_argument('--fp16-vae', action='store_true', help='Also download the optional separate encoder')
    parser.add_argument('--dry-run', action='store_true', help='Print pinned files without writing or connecting')
    parser.add_argument('--skip-fork', action='store_true', help='Use only the packaged stock engine')
    parser.add_argument('--runtime-only', action='store_true', help='Install tools only, without generation weights')
    options = parser.parse_args()
    dest = (options.dest or Path(setting('H3_MODELS_DIR', 'runtime/models'))).expanduser()
    if not dest.is_absolute():
        dest = ROOT / dest
    dest = dest.resolve()
    models = [] if options.runtime_only else [CHECKPOINTS[options.variant], *COMMON] + ([FP16] if options.fp16_vae else [])
    extra = [] if options.skip_fork else FORK_FILES
    print(f'Models: {sum(x.size for x in models)/1e9:.2f} GB in {dest}')
    if options.dry_run:
        for root, items in [(ROOT, [MSVC, FFMPEG, *extra]), (dest, models)]:
            for asset in items:
                print(f'{root/asset.path}  {asset.size}  {asset.sha}\n  {asset.url}')
        return
    proxy = setting('H3_DOWNLOAD_PROXY')
    client = urllib.request.build_opener(urllib.request.ProxyHandler({'https': proxy, 'http': proxy})
                                         if proxy else urllib.request.ProxyHandler())
    install_vc_runtime(client)
    install_ffmpeg(client)
    for asset in extra:
        fetch(client, ROOT, asset)
    if options.runtime_only:
        print('Runtime verified. No generation weights requested.')
        return
    for asset in models:
        fetch(client, dest, asset)
    location = str(dest.relative_to(ROOT)) if dest.is_relative_to(ROOT) else str(dest)
    config = ROOT / 'runtime/portable-models.json'
    tmp = config.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(dest=location, variant=options.variant)), encoding='utf-8')
    tmp.replace(config)
    print('All downloads verified. Run start.cmd.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, EOFError, http.client.HTTPException, zipfile.BadZipFile) as exc:
        sys.exit(f'\nDownload failed: {exc}\nRun the same command again to resume.')
    except KeyboardInterrupt:
        sys.exit('\nStopped. Run the same command again to resume.')
