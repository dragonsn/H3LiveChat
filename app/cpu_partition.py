"""Windows core partition. Touch only this process and the verified Tela owner."""
import ctypes,json,os,time
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def _api():
    from ctypes import wintypes as w
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];k.OpenProcess.restype=w.HANDLE
    k.CloseHandle.argtypes=[w.HANDLE]
    k.GetProcessAffinityMask.argtypes=[w.HANDLE,ctypes.POINTER(ctypes.c_size_t),ctypes.POINTER(ctypes.c_size_t)]
    k.SetProcessAffinityMask.argtypes=[w.HANDLE,ctypes.c_size_t]
    k.QueryFullProcessImageNameW.argtypes=[w.HANDLE,w.DWORD,w.LPWSTR,ctypes.POINTER(w.DWORD)]
    k.GetProcessTimes.argtypes=[w.HANDLE]+[ctypes.POINTER(w.FILETIME)]*4
    return k

def cores():
    k=_api();size=ctypes.c_ulong(0)
    k.GetLogicalProcessorInformation(None,ctypes.byref(size))
    buf=ctypes.create_string_buffer(size.value)
    if not k.GetLogicalProcessorInformation(buf,ctypes.byref(size)):raise ctypes.WinError(ctypes.get_last_error())
    # x64 SYSTEM_LOGICAL_PROCESSOR_INFORMATION: ULONG_PTR, enum, 16-byte union.
    if ctypes.sizeof(ctypes.c_void_p)!=8:raise RuntimeError('CPU 分核仅支持 Windows x64')
    return [int.from_bytes(buf.raw[i:i+8],'little') for i in range(0,size.value,32)
            if int.from_bytes(buf.raw[i+8:i+12],'little')==0]

def affinity(pid,mask=None,owner=None):
    from ctypes import wintypes as w
    k=_api();h=k.OpenProcess(0x0200|0x1000,False,pid)
    if not h:raise ctypes.WinError(ctypes.get_last_error())
    try:
        if owner:
            buf=ctypes.create_unicode_buffer(32768);n=w.DWORD(len(buf))
            if not k.QueryFullProcessImageNameW(h,0,buf,ctypes.byref(n)):raise ctypes.WinError(ctypes.get_last_error())
            if Path(buf.value).resolve()!=Path(owner['executable']).resolve():raise RuntimeError('Tela 所有权路径不符，未修改亲和性')
            times=[w.FILETIME() for _ in range(4)]
            if not k.GetProcessTimes(h,*[ctypes.byref(x) for x in times]):raise ctypes.WinError(ctypes.get_last_error())
            created=((times[0].dwHighDateTime<<32)|times[0].dwLowDateTime)/1e7-11644473600
            expected=datetime.fromisoformat(owner['started'].replace('Z','+00:00')).timestamp()
            if abs(created-expected)>2:raise RuntimeError('Tela PID 已被复用，未修改亲和性')
        elif pid!=os.getpid():raise RuntimeError('禁止修改非本项目进程的 CPU 亲和性')
        current=ctypes.c_size_t();system=ctypes.c_size_t()
        if not k.GetProcessAffinityMask(h,ctypes.byref(current),ctypes.byref(system)):raise ctypes.WinError(ctypes.get_last_error())
        if mask is not None:
            if not mask or mask & ~system.value:raise ValueError('invalid CPU mask')
            if not k.SetProcessAffinityMask(h,mask):raise ctypes.WinError(ctypes.get_last_error())
        return current.value
    finally:k.CloseHandle(h)

def activate():
    if os.name!='nt':raise RuntimeError('CPU 分核仅支持 Windows')
    groups=cores()
    if len(groups)<8:raise RuntimeError('物理核心不足，未修改 CPU 亲和性')
    owner=json.loads((ROOT/'runtime/tela.owner.json').read_text('utf-8-sig'))
    cpu=sum(groups[-4:]);gpu=sum(groups[:-4]);before=affinity(os.getpid())
    tela_before=affinity(owner['pid'],owner=owner)
    # Preserve any externally restricted core set instead of broadening it.
    gpu &= tela_before;cpu &= before
    if not gpu or not cpu or gpu&cpu:raise RuntimeError('CPU 核分配无有效交集')
    affinity(owner['pid'],gpu,owner)
    try:affinity(os.getpid(),cpu)
    except BaseException:
        affinity(owner['pid'],tela_before,owner);raise
    return {'at':time.time(),'owner':owner,'app_pid':os.getpid(),'physical_core_masks':groups,
            'app_before':before,'tela_before':tela_before,'app_mask':cpu,'tela_mask':gpu}

def restore(record):
    if affinity(record['owner']['pid'],owner=record['owner'])==record['tela_mask']:
        affinity(record['owner']['pid'],record['tela_before'],record['owner'])
    affinity(os.getpid(),record['app_before'])
