"""Local ComfyUI SANA-Video 2.5 text-to-video backend."""
import asyncio
import logging
import os
from pathlib import Path
import re
import shutil
import time
import uuid

import httpx

from . import storage

ENABLED = os.getenv('H3_ENGINE', 'h3').lower() == 'sana25'
ROOT = Path('D:/AI/ComfyUI-Easy-Install')
URL = os.getenv('H3_COMFY_URL', 'http://127.0.0.1:8188').rstrip('/')
OUTPUT = Path(os.getenv('H3_COMFY_OUTPUT', ROOT / 'ComfyUI/output'))
MODEL = 'sana_video_2.5_fewstep_yebisu_nvfp4_fp8mix.safetensors'
ENCODER = 'qwen3_vl_4b_sana25_yebisu_fp8_e4m3fn.safetensors'
AMBIENCE = 'Natural room ambience and physical sounds matching the action.'
FPS = 24
TIMEOUT = 120
DURATION = int(os.getenv('H3_SANA_DURATION', '15'))
if DURATION not in (5, 10, 15):
    raise ValueError('H3_SANA_DURATION must be 5, 10 or 15')
FRAMES = DURATION * FPS


def format_prompt(prompt, sound=''):
    visual = re.sub(r'<d>.*?</d>', '', prompt, flags=re.S).strip()
    ambience = (sound or '').strip() or AMBIENCE
    return (f'integrated_multimodal_description: {visual}\n\n'
            f'overall_soundscape: {ambience}\n\nnon_diegetic_music: N/A')


def duration(frames):
    if type(frames) is not int or not 1 <= frames <= 360:
        raise ValueError('SANA frames must be an integer in 1..360')
    if frames == 124:
        return 5
    return next(seconds for seconds in (5, 10, 15) if seconds * FPS >= frames)


def dimensions(size):
    match = re.fullmatch(r'([0-9]{3,4})x([0-9]{3,4})', size or '')
    if not match:
        raise ValueError('SANA size must be WIDTHxHEIGHT')
    pair = tuple(map(int, match.groups()))
    if any(not 256 <= value <= 1280 or value % 32 for value in pair):
        raise ValueError('SANA width and height must be multiples of 32 in 256..1280')
    return pair


def build_graph(payload):
    width, height = dimensions(payload['size'])
    prompt = format_prompt(payload['prompt'], payload.get('sound'))
    return {
        '1': {'class_type': 'SANAVideo25ModelLoader', 'inputs': dict(
            model_name=MODEL, offload_mode='gpu_resident')},
        '2': {'class_type': 'SANAVideo25TextEncode', 'inputs': dict(
            text_encoder_name=ENCODER, prompt=prompt, max_length=1024)},
        '3': {'class_type': 'SANAVideo25Sampler', 'inputs': dict(
            sana25_model=['1', 0], cond=['2', 0], width=width, height=height,
            duration=duration(payload['frames']), fps=FPS, steps=4, seed=payload['seed'],
            audio_vae_source='C:/UE/sana25_assets/minimax')},
        '4': {'class_type': 'SANAVideo25VAEDecode', 'inputs': dict(
            video_latent=['3', 0], video_vae_source='C:/UE/sana25_assets/ltx', tiled=True)},
        '5': {'class_type': 'VHS_VideoCombine', 'inputs': dict(
            images=['4', 0], audio=['3', 1], frame_rate=FPS, loop_count=0,
            filename_prefix='h3_sana25_' + uuid.uuid4().hex, format='video/h264-mp4',
            pix_fmt='yuv420p', crf=19, pingpong=False, save_output=True)},
    }


