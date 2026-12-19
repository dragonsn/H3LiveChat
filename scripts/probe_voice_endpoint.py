"""Compare endpoint timings and retained words before changing call settings."""
import json,subprocess
import numpy as np
from app.audio_input import MeetingVAD
from app.native_asr import recognize
from pathlib import Path

root=Path(__file__).resolve().parents[1]
rows=[]
for seq in (1,3,4):
 path=root/'runtime/b671afe79c7e'/f'{seq:04}.mp4'
 raw=subprocess.check_output(['ffmpeg','-v','error','-i',str(path),'-vn','-ac','1','-ar','48000','-f','f32le','pipe:1'])
 pcm=np.pad(np.frombuffer(raw,np.float32),(0,48000))
 for blocks in (8,4,3):
  vad=MeetingVAD(silence_blocks=blocks);results=[]
  for offset in range(0,len(pcm)-4800+1,4800):
   speech=vad.feed(pcm[offset:offset+4800])
   if speech is not None:
    from scipy.signal import resample_poly
    results.append(dict(end_s=(offset+4800)/48000,text=recognize(resample_poly(speech,1,3))))
  rows.append(dict(source=str(path),silence_ms=blocks*100,utterances=results))
  print(rows[-1],flush=True)
(root/'evidence/acceptance/voice-endpoint-comparison.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),'utf-8')
