"""Download pinned official CPU llama.cpp runtime inside the checkout only."""
import hashlib
import io
import os
from pathlib import Path
import zipfile
import httpx

ROOT=Path(__file__).resolve().parents[1]
URL='https://github.com/ggml-org/llama.cpp/releases/download/b13171/llama-b13171-bin-win-cpu-x64.zip'
if __name__=='__main__':
    dest=ROOT/'tools/llama'
    if (dest/'llama-server.exe').exists():
        print('CPU runtime already present:',dest)
    else:
        proxy=os.getenv('H3_DOWNLOAD_PROXY')
        with httpx.Client(proxy=proxy,timeout=180,follow_redirects=True) as client:
            r=client.get(URL);r.raise_for_status()
        data=r.content
        dest.mkdir(parents=True,exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for name in archive.namelist():
                target=(dest/name).resolve()
                if not target.is_relative_to(dest.resolve()):raise RuntimeError('Invalid archive path')
            archive.extractall(dest)
        print('Downloaded official llama.cpp b13171; sha256:',hashlib.sha256(data).hexdigest())
