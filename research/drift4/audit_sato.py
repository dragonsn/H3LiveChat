"""Comfy measurements, excluding cropped / unreliable skin samples. All outputs in sato and quality."""
from valid import *
import math
def process(prefix,start,end):
    score(prefix,start,end)
    source=s/(prefix+'.frames.csv')
    allframes=list(csv.DictReader(source.open())) if source.exists() else []
    def aggregate(label,kind,n,path,count,seconds,skip):
        key=label+'_'+kind
        info=evaluate(key,path)
        rows=list(csv.DictReader((HERE/'quality'/(key+'.csv')).open()))[-count:]
        ref={int(q['f']):q for q in allframes if q['group']==prefix+kind and int(q['n'])==n}
        good=[]
        for i,row in enumerate(rows):
            if int(row['valid']) and float(row['coverage'])>=.99 and float(row['nose_cov'])>=.99 and float(row['rmse'])<3.5:
                extra=ref.get(i,dict(cos1='',cos6=''))
                good.append(dict(row,idx=i,cos1=extra['cos1'],cos6=extra['cos6']))
        def mean(key,subset):return np.mean([float(u[key]) for u in subset if u[key]!='']) if any(u[key]!='' for u in subset) else float('nan')
        last=[u for u in good if u['idx']>=count-24]
        return dict(label=label,kind=kind,n=n,total=count,detected=sum(int(u['valid']) for u in rows),usable=len(good),
            new_valid=sum(u['idx']>=skip for u in good),last_n=len(last),Y=mean('visibleY',good),S=mean('visibleS',good),
            white=mean('pale',good),nose=mean('p99',good),dark=sum(float(u['visibleY'])<160 for u in good),
            joint=sum(float(u['visibleY'])<160 and float(u['p99'])>30 for u in good),
            cos1=mean('cos1',good),cos6=mean('cos6',good),endY=mean('visibleY',last),endS=mean('visibleS',last),
            endWhite=mean('pale',last),endNose=mean('p99',last),seconds=seconds)
    output=[]
    for row in csv.DictReader((s/(prefix+'.seams.csv')).open()):
        label=row['label'];n=int(label[len(prefix):])
        for kind in ('raw','join'):
            output.append(aggregate(label,kind,n,video(label,kind),int(row['raw']),row['seconds'],int(row['drop'])))
    m.write(s/(prefix+'.valid.csv'),output)
    print('Valid rows',prefix,len(output))
if __name__=='__main__':
    process(sys.argv[1],int(sys.argv[2]),int(sys.argv[3]))

