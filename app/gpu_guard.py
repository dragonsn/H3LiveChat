"""Yield only this project's LLM to CPU when shared GPU headroom is low."""
import asyncio, atexit, ctypes as ct, functools, json, os, subprocess, time
from pathlib import Path
import httpx

ROOT=Path(__file__).resolve().parents[1]
MIN_FREE_MB=int(os.getenv('H3_GPU_MIN_FREE_MB','2048'))

def pressure(snapshot, threshold=MIN_FREE_MB):
    if snapshot.get('degraded_reason'): return 'Tela degraded: '+snapshot['degraded_reason']
    values=[snapshot[k] for k in ('tela_free_mb','driver_free_mb') if isinstance(snapshot.get(k),(int,float))]
    if values and min(values)<threshold: return f'free VRAM {min(values)} MiB < {threshold} MiB'
    return None

def _checked(rc):
    if rc:
        raise OSError(f"NVML error {rc}")


@functools.lru_cache(maxsize=1)
def _driver():
    # Only successful loads are cached. Balance each init at process exit.
    lib = ct.WinDLL("nvml.dll", winmode=0x800)  # System32
    _checked(lib.nvmlInit_v2())
    atexit.register(lib.nvmlShutdown)
    return lib


def device_metrics():
    """Return whole-card utilization and used/total MiB on single-GPU hosts."""
    lib = _driver()
    count = ct.c_uint()
    _checked(lib.nvmlDeviceGetCount_v2(ct.byref(count)))
    if count.value != 1:
        return None
    device = ct.c_void_p()
    _checked(lib.nvmlDeviceGetHandleByIndex_v2(0, ct.byref(device)))
    rates = (ct.c_uint * 2)()
    memory = (ct.c_ulonglong * 3)()  # total, free, used
    _checked(lib.nvmlDeviceGetUtilizationRates(device, ct.byref(rates)))
    _checked(lib.nvmlDeviceGetMemoryInfo(device, ct.byref(memory)))
    return rates[0], memory[2] // 1048576, memory[0] // 1048576


def _sample_nvml(field):
    lib = _driver()
    device = ct.c_void_p()
    _checked(lib.nvmlDeviceGetHandleByIndex_v2(0, ct.byref(device)))
    if field == "free":
        memory = (ct.c_ulonglong * 3)()
        _checked(lib.nvmlDeviceGetMemoryInfo(device, ct.byref(memory)))
        return memory[1] // 1048576
    rates = (ct.c_uint * 2)()
    _checked(lib.nvmlDeviceGetUtilizationRates(device, ct.byref(rates)))
    return rates[0]


async def nvml_sample(field):
    if os.name == "nt" and os.getenv("H3_NVML") == "1":
        try:
            return await asyncio.wait_for(asyncio.to_thread(_sample_nvml, field), 3)
        except (AttributeError, OSError, TimeoutError):
            pass
    return None


