"""Pinned official llama.cpp CUDA build, isolated under this checkout."""
import concurrent.futures,hashlib,json,os,shutil,subprocess,zipfile,time
import httpx
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
ASSET='llama-b13171-bin-win-cuda-12.4-x64.zip'
SIZE=377856069
SHA='eeb76673d161f9711eccc069628d922ed2e21447f9204908a8b51c48bf07207b'
URL='https://github.com/ggml-org/llama.cpp/releases/download/b13171/'+ASSET
D=ROOT/'tools/downloads/llama-cuda';D.mkdir(parents=True,exist_ok=True)
DEST=ROOT/'tools/llama-cuda';DEST.mkdir(exist_ok=True)
def part(i):
    first=i*SIZE//8;last=(i+1)*SIZE//8-1;out=D/f'part{i}'
    if out.exists() and out.stat().st_size==last-first+1:return
    have=out.stat().st_size if out.exists() else 0
    with httpx.Client(timeout=20,follow_redirects=True) as client:
        while have<last-first+1:
            begin=first+have;end=min(last,begin+4*1024*1024-1)
            for retry in range(5):
                try:
                    response=client.get(URL+f'?chunk={begin}',headers={'Range':f'bytes={begin}-{end}'})
                    response.raise_for_status()
                    if len(response.content)!=end-begin+1 or not response.headers.get('content-range','').startswith(f'bytes {begin}-'):
                        raise RuntimeError('Wrong HTTP range')
                    with out.open('ab') as f:f.write(response.content)
                    have+=len(response.content);break
                except (httpx.HTTPError,RuntimeError):
                    if retry==4:raise
                    time.sleep(.5)
    if out.stat().st_size!=last-first+1:raise RuntimeError('Invalid range size')
    print('downloaded',i,flush=True)
if __name__=='__main__':
    archive=D/ASSET
    if not archive.exists() or hashlib.sha256(archive.read_bytes()).hexdigest()!=SHA:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:list(pool.map(part,range(8)))
        with archive.open('wb') as f:
            for i in range(8):f.write((D/f'part{i}').read_bytes())
        if hashlib.sha256(archive.read_bytes()).hexdigest()!=SHA:raise RuntimeError('Official release SHA256 mismatch')
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            if not (DEST/name).resolve().is_relative_to(DEST.resolve()):raise RuntimeError('Unsafe archive path')
        z.extractall(DEST)
    source=Path(os.environ['CUDA_PATH'])/'bin';copied=[]
    for name in ['cudart64_12.dll','cublas64_12.dll','cublasLt64_12.dll']:
        src=source/name
        if not src.exists():raise RuntimeError('Missing installed CUDA runtime '+str(src))
        shutil.copyfile(src,DEST/name)
        copied.append({'source':str(src),'file':name,'sha256':hashlib.sha256(src.read_bytes()).hexdigest()})
    (DEST/'source.json').write_text(json.dumps({'release':'b13171','url':URL,'sha256':SHA,'local_cuda_copies':copied},indent=2))
    subprocess.run([str(DEST/'llama-server.exe'),'--list-devices'],check=True)
