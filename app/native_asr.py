"""File-only independent CPU ASR verification, never opens an audio device."""
import asyncio, os, re, time, threading
import numpy as np
from pathlib import Path
from . import media

ROOT=Path(__file__).resolve().parents[1]
_recognizer=None
_recognizer_lock=threading.Lock()

def normalized(text):
    return ''.join(c for c in re.sub(r'<\|.*?\|>', '', text) if c.isalnum()).lower()

def recognize(samples):
    return recognize_with_language(samples)[0]

def recognize_with_language(samples):
    with _recognizer_lock:return _recognize(samples)

def _recognize(samples):
    global _recognizer
    if _recognizer is None:
        import sherpa_onnx
        model=ROOT/'runtime/asr/model.int8.onnx'
        if not model.exists() or model.stat().st_size<200_000_000:
            raise RuntimeError('独立本地 ASR 模型尚未安装完整，无法校验 H3 台词')
        _recognizer=sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(model),tokens=str(ROOT/'runtime/asr/tokens.txt'),
            num_threads=4,use_itn=False,language='auto',provider='cpu')
    stream=_recognizer.create_stream()
    stream.accept_waveform(16000,samples)
    _recognizer.decode_stream(stream)
    result=stream.result
    return result.text, result.lang.strip('<|>')

def _decode_mono(path):
    # The same libav AAC decode and resample as the ffmpeg command below.
    import av
    with av.open(str(path)) as movie:
        # A short mono stream needs one filter thread. Batch NumPy transfers
        # and flush the final partial block before testing the full waveform.
        batch = os.getenv('H3_ASR_BATCH_PCM', '1') == '1'
        options = {'threads': 1, 'frame_size': 8192} if batch else {}
        resampler=av.AudioResampler(format='flt', layout='mono', rate=16000, **options)
        frames=[a.to_ndarray().ravel() for frame in movie.decode(audio=0)
                for a in resampler.resample(frame)]
        frames.extend(a.to_ndarray().ravel() for a in resampler.resample(None))
        return np.concatenate(frames)

async def read_audio(path):
    start=time.perf_counter()
    try:
        samples=await asyncio.to_thread(_decode_mono,path)
    except (ImportError,OSError,ValueError,IndexError):
        raw=await media.command(['ffmpeg','-v','error','-i',str(path),'-vn','-ac','1','-ar','16000','-f','f32le','pipe:1'])
        samples=np.frombuffer(raw,np.float32)
    extracted=time.perf_counter()
    block=160
    energy=np.sqrt(np.mean(samples[:len(samples)//block*block].reshape(-1,block)**2,axis=1))
    active=np.flatnonzero(energy>max(.008,float(energy.max(initial=0))*.05))
    # Do not seek based on relative peak loudness. Preserve soft consonants
    # and leave extra runway for decoder priming and the visual transition.
    audible=np.flatnonzero(energy>.004)
    return {'samples':samples,'started':start,'extracted':extracted,
            'quiet_lead_s':float(audible[0]*.01) if len(audible) else 0.,
            'audio_empty':not len(samples) or float(np.max(np.abs(samples),initial=0))<=1e-5,
            'audio_onset_s':float(active[0]*.01) if len(active) else None,
            'checked':time.perf_counter()}

async def verify(path, texts, prepared=None):
    prepared=prepared or await read_audio(path)
    samples=prepared['samples'];start=prepared['started'];extracted=prepared['extracted']
    recognize_start=time.perf_counter()
    # Publication can finish between the presence check and background ASR.
    checked=prepared.get('checked',recognize_start)
    error=None
    detected=None
    try:transcript,detected=await asyncio.to_thread(recognize_with_language,samples) if not prepared['audio_empty'] else ('',None)
    except Exception as e:transcript='';error=str(e)
    recognize_end=time.perf_counter()
    expected=''.join(texts)
    return {'expected':expected,'recognized':transcript,'detected_language':detected,
            'exact':normalized(expected)==normalized(transcript) if not error else None,
            'diagnostic_error':error,'blocking':False,'audio_empty':prepared['audio_empty'],
            'normalization':'Unicode letters/digits only; punctuation/space/case ignored; no homophone substitutions',
            'duration_s':len(samples)/16000,'asr_s':time.perf_counter()-start,
            'audio_onset_s':prepared['audio_onset_s'],
            'onset_method':'10ms RMS exceeds max(0.008, 5% peak); energy onset, not forced word alignment',
            'engine':'independent SenseVoice INT8 CPU',
            'timing':{'ffmpeg_audio_decode_resample_s':extracted-start,
                      'rms_prepare_s':checked-extracted,
                      'post_check_wait_s':recognize_start-checked,
                      'asr_inference_s':recognize_end-recognize_start},
            'audio':'generate','tts_calls':0}
