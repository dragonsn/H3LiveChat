import sys,time,asyncio,subprocess,numpy as np,json,statistics as st
from pathlib import Path
root=Path('qa-records/stutter')
sys.path.insert(0,str(root/'work'))
from app import native_asr, gpu_guard
import av
async def run():
 d={'audio':[],'driver':[]}
 await gpu_guard.sample_gpu('utilization.gpu')
 for p in sorted((root/'trial/runtime/9a4cc65373fc').glob('????.mp4')):
  start=time.perf_counter()
  a=await asyncio.to_thread(native_asr._decode_audio,p)
  t=time.perf_counter()
  b=np.frombuffer(subprocess.check_output(['ffmpeg','-v','error','-i',str(p),'-vn','-ac','1','-ar','16000','-f','f32le','pipe:1']),np.float32)
  t2=time.perf_counter()
  d['audio'].append(dict(src=p.name,n=len(a),equal=bool(np.array_equal(a,b)),pyav_ms=round((t-start)*1e3,2),ffmpeg_ms=round((t2-t)*1e3,2)))
  assert np.array_equal(a,b)
 for n in range(12):
  start=time.perf_counter()
  nv=await gpu_guard.sample_gpu('utilization.gpu')
  t=time.perf_counter()
  smi=int(subprocess.check_output(['nvidia-smi','--query-gpu=utilization.gpu','--format=csv,noheader,nounits','-i','0']))
  t2=time.perf_counter()
  d['driver'].append(dict(nvml=nv,smi=smi,nvml_ms=round((t-start)*1e3,3),smi_ms=round((t2-t)*1e3,2)))
 Path('docs/stutter-buffer/micro.json').write_text(json.dumps(d,indent=1))
 for k,arr in d.items():
  for f in arr[0]:
   if f.endswith('ms'):print(k,f,st.median(r[f] for r in arr))
asyncio.run(run())
