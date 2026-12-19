"""Build from a committed H3LiveChat tree on Windows x64 using CPython 3.11."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.download_models import Asset, FFMPEG, FFMPEG_SHA, FORK, digest, fetch

ASR_REPO = 'csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17'
ASR_REV = '2365baeacb507f821a0c8120fcee3d484dba7a07'
ASR = f'https://huggingface.co/{ASR_REPO}/resolve/{ASR_REV}/'
VAD = 'https://huggingface.co/istupakov/silero-vad-onnx/resolve/4eb445749f1adca3812a6a971e870c7d344d733d/'
INPUTS = [
    Asset('python.zip', 11249023, '009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b',
          'https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip'),
    Asset('tela-cu128.zip', 656427967, '2620c9c69f18b633b248833857f22a7d0c571acc4429e194a728ef8bfcaa9ae4',
          'https://github.com/sfumato-ai/tela/releases/download/v0.5.19/tela-windows-x86_64-cu128.zip'),
    Asset('tela-license', 6586, '5240e720645145e6954402270874884196f157c66c2ade168b47352cd67a9db2',
          'https://raw.githubusercontent.com/dragonsn/tela/tela-v0.5.19-h3livechat-20261219/LICENSE'),
    Asset('tela-sha256', 404, 'ac6dd45622e780752770e4150ef0e66d4568556c125f46559ff97b7b1f75425a',
          FORK + 'SHA256SUMS'),
    Asset('cuda-eula.html', 103460, '6722d4c310a2ec9ad869ede3371a648fe2cfc2baaf8e1ece2c35e1dccc05752c',
          'https://docs.nvidia.com/cuda/archive/12.8.1/eula/index.html'),
    Asset('model.int8.onnx', 239233841, 'c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51',
          ASR + 'model.int8.onnx'),
    Asset('tokens.txt', 315894, 'f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc',
          ASR + 'tokens.txt'),
    Asset('asr-license', 5306, '7dba975a2069691db4992b0592d70828b330d2f8a30a71450f4e152a554e84f8',
          'https://raw.githubusercontent.com/modelscope/FunASR/dcaf47aef68d58aeb5496e8a072955b4bbf907e7/MODEL_LICENSE'),
    Asset('silero_vad.onnx', 2204103, 'f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31',
          VAD + 'silero_vad.onnx'),
    Asset('vad-license', 1075, '2e63e9a38b6e8fc0c7bc37ce174caca1862870856c6daf5697cfb785e925520b',
          VAD + 'LICENSE.txt'),
    Asset('ffmpeg.whl', FFMPEG.size, FFMPEG.sha, FFMPEG.url),
]
SOURCES = [
    'app', 'static', 'ui/v2', 'characters/characters.json', 'characters/idle-beats.json',
    'characters/images/einstein.png', 'characters/images/einstein-source.jpg', 'characters/SOURCES.md',
    'scripts/download_models.py', 'scripts/portable.py', 'scripts/setup_independent_asr.py',
    'scripts/portable', 'docs/user-manual.md', 'requirements.txt', 'PROJECT_PURPOSE.md', 'LICENSE',
    'NOTICE', 'PORTABLE.md', 'start.cmd', 'start.ps1', 'stop.cmd', 'stop.ps1',
    'download_models.cmd', 'download_models.ps1',
]


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2) + '\n', encoding='utf-8')


def source_tree(work, stage, version):
    # Never copy the checkout, ignored files, session data or local configuration.
    archive = work / 'source.zip'
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    subprocess.run(['git', 'archive', '--format=zip', '-o', archive, commit, '--', *SOURCES],
                   cwd=ROOT, check=True)
    with zipfile.ZipFile(archive) as z:
        z.extractall(stage)
    templates = stage / 'scripts/portable'
    templates.rename(work / 'templates')
    templates = work / 'templates'
    shutil.copyfile(templates / '.env.example', stage / '.env.example')
    readme = (templates / 'README.md').read_text('utf-8').replace('{version}', version).replace('{commit}', commit)
    (stage / 'README.md').write_text(readme, encoding='utf-8')
    (stage / 'VERSION').write_text(version + '\n', encoding='ascii')
    manual = stage / 'docs/user-manual.md'
    text = manual.read_text('utf-8').split('## 4.')[0]
    text = re.sub(r'\| 打开页面 .*', '| 打开页面 | [v2](http://127.0.0.1:8870/v2/) 或 [v1](http://127.0.0.1:8870/) |', text)
    text = text.replace('(rtx-5070-ti.md)', '(../PORTABLE.md)').replace(' & 回归用例', '')
    manual.write_text('\n'.join(line.replace('，手机和桌面都推荐用这个', '') for line in text.splitlines()
                                if not line.startswith(('| 手机 ', '**手机上**', '- 局域网导演', '- 手机真机'))) + '\n',
                      encoding='utf-8')
    print('Building commit', commit)
    return commit


def install_python(work, stage, cache, offline):
    with zipfile.ZipFile(cache / 'python.zip') as z:
        z.extractall(stage / 'python')
    (stage / 'python/python311._pth').write_text(
        'python311.zip\n.\n..\nLib/site-packages\nimport site\n', encoding='ascii')
    wheels = cache / 'wheels'
    lock = work / 'templates/requirements-win311.lock'
    pip = [sys.executable, '-I', '-m', 'pip', '--isolated', '--disable-pip-version-check']
    if not offline:
        subprocess.run([*pip, 'download', '--require-hashes', '--only-binary=:all:', '--no-deps',
                        '-d', wheels, '-r', lock], cwd=work, check=True)
    # Admit only the locked wheels into pip's installation source, even with a shared cache.
    allowed = set(re.findall(r'--hash=sha256:([a-f0-9]{64})', lock.read_text('ascii')))
    trusted = work / 'verified'
    trusted.mkdir()
    for wheel in wheels.glob('*.whl'):
        sha = digest(wheel)
        if sha in allowed:
            shutil.copyfile(wheel, trusted / wheel.name)
            allowed.remove(sha)
    if allowed:
        raise RuntimeError('Missing or corrupt locked wheels. Rebuild online with a fresh cache.')
    target = work / 'packages'
    report = work / 'pip.json'
    subprocess.run([*pip, 'install', '--no-index', '--find-links', trusted, '--only-binary=:all:',
                    '--no-compile', '--target', target, '--report', report, '-r', stage / 'requirements.txt'],
                   cwd=work, check=True)
    packages = []
    for row in json.loads(report.read_text('utf-8'))['install']:
        name, version = (row['metadata'][key] for key in ('name', 'version'))
        packages.append(dict(name=name, version=version, url=f'https://pypi.org/project/{name}/{version}/',
                             sha256=row['download_info']['archive_info']['hashes']['sha256']))
    write_json(stage / 'docs/python-wheels.json', packages)
    # pip console wrappers can embed the build host's absolute Python path.
    site = stage / 'python/Lib/site-packages'
    shutil.copytree(target, site, ignore=shutil.ignore_patterns('bin', 'Scripts', '__pycache__',
                    'tests', 'test', 'demos', 'examples', '*.whl', '*.pyc', 'direct_url.json'))
    for name in ('_urls.py', '_utils.py'):
        file = site / 'httpx' / name
        text = file.read_text('utf-8').replace('192.168.0.1', '192.0.2.1').replace('192.168.0.0/16', '192.0.2.0/24')
        file.write_text(text, encoding='utf-8')


def install_assets(work, stage, cache):
    for src, dst in {
        'tela-license': 'bin/LICENSE', 'tela-sha256': 'bin/SHA256SUMS', 'cuda-eula.html': 'bin/NVIDIA-EULA.html',
        'model.int8.onnx': 'runtime/asr/model.int8.onnx', 'tokens.txt': 'runtime/asr/tokens.txt',
        'asr-license': 'runtime/asr/MODEL_LICENSE', 'silero_vad.onnx': 'app/data/silero_vad.onnx',
        'vad-license': 'app/data/LICENSE.txt',
    }.items():
        (stage / dst).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cache / src, stage / dst)
    with zipfile.ZipFile(cache / 'tela-cu128.zip') as z:
        for src in ['bin/tela.exe', 'bin/cublasLt64_12.dll', 'bin/cudart64_12.dll', 'LICENSE',
                    'THIRD_PARTY_NOTICES.txt', 'assets/h3-act-scales.safetensors',
                    'assets/qwen3vl-act-scales.safetensors',
                    *(n for n in z.namelist() if n.startswith('assets/qwen2-tokenizer/') and not n.endswith('/'))]:
            if src.startswith('assets/'):
                path = stage / 'bin' / src
            elif src.endswith('.dll'):
                path = stage / src
            else:
                path = stage / 'bin/stock' / Path(src).name
            path.parent.mkdir(parents=True, exist_ok=True)
            with z.open(src) as inp, path.open('wb') as out:
                shutil.copyfileobj(inp, out, 1024 * 1024)
    asr = stage / 'runtime/asr'
    meta = dict(repo=ASR_REPO, revision=ASR_REV, sha256=digest(asr / 'model.int8.onnx'),
                size=(asr / 'model.int8.onnx').stat().st_size, verified=True)
    write_json(asr / 'source.json', meta)
    write_json(asr / 'model-source.json', dict(**meta, model='SenseVoiceSmall',
               author='Alibaba Group / FunASR, ONNX export by csukuangfj', tokens_sha256=digest(asr / 'tokens.txt'),
               source='https://huggingface.co/' + ASR_REPO, license='https://github.com/modelscope/FunASR/blob/main/MODEL_LICENSE'))
    defaults = runpy.run_path(str(stage / 'app/config.py'))['VIDEO_DEFAULTS']
    write_json(stage / 'runtime/engine.example.json', defaults)
    (stage / 'tools').mkdir()
    (stage / 'tools/README.txt').write_text('download_models.cmd installs FFmpeg here.\n', encoding='utf-8')
    with zipfile.ZipFile(cache / 'ffmpeg.whl') as z:
        exe = work / 'ffmpeg.exe'
        exe.write_bytes(z.read('imageio_ffmpeg/binaries/ffmpeg-win-x86_64-v7.1.exe'))
    if digest(exe) != FFMPEG_SHA:
        raise RuntimeError('FFmpeg digest mismatch')
    motion = stage / 'characters/motion'
    (motion / 'einstein').mkdir(parents=True)
    w, h = defaults['width'], defaults['height']
    ff = [exe, '-nostdin', '-v', 'error']
    video = ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-movflags', '+faststart']
    # Silent still for the idle fallback. No generated footage or GPU needed.
    subprocess.run([*ff, '-loop', '1', '-framerate', '8', '-i', 'characters/images/einstein.png',
                    '-t', '3', '-an', '-vf', f'scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1',
                    *video, 'characters/motion/einstein/breathe.mp4'], cwd=stage, check=True)
    subprocess.run([*ff, '-f', 'lavfi', '-i', 'color=black:size=32x32:rate=12', '-f', 'lavfi',
                    '-i', 'anullsrc=r=44100:cl=stereo', '-t', '0.3', *video, '-c:a', 'aac', 'static/media-unlock.mp4'],
                   cwd=stage, check=True)
    write_json(motion / 'manifest.json', {'einstein/breathe': dict(kind='breathe', character='einstein',
               url='/characters/motion/einstein/breathe.mp4', duration=3)})


def check_file(rel):
    path = Path(rel)
    if (set(path.parts) & {'.git', '.env', '.venv', 'releases', 'evidence', 'qa-records', '__pycache__'}
            or path.name.endswith('_key') or path.suffix.lower() in {'.key', '.p12', '.pfx', '.log', '.part', '.pyc', '.jsonl'}
            or (path.suffix == '.pem' and path.name != 'cacert.pem')
            or (rel.startswith('runtime/') and not rel.startswith('runtime/asr/') and rel != 'runtime/engine.example.json')
            or (path.suffix == '.safetensors' and rel not in {'bin/assets/h3-act-scales.safetensors', 'bin/assets/qwen3vl-act-scales.safetensors'})):
        raise ValueError(f'Unexpected file: {rel}')


def package(stage, output, version, commit):
    name = f'H3LiveChat-portable-{version}'
    archive = output / (name + '.zip')
    table = output / (name + '-files.tsv')
    hashes = {}
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED, compresslevel=5, allowZip64=False) as z, \
            table.open('w', encoding='utf-8', newline='') as f:
        writer = csv.writer(f, delimiter='\t', lineterminator='\n')
        writer.writerow(['sha256', 'bytes', 'path'])
        for file in sorted(stage.rglob('*')):
            if not file.is_file():
                continue
            rel = file.relative_to(stage).as_posix()
            check_file(rel)
            member = 'H3LiveChat/' + rel
            hashes[member] = digest(file)
            writer.writerow([hashes[member], file.stat().st_size, member])
            z.write(file, member)
    if archive.stat().st_size > 1_900_000_000:
        raise RuntimeError('Archive exceeds release target. Split the package before publishing.')
    with zipfile.ZipFile(archive) as z:
        for member, expected in hashes.items():
            with z.open(member) as f:
                if hashlib.file_digest(f, 'sha256').hexdigest() != expected:
                    raise RuntimeError(f'Archive verification failed: {member}')
    print(f'{len(hashes)} files verified')
    sums = '\n'.join(f'{digest(f)}  {f.name}' for f in (archive, table))
    template = (stage.parent / 'templates/release.md').read_text('utf-8')
    notes = template.replace('{version}', version).replace('{commit}', commit).replace('{sha256}', sums)
    (output / (name + '-notes.md')).write_text(notes, encoding='utf-8')
    print(sums)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True)
    parser.add_argument('--output', type=Path, default=ROOT / 'dist')
    parser.add_argument('--cache', type=Path, default=Path.home() / '.cache/H3LiveChat/portable')
    parser.add_argument('--offline', action='store_true', help='Require complete verified cache')
    args = parser.parse_args()
    if sys.platform != 'win32' or sys.version_info[:2] != (3, 11) or sys.maxsize < 2**32:
        parser.error('Run with 64-bit CPython 3.11 on Windows.')
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?', args.version):
        parser.error('Use a version such as 0.6.1')
    cache, output = args.cache.resolve(), args.output.resolve()
    cache.mkdir(parents=True, exist_ok=True)
    output.mkdir(parents=True, exist_ok=True)
    client = urllib.request.build_opener()
    for item in INPUTS:
        if args.offline and not (cache / item.path).is_file():
            raise FileNotFoundError(cache / item.path)
        fetch(client, cache, item)
    with tempfile.TemporaryDirectory(prefix='h3-build-') as tmp:
        work = Path(tmp)
        stage = work / 'H3LiveChat'
        commit = source_tree(work, stage, args.version)
        install_python(work, stage, cache, args.offline)
        install_assets(work, stage, cache)
        env = {k: v for k, v in os.environ.items() if not k.startswith(('H3_', 'TELA_', 'COMFYUI_'))}
        subprocess.run([stage / 'python/python.exe', '-B', '-X', 'utf8', '-c',
                        'import app.server, av, cv2, onnxruntime, sherpa_onnx, win32api, scipy, jsonschema'],
                       cwd=work, env=env, check=True)
        package(stage, output, args.version, commit)


if __name__ == '__main__':
    main()
