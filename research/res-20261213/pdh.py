"""WDDM process counters, read-only. No driver context or application interaction."""
from pathlib import Path
import ctypes as c,time,csv,argparse
class Value(c.Structure):
    _fields_=[('status',c.c_uint32),('data',c.c_int64)]
def check(v):
    if v!=0:raise OSError(hex(v&0xffffffff))
def main():
    cli=argparse.ArgumentParser()
    cli.add_argument('--instance',default='pid_106788_luid_0x00000000_0x000156D0_phys_0')
    cli.add_argument('--name',default='wddm')
    cli.add_argument('--seconds',type=float,default=2700)
    args=cli.parse_args()
    here=Path(__file__).resolve().parent
    dll=c.WinDLL('pdh.dll')
    q=c.c_void_p()
    check(dll.PdhOpenQueryW(None,0,c.byref(q)))
    counters=[]
    try:
        for name in ('Dedicated Usage','Local Usage','Shared Usage','Total Committed'):
            h=c.c_void_p()
            check(dll.PdhAddEnglishCounterW(q,fr'\GPU Process Memory({args.instance})\{name}',0,c.byref(h)))
            counters.append(h)
        with (here/(Path(args.name).name+'.csv')).open('x',newline='',buffering=1) as f:
            w=csv.writer(f);w.writerow(['epoch','dedicated_B','local_B','shared_B','committed_B'])
            end=time.monotonic()+args.seconds
            while time.monotonic()<end and not (here/'sample.stop').exists():
                check(dll.PdhCollectQueryData(q))
                v=Value();row=[round(time.time(),6)]
                for h in counters:
                    check(dll.PdhGetFormattedCounterValue(h,0x400,None,c.byref(v)))
                    if v.status not in (0,1):raise OSError(v.status)
                    row.append(v.data)
                w.writerow(row)
                time.sleep(.1)
    finally:check(dll.PdhCloseQuery(q))
if __name__=='__main__':main()
