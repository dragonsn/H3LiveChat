"""Microphone-only ASR. A single local child bounds native load/decode failures."""
import asyncio
import json
import logging
import os
from pathlib import Path
import struct
import subprocess
import sys

import numpy as np

MODEL = Path(__file__).resolve().parents[1] / 'runtime/asr-qwen3'
log = logging.getLogger('uvicorn.error')


class MicrophoneASR:
    """Calls are serialized by voice.transcribe. Fall back until Web restarts."""
    load_timeout = 10
    decode_timeout = 4

    def __init__(self):
        self.worker = None
        self.ready = False

    async def close(self):
        child, self.worker = self.worker, None
        self.ready = False
        if child is not None:
            child.stdin.close()
            if child.returncode is None:
                try:
                    child.kill()
                except ProcessLookupError:
                    pass
            await child.wait()

    async def _decode(self, pcm):
        child = self.worker
        child.stdin.write(struct.pack('<I', pcm.nbytes) + pcm.tobytes())
        await child.stdin.drain()
        line = await child.stdout.readline()
        if not line:
            raise RuntimeError('Qwen3 worker exited')
        return json.loads(line).rpartition('<asr_text>')[2].strip()

    async def warmup(self):
        if self.ready:
            return
        mode = os.getenv('H3_ASR_MIC', 'qwen3').strip().lower()
        if mode == 'qwen3':
            try:
                folder = Path(os.getenv('H3_ASR_QWEN_DIR') or MODEL)
                if not folder.is_dir():
                    raise FileNotFoundError(folder)
                async with asyncio.timeout(self.load_timeout):
                    self.worker = await asyncio.create_subprocess_exec(
                        sys.executable, '-B', __file__, str(folder),
                        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    await self._decode(np.zeros(16000, np.float32))
                log.info('Microphone ASR warmed: Qwen3-ASR int8 CPU pid=%d', self.worker.pid)
            except Exception as exc:
                log.warning('Microphone ASR startup failed (%r), using SenseVoice', exc)
                await self.close()
        else:
            log.info('H3_ASR_MIC=%s, using SenseVoice', mode)
        self.ready = True

    async def __call__(self, pcm):
        if not self.ready:
            await self.warmup()
        if self.worker is not None:
            try:
                return await asyncio.wait_for(self._decode(pcm), self.decode_timeout)
            except asyncio.CancelledError:
                # An interrupted pipe read cannot be reused for a new request.
                await self.close()
                raise
            except Exception as exc:
                log.warning('Microphone ASR decode failed (%r), retrying with SenseVoice', exc)
                await self.close()
                self.ready = True
        from .native_asr import recognize
        return await asyncio.to_thread(recognize, pcm)


def serve(folder):
    import sherpa_onnx
    recognizer = sherpa_onnx.OfflineRecognizer.from_qwen3_asr(
        conv_frontend=str(folder / 'conv_frontend.onnx'),
        encoder=str(folder / 'encoder.int8.onnx'),
        decoder=str(folder / 'decoder.int8.onnx'),
        tokenizer=str(folder / 'tokenizer'),
        provider='cpu', num_threads=4, max_new_tokens=80)
    # The parent owns the only write handle. EOF also covers forced Web stops.
    source = sys.stdin.buffer
    while header := source.read(4):
        size, = struct.unpack('<I', header)
        data = source.read(size)
        if len(data) != size:
            return
        stream = recognizer.create_stream()
        stream.accept_waveform(16000, np.frombuffer(data, np.float32))
        recognizer.decode_stream(stream)
        print(json.dumps(stream.result.text), flush=True)


if __name__ == '__main__':
    serve(Path(sys.argv[1]))
