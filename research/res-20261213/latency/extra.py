"""Additional tests after independent switches. Isolate prefix misses with two archived 320x512 tails."""
import measure as m,hashlib,sys
b=m.b
m.CONFIG.update(skip={'step-cache':'tea','step-cache-thresh':'1.4'},
                tail={'step-cache':'tea','step-cache-thresh':'0.90'},
                extrap={'step-cache':'taylor','step-cache-thresh':'1.4'},
                skfast={**m.CONFIG['k10'],'step-cache':'tea','step-cache-thresh':'1.4'},
                sktail={**m.CONFIG['k10'],'step-cache':'tea','step-cache-thresh':'0.90'},
                l1=m.CONFIG['lazy'],l2=m.CONFIG['lazy'],p1=m.CONFIG['park'],p2=m.CONFIG['park'],dec4={'dec':'int4'},kref={**m.CONFIG['k10'],'ref-cache':'on'},
                stack={**m.CONFIG['k10'],'ref-cache':'on','step-cache':'reuse'},
                stack0={**m.CONFIG['all10'],'ref-cache':'on','step-cache':'reuse'},
                stackv={**m.CONFIG['k10'],'ref-cache':'on','step-cache':'reuse','dec':'int4'},
                rotate={},rotatefp={'enc':'fp16'},rotateno={'encode-cache':'off'},
                fusion={**m.CONFIG['k10'],'step-cache':'reuse'},mix={**m.CONFIG['low'],'step-cache':'reuse'},
                gcheck={**m.CONFIG['low'],'cuda-graph':'on'},gdefault={**m.CONFIG['spark'],'cuda-graph':'on'},
                rflat={'step-cache':'reuse','reuse-schedule':'flat','reuse-blocks':'20'},
                r30={'step-cache':'reuse','reuse-schedule':'flat','reuse-blocks':'30'},
                r40={'step-cache':'reuse','reuse-schedule':'flat','reuse-blocks':'40'},
                bfcheck={'dec':'int8:bf16'},dense={},faster={**m.CONFIG['k10'],'step-cache':'reuse','reuse-schedule':'flat','reuse-blocks':'20'})
for source in ('low','k10','kref','stack0'):
    m.CONFIG['v'+source]={**m.CONFIG[source],'dec':'int4'}
m.CONFIG['vconfirm']=m.CONFIG['vk10']
m.CONFIG['vcheck']=m.CONFIG['vkref']
orig=m.spec_for
work=b.work
anchor=b.ANCHOR
def spec(name,n):
    s=orig(name,n)
    if name.startswith('rotate'):
        s['design']='As base but use two distinct fixed historical 320x512 tails for A and B, replacing both reference and first_frame.'
        for i,j in enumerate(s['jobs']):
            p=anchor if not i else b.OUT/f'run-20261213-083926/320x512/0{i}.tail.png'
            j.update(image=str(p.relative_to(b.ROOT)),image_sha256=hashlib.sha256(p.read_bytes()).hexdigest())
    return s
def run(c,board,j,*args):
    try:
        if 'image' in j:b.ANCHOR=b.ROOT/j['image']
        return work(c,board,j,*args)
    finally:b.ANCHOR=anchor
if __name__=='__main__':
    m.spec_for=spec
    b.work=run
    # A queued study can be reprioritized before it starts by a one-time local plan.
    import json
    plan=m.HERE/'priority.json'
    args=sys.argv[1:]
    if plan.exists():
        cfg=json.loads(plan.read_text('utf8'))
        if args==cfg['queued']:
            import datetime,os
            os.environ['LAT_END']=str(datetime.datetime.fromisoformat(cfg['stop_at']).timestamp())
            args=cfg['actual']
            plan.rename(m.HERE/'priority-used.json')
    print('cases',args,flush=True)
    m.main(args)
