"""Cross-check timeline origins and image data before any automatic stitching."""
from analyze import *
import time
def raw_score(N,wait=False):
 rows=[]; groups={}
 for arm,folder in arms.items():
  anchor=t.avg(t.cache(arm+'_parent',parents[arm])[-12:])
  full=[]
  start=time.time()
  for n in range(1,N+1):
   if wait:
    while not (folder/f'jobs/ref{n}.history.json').exists():
     if (W/'STOP').exists() or time.time()-start>400:raise TimeoutError
     time.sleep(1)
    time.sleep(.2)
   h=m.history(folder,n)
   assert h['status']['status_str']=='success'
   raw=m.clip(folder,h,'raw')
   a=t.cache(arm+'_raw22_'+str(n),raw,22)
   assert len(a)==102
   m.tag(a,anchor)
   rows.append(dict(arm=arm,step=n,**stats(a)))
   full.extend(a)
  groups[arm]=full
  t.write('raw_segments.csv',rows)
 t.write('raw_summary.csv',[dict(arm=k,**summary(v)) for k,v in groups.items()])
def cuts(N):
 # Add the re-rendered tail preceding 119, measured directly on the final encode.
 results=[]
 for arm in arms:
  tr=verify(arm,N)
  start=tr[0]['total']-124
  path=clip(arm,N)
  seq=t.cache(arm+'_final'+str(N),path,119)
  prefix=[t.measure(b) for b in t.frames(path,start,119)]
  allframes=prefix+seq
  anchor=t.avg(t.cache(arm+'_parent',parents[arm])[-12:])
  m.tag(allframes,anchor)
  results.append(dict(arm=arm,origin_frame=start,**summary(allframes)))
 t.write('from_cut.csv',results)
if __name__=='__main__':
 N=int(sys.argv[1])
 if 'cuts' in sys.argv:cuts(N)
 else:raw_score(N,'wait' in sys.argv)
