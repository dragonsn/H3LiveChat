from score import *
def verify():
    checks=[]
    for n in range(1,12):
        p=request(n)
        assert p['prompt']==request(1)['prompt']==read(live(n,'.raw.submitted.json'))['prompt']
        checks.append(dict(n=n,token=K[n],prompt=hashlib.sha256(p['prompt'].encode()).hexdigest(),video=sha(live(n,'.raw.mp4')),latent=sha(tail(n))))
    m.write(HERE/'lineage.csv',checks)
    pairs=[('full',6,live(6,'.raw.mp4'),tail(6)),('cross',7,live(7,'.raw.mp4'),tail(7))]
    if (HERE/'check7/7.json').exists():pairs.append(('check7',7,HERE/'p7/7.raw.mp4',HERE/'p7/7.tail.safetensors'))
    for n in range(7,11):pairs.append(('p2',n,live(n,'.raw.mp4'),tail(n)))
    for group in ('nobloom','light','neutral'):pairs.append((group,7,W/group/'7.raw.mp4',W/group/'7.tail.safetensors'))
    rows=[]
    for group,n,v,t in pairs:
        a=HERE/group/f'{n}.raw.mp4'
        b=HERE/group/f'{n}.tail.safetensors'
        assert np.array_equal(grid(b.read_bytes())[:,-7:],grid(t.read_bytes()))
        err=[mae(x,y) for x,y in zip(readframes(a),readframes(v),strict=True)]
        rows.append(dict(group=group,n=n,id=read(HERE/group/f'{n}.json')['job']['id'],raw_equal=sha(a)==sha(v),tail7_equal=True,mae=np.mean(err),worst=max(err),sha=sha(a),reference=sha(v)))
    m.write(HERE/'matches.csv',rows)
    jobs=[]
    for path in HERE.glob('*/*.json'):
        if not path.stem.isdigit():continue
        r=read(path)
        g=r['name'];n=r['n'];k=r['k']
        assert r['health']['jobs_in_progress']==r['health']['jobs_queued']==r['live']['jobs_in_progress']==r['live']['jobs_queued']==0
        assert sha(path.parent/f'{n}.raw.mp4')==r['raw']
        dest=path.parent/f'{n}.tail.safetensors'
        assert sha(dest)==r['out']
        t=2+5*((r['frames']-5)//17)
        parent=Path(r['parent_path'])
        assert r['parent']==sha(parent)
        if n==7 and g!='early7':assert np.array_equal(grid(parent.read_bytes())[:,-7:],grid(tail(6).read_bytes()))
        if g not in ('nobloom','neutral','light'):assert r['request']['prompt']==request(1)['prompt']
        if n>7 or (g=='early7' and n>2):assert parent==path.parent/f'{n-1}.tail.safetensors'
        x=canvas(grid(parent.read_bytes()),k,t)
        assert r['canvas']==hashlib.sha256(x).hexdigest()
        assert not grid(x)[:,k:].any()
        z=grid(dest.read_bytes())
        if z.shape[1]==t:assert np.array_equal(z[:,:k],grid(x)[:,:k])
        jobs.append(dict(group=g,n=n,k=k,seed=r['seed'],frames=r['frames'],port=r['server'].split(':')[-1],id=r['job']['id'],seconds=r['seconds'],cache=r['job']['tela']['cache_hit'],parent=sha(parent),raw=r['raw'],tail=r['out'],prefix_verified=z.shape[1]==t))
    m.write(HERE/'jobs.csv',jobs)
    print('verified',len(jobs))
if __name__=='__main__':verify()

