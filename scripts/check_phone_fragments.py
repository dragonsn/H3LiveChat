"""Read-only packet comparison and offline API test for the net3 remux."""
import argparse
import bisect
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import sys
from time import perf_counter
from types import SimpleNamespace
import av
from fastapi.testclient import TestClient

def moofs(data):
    starts=[]
    pos=0
    while pos<len(data):
        size=int.from_bytes(data[pos:pos+4],'big')
        assert size>=8 and pos+size<=len(data)
        if data[pos+4:pos+8]==b'moof':
            starts.append(pos)
        pos+=size
    return starts

def read(data):
    starts=moofs(data)
    packets=[]
    pieces={}
    with av.open(io.BytesIO(data)) as src:
        v=src.streams.video[0]
        assert (v.width,v.height,v.average_rate)==(320,512,24)
        for p in src.demux():
            if p.dts is None:continue
            packets.append((p.stream.type,p.pts*p.time_base,p.dts*p.time_base,sha256(bytes(p)).digest()))
            if p.stream.type=='video':
                n=bisect.bisect(starts,p.pos)
                pieces.setdefault(n,[]).append((p.pts*p.time_base,p.is_keyframe))
    slices=[dict(idr=group[0][1],frames=len(group),
                 start=round(float(min(t for t,_ in group)),6),
                 end=round(float(max(t for t,_ in group)+1/24),6)) for group in pieces.values()]
    return sorted(packets),slices

def check(src,archive):
    os.environ['H3_SELFTEST']='1'
    sys.path.insert(0,str(src.resolve()))
    from app import media,server
    assert server.ROOT==src.resolve()
    events=list(map(json.loads,(archive/'events.jsonl').read_bytes().splitlines()))
    assert events[-1]['event']=='session_closed'
    clips=[]
    for e in events:
        if e['event']!='segment':continue
        n=e['sequence']
        path=archive/f'{n:04d}.mp4'
        original,_=read(path.read_bytes())
        before=media.fragment_mp4(path)
        start=perf_counter()
        after=media.fragment_mp4(path,True)
        wall_ms=round(1000*(perf_counter()-start),2)
        packets,old=read(before)
        packets2,new=read(after)
        assert original==packets==packets2
        assert all(x['idr'] for x in new)
        assert all(x['end']==y['start'] for x,y in zip(new,new[1:]))
        assert sum(x['frames'] for x in new)==e['frames']
        row=dict(seq=n,packets=len(original),equal_payload_and_pts_dts=True,frames=e['frames'],
                 old_pieces=len(old),old_non_key=sum(not x['idr'] for x in old),
                 new_pieces=len(new),new_non_key=0,before_bytes=len(before),after_bytes=len(after),
                 remux_ms=wall_ms)
        if n==2:row.update(old_video_ranges=old,new_video_ranges=new)
        clips.append(row)
    # Only synthetic state in this process. No lifespan or disk-backed session creation.
    test=Path(__file__).resolve().parents[1]/'qa-records/long-dialogue/net-release'
    assert (test/'state/selftest.json').is_file()
    folder=test/'runtime'/json.loads((test/'browser.json').read_bytes())['sid']
    sid='0a0b0c0d0e0f'
    server.sessions[sid]=SimpleNamespace(directory=folder,sequence=1,closed=False,revision=1,
        events=[dict(event='segment',sequence=1,revision=1)])
    client=TestClient(server.app)
    base=f'/api/sessions/{sid}/segments/1.mp4?revision=1'
    path=folder/'0001.mp4'
    try:
        for suffix,gop in [('',False),('&keyframes=1',True)]:
            r=client.get(base+'&fragmented=1'+suffix)
            assert r.status_code==200 and r.content==media.fragment_mp4(path,gop)
        r=client.get(base,headers={'Range':'bytes=12-39'})
        assert r.status_code==206 and r.content==path.read_bytes()[12:40]
        r=client.get(base.replace('revision=1','revision=0')+'&fragmented=1&keyframes=1')
        assert r.status_code==409
    finally:
        client.close()
        del server.sessions[sid]
    return dict(clips=clips,api=dict(legacy=True,keyframes=True,range=206,obsolete=409))

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for arg in ('src','archive','out'):parser.add_argument(arg,type=Path)
    args=parser.parse_args()
    result=check(args.src,args.archive)
    args.out.write_text(json.dumps(result,indent=2)+'\n','utf8')
    print('PASS',len(result['clips']),'clips',sum(x['packets'] for x in result['clips']),
          'unchanged packets; API',result['api'])