async def health(client=None, timeout=3):
    if client is None:
        async with httpx.AsyncClient(base_url=URL, trust_env=False) as session:
            return await health(session, timeout)
    result = dict(engine='sana25', ready=False, jobs_in_progress=0, jobs_queued=0,
                  vram_free_mb=None, residency={'degraded_reason': ''})
    try:
        stats = (await client.get('/system_stats', timeout=timeout)).raise_for_status().json()
        queue = (await client.get('/queue', timeout=timeout)).raise_for_status().json()
        devices = stats.get('devices') or []
        free = devices[0].get('vram_free') if devices else None
        result.update(ready=True, jobs_in_progress=len(queue['queue_running']),
                      jobs_queued=len(queue['queue_pending']),
                      vram_free_mb=free // 1048576 if free is not None else None)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        result['error'] = f'ComfyUI {URL}: {exc}'
    return result


def output_path(outputs):
    root = OUTPUT.resolve()
    for node in outputs.values():
        for key in ('gifs', 'videos'):
            for item in node.get(key, []):
                filename = item.get('filename', '')
                if not filename.lower().endswith('.mp4') or item.get('type', 'output') != 'output':
                    continue
                path = (root / item.get('subfolder', '') / filename).resolve()
                if not path.is_relative_to(root) or not path.is_file():
                    raise RuntimeError(f'ComfyUI MP4 unavailable under {root}: {path}')
                return path
    raise RuntimeError('ComfyUI completed without a VHS MP4 in gifs/videos')


async def cancel(client, prompt_id):
    for route, body in (('/queue', {'delete': [prompt_id]}), ('/interrupt', {'prompt_id': prompt_id})):
        try:
            (await client.post(route, json=body, timeout=2)).raise_for_status()
        except httpx.HTTPError as exc:
            logging.getLogger(__name__).warning('ComfyUI cancel %s %s: %s', prompt_id, route, exc)


def check_cancelled(cancelled):
    if cancelled and cancelled():
        from .media import Superseded
        raise Superseded()


async def wait_for_output(client, prompt_id, cancelled):
    while True:
        check_cancelled(cancelled)
        response = await client.get('/history/' + prompt_id)
        record = response.raise_for_status().json().get(prompt_id, {})
        status = record.get('status', {})
        for kind, detail in status.get('messages', []):
            if kind in ('execution_error', 'execution_interrupted'):
                raise RuntimeError(f"ComfyUI {prompt_id} {kind} at {detail.get('node_type')}: "
                                   f"{detail.get('exception_message', '')}")
        if status.get('status_str') in ('error', 'failed', 'interrupted'):
            raise RuntimeError(f'ComfyUI {prompt_id} failed: {status}')
        if status.get('completed'):
            return output_path(record.get('outputs', {}))
        await asyncio.sleep(.4)


async def render(payload, out, on_health=None, cancelled=None, timeout_s=TIMEOUT, *, transport=None):
    from .pipeline import settle
    graph = build_graph(payload)
    seconds = graph['3']['inputs']['duration']
    started = time.monotonic()
    check_cancelled(cancelled)
    async with httpx.AsyncClient(base_url=URL, trust_env=False, transport=transport, timeout=timeout_s) as client:
        pending = None
        try:
            async with asyncio.timeout(timeout_s):
                before = await health(client)
                if on_health:
                    on_health('before', before)
                if not before['ready']:
                    raise RuntimeError(before['error'])
                check_cancelled(cancelled)
                pending = str(uuid.uuid4())
                submitted = time.time()
                response = await client.post('/prompt', json=dict(prompt=graph, client_id=uuid.uuid4().hex,
                                                                  prompt_id=pending))
                if not response.is_success:
                    pending = None
                    raise RuntimeError(f'ComfyUI /prompt HTTP {response.status_code}: {response.text[:1500]}')
                prompt_id = response.json().get('prompt_id')
                if not prompt_id:
                    raise RuntimeError('ComfyUI /prompt returned no prompt_id')
                pending = prompt_id
                source = await wait_for_output(client, prompt_id, cancelled)
                pending = None
                completed = time.time()
                after = await health(client)
                if on_health:
                    on_health('after', after)
                check_cancelled(cancelled)
                temp = storage.temporary(out)
                try:
                    await settle(asyncio.to_thread(shutil.copyfile, source, temp))
                    check_cancelled(cancelled)
                    temp.replace(out)
                finally:
                    temp.unlink(missing_ok=True)
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise TimeoutError(f'ComfyUI SANA render timed out after {timeout_s}s ({pending})') from exc
        except (httpx.HTTPError, ValueError, OSError) as exc:
            raise RuntimeError(f'ComfyUI SANA {pending or URL}: {exc}') from exc
        finally:
            if pending:
                await cancel(client, pending)
    return dict(engine='sana25', frames=seconds * FPS, duration=seconds, prompt=graph['2']['inputs']['prompt'],
                job={'id': prompt_id, 'status': 'completed'}, http_wall_s=time.monotonic() - started,
                health_before=before, health_after=after, queue_observation={'samples': [
                    dict(status='submitted', epoch=submitted), dict(status='completed', epoch=completed)]})
