"""Incremental CPU analysis of completed local ComfyUI jobs. No model calls."""
from audit_sato import *
from colour import run as colour
import shutil,datetime
def stage(prefix,n):
    folder=s/'parts'
    folder.mkdir(exist_ok=True)
    names=['summary','seams','frames','valid','colour']
    def path(i,name):return folder/f'{prefix}{i}.{name}.csv'
    if not path(n,'valid').exists():
        process(prefix,n,n)
        colour(prefix,n,n)
        for name in names:
            p=s/f'{prefix}.{name}.csv'
            if p.exists():shutil.copyfile(p,path(n,name))
    for name in names:
        data=[]
        for i in range(2,n+1):
            if path(i,name).exists():data+=list(csv.DictReader(path(i,name).open()))
        if data:m.write(s/f'{prefix}.{name}.csv',data)
if __name__=='__main__':
    cap=datetime.datetime.fromisoformat(sys.argv[1])
    while datetime.datetime.now()<cap:
        for prefix in ['v','ref']:
            for n in range(2,10):
                if (s/'parts'/f'{prefix}{n}.valid.csv').exists():continue
                p=s/f'{prefix}{n}.history.json'
                if not p.exists():break
                time.sleep(.2)
                if read(p)['status']['status_str']=='success':stage(prefix,n)
        if (s/'parts/ref9.valid.csv').exists():break
        time.sleep(3)

