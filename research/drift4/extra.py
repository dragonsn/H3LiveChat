"""Sensitivity to seed, usable duration, parent and engine."""
from lab import *
seeds=[40,41,42,44,45,46,47]
def more():
    # 119 net output frames for both 2 and 7 with nominal prefix removal.
    chain('net7',7,frames=141)
    for s in seeds:
        for k in (2,7):
            chain(f's{s}p{k}',k,end=7,seed=s)
        time.sleep(4)
def other():
    with engine():
        chain('check7',7,lab,end=7)
        assert np.array_equal(grid((HERE/'check7/7.tail.safetensors').read_bytes())[:,-7:],grid((HERE/'p7/7.tail.safetensors').read_bytes()))
        for s in seeds:chain(f's{s}p4',4,lab,end=7,seed=s)
def first():
    chain('early7',7,start=2,end=10)
def summaries():
    import score,csv
    groups=['p2','p4','p7','p12','p17','light','nobloom','neutral','full','cross','check7','net7','early7']+[f's{s}p{k}' for s in seeds for k in [2,4,7]]
    rows=[]
    for name in groups:
        path=HERE/name
        if not path.exists():continue
        summary=path/'summary.csv'
        if not summary.exists() or len(list(csv.DictReader(summary.open())))!=4*len(list(path.glob('*.json'))):score.run(name)
        if not summary.exists():continue
        for t in csv.DictReader(summary.open()):
            info=read(path/(t['n']+'.json'))
            rows.append(dict(**t,k=info['k'],seed=info['seed'],server=info['server'].split(':')[-1],dit=round(info['job']['tela']['dit_ms']/1000,4),cached=info['job']['tela']['cache_hit'],id=info['job']['id']))
    score.m.write(HERE/'summary.csv',rows)
if __name__=='__main__':
    for act in sys.argv[1:]:{'--live':more,'--lab':other,'--first':first,'score':summaries}[act]()

