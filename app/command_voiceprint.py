"""Local, optional CAM++ verification for exact UI commands."""
import asyncio
import json
import logging
import os

import numpy as np
from fastapi import HTTPException, Request
from scipy.signal import resample_poly

from . import character_pack, storage
from .audio_input import SpeechDetector, normalize
from .config import ROOT

PROFILE = ROOT / 'runtime/private/command-voiceprint.json'
RATE = character_pack.RATE
API = '/api/command-voiceprint'
logger = logging.getLogger('uvicorn.error')


def threshold():
    try:
        value = float(os.getenv('H3_COMMAND_VOICEPRINT_THRESHOLD', '0.45'))
        if -1 <= value <= 1:
            return value
    except ValueError:
        pass
    logger.warning('Invalid H3_COMMAND_VOICEPRINT_THRESHOLD, using 0.45')
    return 0.45


def unit(vector):
    norm = np.linalg.norm(vector)
    if not np.isfinite(norm) or norm < 1e-9 or vector.ndim != 1:
        raise ValueError('Invalid speaker embedding')
    return vector / norm


def embedding(samples):
    features = character_pack.speaker_features(samples)
    model = character_pack.speaker_model()
    return unit(model.run(None, {model.get_inputs()[0].name: features[None]})[0][0])


def speaker_span(samples):
    """Trim only the VAD margins used for game verification. ASR keeps the full input."""
    active = np.flatnonzero(np.asarray(SpeechDetector().feed(samples)) >= .5)
    if len(active)*512 < 2400:
        return samples
    return samples[max(0, active[0]*512-640):(active[-1]+1)*512+640]


def allows(samples, *, game=False):
    """MeetingVAD returns an independent 48 kHz utterance before reset."""
    try:
        try:
            data = PROFILE.read_bytes()
        except FileNotFoundError:
            return True
        owner = unit(np.asarray(json.loads(data)['embedding'], dtype=np.float32))
        pcm = resample_poly(samples, 1, 3)
        score = float(owner @ embedding(speaker_span(pcm) if game else pcm))
        cutoff = threshold()
        logger.info('Command voiceprint cosine=%.4f threshold=%.4f allowed=%s',
                    score, cutoff, score >= cutoff)
        return score >= cutoff
    except Exception:
        logger.warning('Command ignored: voiceprint verification failed. Re-enroll or delete in settings.',
                       exc_info=True)
        return False


def status():
    return {'enrolled': PROFILE.is_file(), 'threshold': threshold()}


def enroll(pcm):
    samples, meta = normalize(np.frombuffer(pcm, '<i2').astype(np.float32) / 32768)
    if meta['input_rms_dbfs'] < -65 or sum(p >= .5 for p in SpeechDetector().feed(samples)) < 47:
        raise HTTPException(422, 'Record at least 1.5 seconds of clear speech')
    vector = embedding(samples)
    PROFILE.parent.mkdir(parents=True, exist_ok=True)
    storage.atomic_json(PROFILE, {'embedding': vector.tolist()})
    return status()


def install(app):
    app.get(API)(status)

    @app.put(API)
    async def upload(request: Request):
        pcm = bytearray()
        async for chunk in request.stream():
            if len(pcm) + len(chunk) > 10 * RATE:
                raise HTTPException(413, 'Maximum recording length is five seconds')
            pcm.extend(chunk)
        if len(pcm) < 6 * RATE or len(pcm) % 2:
            raise HTTPException(422, 'Expected 3-5 seconds of mono 16 kHz signed PCM16LE')
        try:
            return await asyncio.to_thread(enroll, pcm)
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning('Command voiceprint enrollment failed', exc_info=True)
            raise HTTPException(503, 'Voiceprint enrollment unavailable') from exc

    @app.delete(API)
    def delete():
        PROFILE.unlink(missing_ok=True)
        return status()
