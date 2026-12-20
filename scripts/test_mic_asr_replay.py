"""Replay the local 20261217 corpus through the release voice handler, without rendering."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import struct
import sys
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch
import wave

import numpy as np


def blocks(path):
    with wave.open(str(path), 'rb') as f:
        assert (f.getnchannels(), f.getsampwidth(), f.getframerate()) == (1, 2, 16000)
        while data := f.readframes(1600):
            assert len(data) == 3200
            yield dict(type='websocket.receive', bytes=struct.pack('<I', 1) + data)


async def run(args):
    sys.path.insert(0, str(args.src.resolve()))
    os.environ['H3_MIC_ENABLED'] = '1'
    from fastapi import FastAPI
    from app import voice, native_asr, playout
    app = FastAPI()
    session = SimpleNamespace(closed=False, revision=0, history=[], language='zh', sockets=set(),
                              track=asyncio.create_task, playout=playout.Playout())
    session.playout.version=1
    async def submit(sid, msg):
        return dict(revision=0)
    voice.install(app, lambda sid, activity: session, submit, SimpleNamespace)
    handler = app.routes[-1].endpoint
    await asyncio.to_thread(native_asr.recognize, np.zeros(16000, np.float32))
    start = perf_counter()
    async with app.router.lifespan_context(app):
        print('warmup_ms', round(1000*(perf_counter()-start)), flush=True)
        child = voice.mic.worker
        assert bool(child) == (os.getenv('H3_ASR_MIC', 'qwen3') == 'qwen3')
        transcribe = voice.transcribe
        rows = []
        for group in ('zh','en','l2'):
            meta = {a['id']:a for a in json.loads((args.lab/(group+'.json')).read_text('utf8'))}
            for i, snr in enumerate(('clean','10','5','0','clean','10','5','0','clean','clean')):
                key = f'{group}{6*i+3:02}_{snr}'
                row = dict(id=key, group=group, snr=snr, scene=meta[key]['scene'], hyp='',
                           ref=meta[key]['ref'], status='miss', ms=None, tail_ms=None)
                packets = iter(blocks(args.lab/'raw'/(key+'.wav')))
                done = asyncio.Event()
                class Socket:
                    query_params = {}
                    count = 0
                    opened = False
                    async def accept(self):
                        pass
                    async def receive(self):
                        if not self.opened:
                            self.opened = True
                            return dict(type='websocket.receive', text='{"blocked":false,"epoch":1}')
                        if session.pending:
                            await asyncio.wait_for(done.wait(), 10)
                            return dict(type='websocket.disconnect')
                        self.count += 1
                        return next(packets, dict(type='websocket.disconnect'))
                    async def send_json(self, msg):
                        assert 'error' not in msg, msg
                        if msg.get('phase') == 'capturing':
                            row['status'] = 'unfinished'
                        if msg.get('phase') == 'transcribing':
                            row['tail_ms'] = round(self.count*100-meta[key]['finish']/16)
                        if 'text' in msg or msg.get('ignored'):
                            row.update(hyp=msg.get('text',''), status='ignored' if msg.get('ignored') else 'ok')
                            done.set()
                def track(coro):
                    session.pending = asyncio.create_task(coro)
                    return session.pending
                session.pending = None
                session.track = track
                session.emit = lambda *a, **k: None
                async def timed(x):
                    t = perf_counter()
                    text = await transcribe(x)
                    row['ms'] = round((perf_counter()-t)*1000, 2)
                    assert voice.mic.worker is child
                    return text
                with patch.object(voice, 'transcribe', timed):
                    await handler(Socket(), 'trial')
                print(key,row['status'],row['ms'],row['hyp'],flush=True)
                rows.append(row)
        args.out.write_text(json.dumps(rows,ensure_ascii=False,indent=2), encoding='utf8')


def score(args):
    # Use the original bench normalization environment, only after inference.
    sys.path.insert(0, str(args.lab.resolve()))
    from score import tokens, Levenshtein
    import csv
    rows = json.loads(args.out.read_text('utf8'))
    for r in rows:
        ref, hyp = [tokens(r[k],r['group']=='zh') for k in ('ref','hyp')]
        r.update(errors=Levenshtein.distance(ref,hyp),units=len(ref))
    with args.out.with_suffix('.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w = csv.DictWriter(f,fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    for group in ('zh','en','l2',None):
        for category in ('clean','noise','all'):
            a = [r for r in rows if (not group or r['group']==group) and
                 (category=='all' or (r['snr']=='clean')==(category=='clean'))]
            e, n = [sum(r[k] for r in a) for k in ('errors','units')]
            ok = [r for r in a if r['ms'] is not None]
            dt = [r['ms'] for r in ok]
            print(group,category,len(a),f'{e}/{n} {e/n:.2%}' if group else '',
                  'decodes',len(ok),'ms',np.round(np.percentile(dt,[50,95]),1),
                  'tail+decode',np.round(np.percentile([r['tail_ms']+r['ms'] for r in ok],[50,95]),1),
                  'max',max(dt))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--src',type=Path,default=Path('releases/latent-20261214-live'))
    p.add_argument('--lab',type=Path,default=Path('C:/H3lab_asr'))
    p.add_argument('--score',action='store_true')
    p.add_argument('out',type=Path)
    args = p.parse_args()
    if args.score:
        score(args)
    else:
        asyncio.run(run(args))
