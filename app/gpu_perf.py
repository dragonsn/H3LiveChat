"""Best-effort whole-device measurements for a single render and publication."""
import asyncio
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from . import gpu_guard


_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix='gpu-perf')


def query_gpu():
    if os.name == 'nt' and os.getenv('H3_NVML') != '0':
        try:
            return gpu_guard.device_metrics()
        except (AttributeError, OSError):
            pass
    result = subprocess.run(
        ['nvidia-smi', '--query-gpu=utilization.gpu,memory.used,memory.total',
         '--format=csv,noheader,nounits'],
        capture_output=True, check=True, timeout=1.4,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    lines = result.stdout.strip().splitlines()
    if len(lines) != 1:
        return None
    return tuple(map(int, lines[0].split(b',')))


class GpuSampler:
    FINAL_WAIT_S = .025

    def __init__(self, query=None, interval=0.25):
        self.query = query or query_gpu
        self.interval = interval
        self.samples = []
        self.stop = asyncio.Event()
        self.task = asyncio.create_task(self._run())

    async def _sample(self):
        try:
            future = asyncio.get_running_loop().run_in_executor(_pool, self.query)
            async with asyncio.timeout(1.5):
                reading = await future
            if reading is None:
                return
            util, used, total = reading
            if (all(type(x) is int for x in (util, used, total))
                    and 0 <= util <= 100 and 0 <= used <= total and total > 0):
                self.samples.append((util, used, total))
        except Exception:
            # A driver error, timeout or malformed reading loses only this sample.
            return

    async def _run(self):
        while True:
            due = time.monotonic() + self.interval
            await self._sample()
            try:
                async with asyncio.timeout(max(.01, due - time.monotonic())):
                    await self.stop.wait()
                break
            except TimeoutError:
                continue
        await self._sample()

    async def close(self):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)

    async def finish(self):
        self.stop.set()
        # Never put the full driver timeout on the critical path.
        await asyncio.wait([self.task], timeout=self.FINAL_WAIT_S)
        await self.close()
        util = [u for u, _, _ in self.samples]
        return dict(
            gpu_util_avg=round(sum(util) / len(util), 1) if util else None,
            gpu_util_peak=max(util, default=None),
            gpu_mem_peak_mb=max((m for _, m, _ in self.samples), default=None),
            gpu_mem_min_free_mb=min((t-m for _, m, t in self.samples), default=None),
            gpu_mem_total_mb=self.samples[-1][2] if util else None)
