"""Incremental CPU scoring while render receipts arrive. No generation."""
from tables import *
until=time.monotonic()+1450
for arm in ['same','ref','direct']:
    for n in range(1,11):
        while done(arm)<n:
            if time.monotonic()>until or (W/'STOP').exists():sys.exit(0)
            time.sleep(3)
        proc(arm,n)
        if n==10:cache(arm+'_final',video(arm+'10','join'))
        if done(arm)==n:main()