class Guard:
    def __init__(self):
        self.lease=asyncio.Lock();self.check_lock=asyncio.Lock();self.last_check=0
        self.state={'mode':'unknown','threshold_mb':MIN_FREE_MB,'automatic_restore':False}
    def emit(self,event,**data):
        with (ROOT/'runtime/gpu-guard.jsonl').open('a',encoding='utf-8') as f:
            f.write(json.dumps({'at':time.time(),'event':event,**data},ensure_ascii=False)+'\n')
    def mode(self):
        if os.getenv('H3_EXTERNAL_LLM')=='1':return 'external'
        owner=json.loads((ROOT/'runtime/llm.owner.json').read_text('utf-8-sig'))
        executable=Path(owner['executable']).resolve()
        if executable== (ROOT/'tools/llama/llama-server.exe').resolve():return 'cpu'
        if executable== (ROOT/'tools/llama-cuda/llama-server.exe').resolve():return 'gpu'
        raise RuntimeError('LLM ownership is not a recognized project executable')
    async def sample(self):
        from . import engine
        async with httpx.AsyncClient(timeout=3,trust_env=False,verify=False) as c:
            r=await c.get(os.getenv('H3_TELA_URL','http://127.0.0.1:8766')+'/health');r.raise_for_status();h=r.json()
        free = await nvml_sample("free")
        if free is None:
            p=await asyncio.create_subprocess_exec('nvidia-smi','--query-gpu=memory.free','--format=csv,noheader,nounits','-i','0',
                stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
            out,err=await asyncio.wait_for(p.communicate(),5)
            if p.returncode:raise RuntimeError('Cannot read GPU memory: '+err.decode(errors='replace')[:100])
            free = int(out.strip())
        return {'tela_free_mb':h.get('vram_free_mb'),'driver_free_mb':free,
            'degraded_reason':h.get('residency',{}).get('degraded_reason',''),
            'aux_resident':h.get('residency',{}).get('aux_resident'),'sample_at':time.time()}
    async def demote(self, reason):
        # Waiting for a short current LLM completion avoids killing an in-flight reply.
        async with self.lease:
            if self.mode()=='cpu':return
            self.state['mode']='switching_to_cpu';self.emit('demotion_start',reason=reason,**self.state)
            for script,args in [('demote-llm.ps1',[])]:
                # Child servers may inherit handles; wait on the controller PID,
                # never on a pipe EOF that a persistent server can keep open.
                with (ROOT/'runtime/gpu-guard-control.log').open('ab') as log:
                    p=await asyncio.create_subprocess_exec('powershell','-NoProfile','-File',str(ROOT/'scripts'/script),*args,
                        cwd=str(ROOT),stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
                    await asyncio.wait_for(p.wait(),90)
                if p.returncode:raise RuntimeError('LLM CPU fallback failed; see runtime/gpu-guard-control.log')
            async with httpx.AsyncClient(timeout=3,trust_env=False,verify=False) as c:
                for _ in range(120):
                    try:
                        if (await c.get('http://127.0.0.1:8871/v1/models')).is_success:break
                    except httpx.HTTPError:pass
                    await asyncio.sleep(.25)
                else:raise RuntimeError('CPU LLM did not become ready')
            if self.mode()!='cpu':raise RuntimeError('CPU fallback ownership was not confirmed')
            self.state.update(mode='cpu',last_demotion_at=time.time(),last_demotion_reason=reason)
            self.state.update(await self.sample());self.emit('demotion_complete',**self.state)
    async def ensure(self, force=False):
        async with self.check_lock:
            if force or time.monotonic()-self.last_check>1:
                self.state.update(await self.sample());self.state['mode']=self.mode()
                self.last_check=time.monotonic();self.state.pop('error',None)
                reason=pressure(self.state)
                if reason and self.state['mode']=='gpu':await self.demote(reason)
                # A CPU fallback cannot cure VRAM taken by unrelated services.
                if self.state.get('degraded_reason'):
                    raise RuntimeError('Tela 已降级；本项目 LLM 已退让 CPU，暂停提交视频：'+self.state['degraded_reason'])
                free=[self.state.get(k) for k in ('tela_free_mb','driver_free_mb')]
                if any(isinstance(x,(int,float)) and x<1024 for x in free):
                    raise RuntimeError('空闲显存不足 1 GiB；本项目 LLM 已退让 CPU，暂停提交视频。')
            if self.state.get('error'):raise RuntimeError(self.state['error'])
        return dict(self.state)
    async def watch(self, enabled=lambda: True):
        while True:
            if not enabled():
                await asyncio.sleep(1)
                continue
            try:await self.ensure(force=True)
            except asyncio.CancelledError:raise
            except Exception as e:
                self.state['error']=str(e) or type(e).__name__;self.emit('guard_error',error=self.state['error'])
            await asyncio.sleep(1)

guard=Guard()
