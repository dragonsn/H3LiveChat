"""Start a CPU-only scoring task once a full chain is available."""
from run import *
import concurrent.futures
keys='q16 s16 a16 q24 s24 q20 s20 a20 q14 s14 a14'.split()
tags=[p+k for p in ('','l','i') for k in keys]
def runscore(tag):
    subprocess.run([sys.executable,'-B','-X','utf8',str(D/'score.py'),tag],
        env=dict(os.environ,OPENCV_LOG_LEVEL='ERROR'),check=True)
if __name__=='__main__':
    end=time.time()+1400
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        pending=[]
        for tag in tags:
            while not segment(tag,10).with_suffix('.json').exists():
                if time.time()>end:raise TimeoutError(tag)
                time.sleep(3)
            pending.append(pool.submit(runscore,tag))
        for task in pending:task.result()
