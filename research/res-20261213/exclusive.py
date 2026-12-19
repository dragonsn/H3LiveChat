"""Two measured dialogue changes per shape. Reuse the bench.py maintenance runner."""
import argparse
import csv
import ctypes as ct
import time
import statistics
import bench
import pdh

class Paired:
    def __init__(self, board, pid):
        self.board = board
        self.samples = []
        self.instance = f'pid_{pid}_luid_0x00000000_0x000156D0_phys_0'
        self.dll = ct.WinDLL('pdh.dll')
        self.q = ct.c_void_p()
        self.handles = []
        pdh.check(self.dll.PdhOpenQueryW(None, 0, ct.byref(self.q)))
        for key in ['Dedicated Usage','Local Usage','Shared Usage','Total Committed']:
            h = ct.c_void_p()
            path = fr'\GPU Process Memory({self.instance})\{key}'
            pdh.check(self.dll.PdhAddEnglishCounterW(self.q, path, 0, ct.byref(h)))
            self.handles.append(h)

    def sample(self):
        nv = self.board.sample()
        pdh.check(self.dll.PdhCollectQueryData(self.q))
        row = [nv[0], round(time.time(),6)]
        for h in self.handles:
            v = pdh.Value()
            pdh.check(self.dll.PdhGetFormattedCounterValue(h,0x400,None,ct.byref(v)))
            bench.check(v.status in (0,1), 'Invalid PDH status')
            row.append(v.data)
        bench.check(row[2] > 0, 'No dedicated memory for private PID')
        self.samples.append(row)
        return nv

    def close(self, path):
        pdh.check(self.dll.PdhCloseQuery(self.q))
        with path.open('x', newline='') as f:
            w = csv.writer(f)
            w.writerow(['nvml_epoch','pdh_epoch','dedicated_B','local_B','shared_B','committed_B'])
            w.writerows(self.samples)

original_work = bench.work
original_aggregate = bench.aggregate

def measured(c,board,job,folder,stderr,idx,child):
    paired = Paired(board, child.pid)
    print(folder, child.pid, idx, flush=True)
    try:
        row = original_work(c,paired,job,folder,stderr,idx,child)
    finally:
        paired.close(folder/f"{idx:02d}-{job['role']}.pdh.csv")
    s = paired.samples
    row.update(pid=child.pid,instance=paired.instance,seed=job['wire']['seed'],
               peak_dedicated_MiB=max(v[2] for v in s)/2**20,
               peak_shared_MiB=max(v[4] for v in s)/2**20,
               pdh_gap_ms=max(b[1]-a[1] for a,b in zip(s,s[1:]))*1000,
               pdh_lag_ms=max(v[1]-v[0] for v in s)*1000)
    bench.check(max(row['pdh_gap_ms'],row['max_sample_interval_ms'],row['pdh_lag_ms'])<=200,'Review sample gaps')
    bench.check(row['streamed_blocks']=='0/50', 'Review streaming')
    return row

def grouped(rows):
    result = original_aggregate(rows)
    for summary in result:
        group = [r for r in rows if (r['size'],r['role'])==(summary['size'],summary['role'])]
        values = [r['peak_dedicated_MiB'] for r in group]
        summary['peak_dedicated_max_MiB'] = max(values)
        if len(values) >= 2:
            summary['peak_dedicated_MiB_p50'] = statistics.median(values)
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--arm',choices=['euler4','ancestral3'],required=True)
    parser.add_argument('--boundary',action='store_true',help='Only run the 480x640 Euler 4 tile-boundary control')
    parser.add_argument('--execute-in-maintenance',action='store_true',required=True)
    args=parser.parse_args()
    if args.boundary:
        bench.check(args.arm=='euler4','Euler 4 only for the tile control')
        bench.TARGETS=['480x640']
    elif args.arm=='ancestral3':
        bench.TARGETS=bench.TARGETS[:2]
    spec=bench.plan(args.arm)
    spec['jobs']=[j for i,j in enumerate(spec['jobs']) if i%6<3]
    spec['design']='Per shape: one cold warmup, two changed prompts, synchronized NVML and PID PDH.'
    bench.work=measured
    bench.aggregate=grouped
    bench.execute(spec)
