import asyncio,sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.speech import synthesize
from app.voice import transcribe
import wave,numpy as np
from scipy.signal import resample_poly
async def main():
 c=json.loads(Path('characters/characters.json').read_text(encoding='utf-8'))[0];p,_=await synthesize('招招手，换个衣服。',c,Path('runtime/voice-test'),5.1667)
 with wave.open(str(p),'rb') as w:sr=w.getframerate();ch=w.getnchannels();x=np.frombuffer(w.readframes(w.getnframes()),np.int16).reshape(-1,ch).mean(axis=1).astype(np.float32)/32768
 from math import gcd
 g=gcd(sr,48000);x=resample_poly(x,48000//g,sr//g)
 print(await transcribe(x),flush=True)
asyncio.run(main())
