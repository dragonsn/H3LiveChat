"""Read-only media and receipt checks, or --record for the original delivery."""
from pathlib import Path
from fractions import Fraction
import json, av, csv, zipfile, hashlib, sys
D=Path(__file__).resolve().parent
def read(p):
    with (D/p).open() as f:return list(csv.DictReader(f))
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
s=read('summary.csv')
jobs=read('segments.csv')
assert len(s)==33 and len(jobs)==132
assert len(set(r['job'] for r in jobs))==132
videos={}
with zipfile.ZipFile(D/'evidence.zip') as z:
    assert z.testzip() is None
    anchor=hashlib.sha256(z.read('anchor/6.tail')).hexdigest()
    prompt=json.loads(z.read('anchor/6.json'))['payload']['prompt']
    for r in jobs:
        tag,j=r['tag'],int(r['segment'])
        job=json.loads(z.read(f'{tag}/{j}.json'))
        assert job['job']['status']=='completed' and r['job']==job['job']['id']
        parent=anchor if j==7 else json.loads(z.read(f'{tag}/{j-1}.json'))['tail']
        assert parent==job['parent']==r['parent']==job['payload']['_digest']
        assert job['payload']['prompt']==prompt and job['payload']['seed']==43
        assert r['tail']==job['tail']==json.loads(z.read(f'{tag[-3:]}/{j}.json'))['tail']
        if tag[-3]=='s':assert r['tail']==json.loads(z.read(f'q{tag[-2:]}/{j}.json'))['tail']
        assert len(z.read(f'{tag}/frames.csv').splitlines())==1+4*int(r['frames'])
    specs={r['tag']:(Fraction(json.loads(z.read(r['tag']+'/7.json'))['fps']),int(r['total'])) for r in s+read('exact.csv')}
panels={'compare':'q24 q20 q16 s16 iq16 is16','fps':'q24 q20 q16 q14','switch16':'lq16 ls16 iq16 is16',
        'active16':'lq16 la16 iq16 ia16','exact':'q20 x21 q16 x17'}
for key in [*specs,*panels]:
    single=key in specs
    path=D/('video' if single else '')/(key+'.mp4')
    keys=[key] if single else panels[key].split()
    expected=sorted({j/specs[k][0] for k in keys for j in range(specs[k][1])})
    duration=max(specs[k][1]/specs[k][0] for k in keys)
    with av.open(str(path)) as src:
        stream=src.streams.video[0]
        assert not src.streams.audio and stream.codec_context.name=='h264'
        assert abs(stream.duration*stream.time_base-duration)<.001
        actual=[v.pts*v.time_base for v in src.decode(stream)]
        assert actual==expected and len(actual)==stream.frames,(key,len(actual))
        if single:
            assert stream.average_rate==specs[key][0] and (stream.width,stream.height)==(320,512)
        videos[str(path.relative_to(D).as_posix())]=dict(sha256=sha(path),bytes=path.stat().st_size,
                        frames=len(actual),duration=float(duration),size=[stream.width,stream.height])
checks=dict(groups=len(s),jobs=len(jobs),i6=anchor,prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
            valid=sum(int(r['detected']) for r in s),tested=sum(int(r['total']) for r in s),
            dark=sum(int(r['dark']) for r in s),videos=len(videos),total_bytes=sum(v['bytes'] for v in videos.values()),
            evidence_sha256=sha(D/'evidence.zip'),files=videos)
if '--record' in sys.argv:
    (D/'checks.json').write_text(json.dumps(checks,indent=2),'utf8')
else:assert checks==json.loads((D/'checks.json').read_bytes())
print({k:v for k,v in checks.items() if k!='files'})
