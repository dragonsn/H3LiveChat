"""Verify published media and the exact submitted request/tail contract."""
from pathlib import Path
import sys, json, csv, hashlib
import av
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'docs/stutter-buffer'

def verify(run):
    folder=ROOT/'qa-records/stutter'/run
    b=json.loads((folder/'browser.json').read_bytes())
    build=b['build'].split('-')[-1]
    if build.startswith('flow'):
        data=json.loads((OUT.parent/'stutter-flow'/(build+'-files.json')).read_bytes())
        manifest={r['name']:r['candidate'] for r in data['files']}
    elif build.startswith('continuous'):
        data=json.loads((OUT.parent/'continuity-4090/files.json').read_bytes())
        manifest={name:pair[1] for name,pair in data.items()}
    else:
        index='motion2-files.json' if build=='motion2' else 'files.json'
        data=json.loads((OUT/index).read_bytes())
        manifest={name:d['before' if build=='idle2' else 'candidate'] for name,d in data.items()}
    if run!='trial':
        for name,digest in manifest.items():
            assert hashlib.sha256((folder/name).read_bytes()).hexdigest()==digest, name
    assert b['prefetch']
    assert not any(m.get('name')=='backend_failure' for m in b['marks'])
    records=[]
    idle_dir=folder/'runtime/h3idle/archived-cast'
    spoken=folder/'runtime'/b['sid']
    seeds=set()
    for m in b['marks']:
        if m['name']!='clip_start':continue
        key=m.get('id');seq=m.get('sequence')
        if not (seq or key):continue
        if seq:
            path=spoken/f'{seq:04d}.mp4'
            src=path.with_suffix('.attempt0.h3')
            body=json.loads(Path(str(src)+'.request.json').read_bytes())
            submitted=json.loads(Path(str(src)+'.submitted.json').read_bytes())
        else:
            path=idle_dir/(key+'.mp4')
            body=json.loads(path.with_suffix('.request.json').read_bytes())
            submitted=json.loads(path.with_suffix('.raw.submitted.json').read_bytes())
            assert body['seed'] not in seeds
            seeds.add(body['seed'])
        with av.open(str(path)) as container:
            v=container.streams.video[0]
            n=sum(1 for _ in container.decode(video=0))
            info=dict(clip=seq or key,width=v.width,height=v.height,fps=float(v.average_rate),frames=n,
                audio=len(container.streams.audio),steps=body['steps'],seed=body['seed'],sampler=body['sampler'],
                latent=submitted['tail_header'],prefix=submitted['prefix_steps'],skip=submitted['skip_frames'],
                native=submitted['frames'],published=submitted['publish_frames'],parent_sha256=submitted['parent_sha256'])
        assert info['sampler']=='euler_ancestral' and info['width']==320 and info['height']==512
        assert n==submitted['publish_frames'] and info['latent']=='7'
        assert (info['prefix'],info['skip'])==(7,22) or not info['parent_sha256']
        if not seq:
            assert (info['fps'],info['steps'],info['audio'])==(16,4,0)
            if build.startswith(('continuous','flow')):
                assert (info['native'],n) in [(90,68),(107,85),(107,79)]
            else:assert (info['native'],n)==(107,79)
        else:assert (n,info['fps'],info['steps'],info['audio']) in [(100,24,3,1),(119,24,4,1),(124,24,4,1)]
        records.append(info)
    assert len([r for r in records if r['audio']])==len([m for m in b['marks'] if m['name']=='input_submit'])
    with (OUT/(run+'-quality.csv')).open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=records[0].keys());w.writeheader();w.writerows(records)
    print(run,len(records),'clips checked,',len(seeds),'distinct silent seeds')
for name in sys.argv[1:]:verify(name)
