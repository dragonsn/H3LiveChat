"""Read-only NVML board telemetry, no CUDA context or connection to any service."""
import csv, ctypes as c, time, argparse
from pathlib import Path

class Memory(c.Structure):
    _fields_=[(k,c.c_ulonglong) for k in ('total','free','used')]
class Util(c.Structure):
    _fields_=[(k,c.c_uint) for k in ('gpu','memory')]
def checked(status):
    if status: raise OSError('NVML status = '+str(status))
class Board:
    def __init__(self):
        self.lib=c.CDLL(r'C:\Windows\System32\nvml.dll')
        checked(self.lib.nvmlInit_v2())
        self.handle=c.c_void_p()
        checked(self.lib.nvmlDeviceGetHandleByIndex_v2(0,c.byref(self.handle)))
    def sample(self):
        m,u=Memory(),Util()
        checked(self.lib.nvmlDeviceGetMemoryInfo(self.handle,c.byref(m)))
        checked(self.lib.nvmlDeviceGetUtilizationRates(self.handle,c.byref(u)))
        return (round(time.time(),5),m.total//2**20,m.used//2**20,m.free//2**20,u.gpu,u.memory)
    def close(self):
        checked(self.lib.nvmlShutdown())
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--seconds',type=float,default=60)
    p.add_argument('--ms',type=int,default=200)
    p.add_argument('--name',default='board')
    a=p.parse_args()
    board=Board()
    out=Path(__file__).resolve().parent
    try:
        with (out/(Path(a.name).name+'.csv')).open('x',newline='',buffering=1) as f:
            w=csv.writer(f)
            w.writerow(('epoch','total_MiB','used_MiB','free_MiB','gpu_pct','mem_busy_pct'))
            end=time.monotonic()+a.seconds
            while time.monotonic()<end and not (out/'sample.stop').exists():
                w.writerow(board.sample())
                time.sleep(a.ms/1000)
    finally: board.close()
