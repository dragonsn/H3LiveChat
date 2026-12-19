"""Pinned official Qwen 1.7B Q8 weights, ranged resumable and SHA256 checked."""
import concurrent.futures,hashlib,json,time
from pathlib import Path
import httpx
ROOT=Path(__file__).resolve().parents[1]
REPO='Qwen/Qwen3-1.7B-GGUF';REV='90862c4b9d2787eaed51d12237eafdfe7c5f6077'
NAME='Qwen3-1.7B-Q8_0.gguf';SIZE=1834426016
SHA='061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a'
URL=f'https://huggingface.co/{REPO}/resolve/{REV}/{NAME}'
D=ROOT/'tools/downloads/qwen17';D.mkdir(parents=True,exist_ok=True)
MODEL=ROOT/'runtime/models'/NAME
def part(i):
    first=i*SIZE//16;last=(i+1)*SIZE//16-1;path=D/f'part{i}'
    have=path.stat().st_size if path.exists() else 0
    if have>last-first+1:raise RuntimeError('Invalid partial download')
    with httpx.Client(timeout=25,follow_redirects=True) as c:
        while have<last-first+1:
            begin=first+have;end=min(last,begin+4*1024*1024-1)
            for retry in range(6):
                try:
                    r=c.get(URL+f'?range_start={begin}',headers={'Range':f'bytes={begin}-{end}'})
                    r.raise_for_status()
                    if len(r.content)!=end-begin+1 or not r.headers.get('content-range','').startswith(f'bytes {begin}-'):
                        raise RuntimeError('Unexpected HTTP range')
                    with path.open('ab') as f:f.write(r.content)
                    have+=len(r.content);break
                except (httpx.HTTPError,RuntimeError):
                    if retry==5:raise
                    time.sleep(min(3, .5*(retry+1)))
    print('part',i,'complete',flush=True)
if __name__=='__main__':
    if not MODEL.exists() or MODEL.stat().st_size!=SIZE or hashlib.sha256(MODEL.read_bytes()).hexdigest()!=SHA:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as p:list(p.map(part,range(16)))
        temp=MODEL.with_suffix('.tmp')
        with temp.open('wb') as out:
            for i in range(16):
                with (D/f'part{i}').open('rb') as f:
                    while data:=f.read(4*1024*1024):out.write(data)
        if hashlib.sha256(temp.read_bytes()).hexdigest()!=SHA:raise RuntimeError('Official weight checksum mismatch')
        temp.replace(MODEL)
    MODEL.with_suffix('.source.json').write_text(json.dumps({'repo':REPO,'revision':REV,'sha256':SHA,'size':SIZE},indent=2))
    print('Verified',MODEL,flush=True)
