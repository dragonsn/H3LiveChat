"""Independent local SenseVoice ASR, CPU only; no shared speech service or audio device."""
import sys,json,base64
from pathlib import Path
import numpy as np
import sherpa_onnx
root=Path(__file__).resolve().parents[1]
recognizer=sherpa_onnx.OfflineRecognizer.from_sense_voice(model=str(root/'runtime/asr/model.int8.onnx'),tokens=str(root/'runtime/asr/tokens.txt'),num_threads=4,use_itn=False,language='zh',provider='cpu')
for line in sys.stdin:
 try:
  x=np.frombuffer(base64.b64decode(json.loads(line)['pcm']),np.float32)
  s=recognizer.create_stream();s.accept_waveform(16000,x);recognizer.decode_stream(s)
  print(json.dumps({'text':s.result.text},ensure_ascii=False),flush=True)
 except Exception as e:print(json.dumps({'error':str(e)}),flush=True)
