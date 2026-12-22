"""Run one real local SANA graph in a dedicated ComfyUI process."""
import argparse
import asyncio
from fractions import Fraction
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def probe(path):
    raw = subprocess.check_output([
        'ffprobe', '-v', 'error', '-count_frames', '-show_entries',
        'stream=codec_type,codec_name,width,height,avg_frame_rate,nb_read_frames,sample_rate,duration',
        '-of', 'json', str(path)], timeout=30)
    streams = json.loads(raw)['streams']
    print('ffprobe:', json.dumps(streams), flush=True)
    video = next((stream for stream in streams if stream['codec_type'] == 'video'), None)
    audio = next((stream for stream in streams if stream['codec_type'] == 'audio'), None)
    if not (video and audio and (video['width'], video['height']) == (512, 320)
            and int(video['nb_read_frames']) == 120 and Fraction(video['avg_frame_rate']) == 24
            and int(audio['nb_read_frames']) > 0):
        raise RuntimeError('Expected 512x320, 120 frames at 24 fps and an audio track')


async def main(port):
    with socket.socket() as sock:
        if sock.connect_ex(('127.0.0.1', port)) == 0:
            raise RuntimeError(f'Port {port} already in use; choose another --port')
    work = ROOT / 'runtime' / ('sana-smoke-' + secrets.token_hex(4))
    work.mkdir(parents=True)
    output = work / 'sana.mp4'
    log = work / 'comfy.log'
    os.environ.update(H3_ENGINE='sana25', H3_COMFY_URL=f'http://127.0.0.1:{port}',
                      H3_COMFY_OUTPUT=str(work / 'output'))
    from app import media, sana
    (work / 'user').mkdir()
    command = [str(sana.ROOT / 'python_embeded/python.exe'), '-I', '-W', 'ignore::FutureWarning',
               'ComfyUI/main.py', '--windows-standalone-build', '--port', str(port),
               '--disable-auto-launch', '--database-url', 'sqlite:///:memory:', '--user-directory', str(work / 'user'),
               '--temp-directory', str(work / 'temp'), '--output-directory', str(sana.OUTPUT),
               '--disable-api-nodes', '--disable-all-custom-nodes', '--whitelist-custom-nodes',
               'ComfyUI-SANA-Video-2.5', 'comfyui-videohelpersuite']
    started = time.monotonic()
    with log.open('wb') as stream:
        env = dict(os.environ, NUMBA_CACHE_DIR=str(work / 'numba'), TRITON_CACHE_DIR=str(work / 'triton'))
        process = subprocess.Popen(command, cwd=sana.ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        print(f'ComfyUI PID={process.pid} port={port} log={log}', flush=True)
        async with httpx.AsyncClient(base_url=sana.URL, trust_env=False, timeout=3) as client:
            while time.monotonic() - started < 120:
                if process.poll() is not None:
                    raise RuntimeError(f'ComfyUI exited ({process.returncode}); see {log}')
                try:
                    stats = (await client.get('/system_stats')).raise_for_status().json()
                    if str(sana.OUTPUT) not in stats['system']['argv']:
                        raise RuntimeError('Unexpected ComfyUI listener')
                    break
                except httpx.HTTPError:
                    await asyncio.sleep(.5)
            else:
                raise TimeoutError(f'ComfyUI startup timed out; see {log}')
        seed = secrets.randbits(31)
        print(f'ready_s={time.monotonic()-started:.2f} seed={seed}', flush=True)
        payload = dict(size='512x320', frames=124, seed=seed,
                       prompt='[Shot 1] Cinematic close-up of a blue ceramic teapot pouring tea into a cup. '
                              'Warm window light, curling steam, slow camera push-in. <d>请喝茶。</d>',
                       sound='Soft trickling water and the gentle clink of porcelain.')
        result = await media.render(sana.URL, payload, output)
        print(f"render_s={result['http_wall_s']:.2f} path={output}", flush=True)
        probe(output)
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        print(f'ComfyUI PID={process.pid} stopped; total_s={time.monotonic()-started:.2f}', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8188)
    asyncio.run(main(parser.parse_args().port))
