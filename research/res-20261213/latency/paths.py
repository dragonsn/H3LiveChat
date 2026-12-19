"""Organize successful cuLaunchKernel callbacks in order. Use sampler launches for boundaries."""
from pathlib import Path
from collections import Counter
import gzip,json,csv,re
D=Path(__file__).resolve().parent/'cupti'
src=D/'check-3/launch.tsv'
plan=json.loads((D/'check-3/plan.json').read_text('utf8'))
groups=[];last=-99999
with src.open() as f:
    for lineno,line in enumerate(f,1):
        if line.count('\t')!=2:continue
        i,code,s=line.rstrip().split('\t');i=int(i)
        assert code=='0'
        kind=next((k for k in ['attend_dense','exact_sparse_fp8_kernel','exact_dense_fp8_kernel','select_keys','step_linear_kernel'] if k in s),None)
        if kind is None:continue
        if i-last>1000:groups.append([])
        groups[-1].append((i,lineno,kind))
        last=i
print('groups',len(groups))
with (D/'paths.tsv').open('w') as f:
    print('case','lines','attend_dense','exact_sparse','exact_dense','select_keys','step_linear','per_step_after_2_initial_dense',sep='\t',file=f)
    for j,g in zip(plan['jobs'],groups):
        ctr=Counter(x[2] for x in g)
        seq=[[]]
        for _,_,k in g:
            if k=='step_linear_kernel':seq.append([])
            if k=='attend_dense':seq[-1].append('D')
            if k=='exact_sparse_fp8_kernel':seq[-1].append('S')
        assert seq[0][:2]==['D','D']
        seq[0]=seq[0][2:]
        import itertools
        label='/'.join(''.join(k+str(len(list(v))) for k,v in itertools.groupby(step)) for step in seq)
        line=[j['role'],str(g[0][1])+'-'+str(g[-1][1]),*(ctr[x] for x in ('attend_dense','exact_sparse_fp8_kernel','exact_dense_fp8_kernel','select_keys','step_linear_kernel')),label]
        print(*line,sep='\t',file=f);print(*line)
