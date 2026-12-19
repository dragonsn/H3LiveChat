"""Small dedicated disk pool; media becomes visible only after atomic replace."""
import asyncio,functools,json,os,uuid,time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

POOL=ThreadPoolExecutor(max_workers=2,thread_name_prefix='h3-io')

async def run(fn,*args):
    def work():
        from . import timeline
        start=time.time()
        try:return fn(*args)
        finally:timeline.emit('io_'+getattr(fn,'__name__','operation'),start,time.time(),'cpu',measurement='dedicated disk worker')
    return await asyncio.get_running_loop().run_in_executor(POOL,work)

def temporary(dst):
    dst=Path(dst)
    return dst.with_name('.'+dst.stem+'.pending-'+uuid.uuid4().hex+dst.suffix)

def atomic_bytes(dst,data):
    dst=Path(dst);temp=temporary(dst)
    try:
        temp.write_bytes(data)
        os.replace(temp,dst)
    finally:temp.unlink(missing_ok=True)

def atomic_json(dst,data):
    atomic_bytes(dst,json.dumps(data,ensure_ascii=False,indent=2).encode('utf-8'))
