"""Run the real 300 s watchdog with a pending speculative render and background traffic."""
import asyncio, json, os, sys, tempfile
from pathlib import Path
from unittest.mock import patch

os.environ['H3_SELFTEST']='1'
sys.path.insert(0,str(Path(sys.argv[1]).resolve()))
from app import server, lifecycle, timeline

async def main():
    assert lifecycle.TIMEOUT == 300
    async def pending(*args, **kwargs):
        await asyncio.sleep(601)

    with tempfile.TemporaryDirectory() as tmp, patch.object(server,'RUN',Path(tmp)), \
            patch.object(lifecycle,'LOCAL',False), patch.object(lifecycle,'log') as events:
        s=server.Session('test','')
        server.sessions[s.id]=s
        if hasattr(s,'motion'):
            s.motion.enabled=True
            s.motion.reset(5,'speech:1',4.1)
            task=s.motion.start(s,dict(parent='speech:1',version=5),pending)
        elif getattr(s,'playout',None):
            task=s.playout.launch(s,dict(parent='speech:1',version=5),pending)
        else:
            task=s.track(pending())
        watcher=asyncio.create_task(lifecycle.watch(server.sessions,server.close_session))
        try:
            async with asyncio.timeout(308):
                while not s.closed:
                    await server.snapshot(s.id)
                    server.get_session(s.id,activity=False)
                    await asyncio.sleep(.5)
                await asyncio.sleep(.5)
                timeline.flush()
            record=events.call_args.kwargs
            assert task.cancelled() and not s.background_tasks
            assert s.id not in server.sessions and (s.directory/'closed').exists()
            assert record['reason']=='timeout' and 300<=record['inactive_s']<305
            print(json.dumps(dict(**record,background_cancelled=True,gpu_used=False)))
        finally:
            watcher.cancel()
            await asyncio.gather(watcher,return_exceptions=True)

if __name__=='__main__':
    asyncio.run(main())
