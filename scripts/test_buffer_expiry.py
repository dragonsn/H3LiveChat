"""Observe real idle expiry on an isolated session, without using the GPU."""
from pathlib import Path
import asyncio,json,os,sys,time,tempfile
from unittest.mock import patch
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
os.environ.update(H3_SELFTEST='1')
from app import server,lifecycle,timeline
async def test():
    assert lifecycle.TIMEOUT==300
    with tempfile.TemporaryDirectory() as tmp,patch.object(server,'RUN',Path(tmp)),patch.object(lifecycle,'LOCAL',False),patch.object(lifecycle,'log') as log:
        s=server.Session('test','')
        server.sessions[s.id]=s
        task=asyncio.create_task(lifecycle.watch(server.sessions,server.close_session))
        try:
            while not s.closed:
                await server.snapshot(s.id)
                server.get_session(s.id,activity=False)
                await asyncio.sleep(.5)
            await asyncio.sleep(.3)
            timeline.flush()
            assert s.id not in server.sessions and (s.directory/'closed').exists()
            result=log.call_args.kwargs
            assert result['reason']=='timeout' and 300<=result['inactive_s']<304
            print(json.dumps(result))
        finally:task.cancel()
asyncio.run(test())
