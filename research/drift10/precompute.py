from analyze import *
import time
t0=time.time()
for n in range(1,7):
 a='I2'
 p=clip(a,n)
 start=119 if n==1 else t.length(clip(a,n-1))
 t.cache(a+'_net'+str(n),p,start)
t.cache('I2_final6',clip('I2',6),119)
for n in range(1,7):
 while not (W/f'jobs/ref{n}.history.json').exists():
  if (W/'STOP').exists() or time.time()-t0>540:sys.exit()
  time.sleep(1)
 time.sleep(.25)
 score(n)

