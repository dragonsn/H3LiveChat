"""Independent CPU ASR download, pinned revision and SHA256 verified."""
import hashlib,json,subprocess,concurrent.futures
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]/'runtime/asr'
ROOT.mkdir(parents=True,exist_ok=True)
REPO='csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17'
REV='2365baeacb507f821a0c8120fcee3d484dba7a07'
SHA='c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51'
SIZE=239233841
URL=f'https://huggingface.co/{REPO}/resolve/{REV}/'
def download(i):
    first=i*SIZE//8;last=(i+1)*SIZE//8-1
    out=ROOT/f'model.part{i}'
    if out.exists() and out.stat().st_size==last-first+1:return
    subprocess.run(['curl.exe','-sS','-L','--fail','--connect-timeout','15','--max-time','240','--range',f'{first}-{last}',URL+f'model.int8.onnx?part={i}', '-o',str(out)],check=True)
    if out.stat().st_size!=last-first+1:raise RuntimeError('Range download incomplete')
    print(f'part {i} complete',flush=True)
if __name__=='__main__':
    model=ROOT/'model.int8.onnx'
    if not model.exists() or model.stat().st_size!=SIZE or hashlib.sha256(model.read_bytes()).hexdigest()!=SHA:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:list(pool.map(download,range(8)))
        temp=ROOT/'model.verified.tmp'
        with temp.open('wb') as f:
            for i in range(8):f.write((ROOT/f'model.part{i}').read_bytes())
        if hashlib.sha256(temp.read_bytes()).hexdigest()!=SHA:raise RuntimeError('ASR model checksum mismatch')
        temp.replace(model)
    subprocess.run(['curl.exe','-sS','-L','--fail','--max-time','30',URL+'tokens.txt','-o',str(ROOT/'tokens.txt')],check=True)
    (ROOT/'source.json').write_text(json.dumps({'repo':REPO,'revision':REV,'sha256':SHA,'size':SIZE,'verified':True}),encoding='utf-8')
    print('Independent ASR ready, SHA256 verified',flush=True)
