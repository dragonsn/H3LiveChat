"""Offline branch, transport, cut, and bypass regressions against the installed release."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
LIVE = Path(os.environ.get('H3_TEST_RELEASE', ROOT/'releases/latent-20261214-live')).resolve()
sys.path.insert(0, str(LIVE))
from app import handoff

TAIL = Path(os.environ.get('H3_TEST_ANCHOR_TAIL', ROOT/'qa-records/anchor-toggle/fixture.tail.safetensors'))


def session(enabled=False):
    return SimpleNamespace(anchor=dict(enabled=enabled,strength=.25),anchor_refs={})


def child(path=TAIL):
    return dict(_handoff='latent',_context=str(path),size='320x512',frames=141,_publish_frames=119,
                _digest=hashlib.sha256(TAIL.read_bytes()).hexdigest(),audio='generate')


def canvas(req):
    wire = req.copy()
    handoff.prepare(wire)
    assert '_anchor' not in wire
    raw = base64.b64decode(wire['canvas'].split(',',1)[1])
    n = int.from_bytes(raw[:8],'little')
    return raw,json.loads(raw[8:8+n])['__metadata__'],np.frombuffer(raw,'<f4',offset=8+n).reshape(24,42,32,20)


class Anchor(unittest.TestCase):
    def test_off_bytes(self):
        req = child()
        handoff.plan_anchor(session(),req)
        self.assertNotIn('_anchor',req)
        raw,meta,_ = canvas(req)
        self.assertEqual(raw,handoff.canvas(TAIL.read_bytes(),'320x512',141,speech=True))
        self.assertEqual(meta,{'h3_live_prefix_v1':'7','h3_live_quiet_v1':'22'})
        self.assertEqual(hashlib.sha256(TAIL.read_bytes()).hexdigest(),'6f132250f95e44b3308a2a4518593e1ec0f33f39b3b0c4fcee39f6291fab0e68')

    def test_parent_fork_cut_and_isolation(self):
        a,b = session(True),session(True)
        first = child()
        handoff.plan_anchor(a,first)
        self.assertIsNone(first['_anchor']['reference'])
        self.assertNotIn('h3_anchor_v1',canvas(first)[1])
        ref = [[i*.001,.9] for i in range(24)]
        tail = LIVE/'runtime/unit-test/first.tail.png'
        handoff.remember_anchor(a,first,tail,dict(anchor_reference=ref))
        parent = handoff.context_path(tail,'latent')
        for other in (b,session()):
            req=child(parent)
            handoff.plan_anchor(other,req)
            self.assertIsNone(req.get('_anchor',{}).get('reference'))
        idle=child(parent)
        handoff.plan_anchor(a,idle,idle=True)
        self.assertEqual(idle['_anchor']['reference'],ref)
        a.anchor['enabled']=False
        next_tail=tail.with_name('second.tail.png')
        disabled=child(parent)
        handoff.plan_anchor(a,disabled)
        self.assertNotIn('_anchor',disabled)
        handoff.remember_anchor(a,disabled,next_tail)
        a.anchor.update(enabled=True,strength=.51)
        for path in (parent,handoff.context_path(next_tail,'latent')):
            req=child(path)
            handoff.plan_anchor(a,req)
            self.assertEqual(req['_anchor'],dict(strength=.51,reference=ref))
        cut=dict(_handoff='latent')
        handoff.plan_anchor(a,cut)
        self.assertIsNone(cut['_anchor']['reference'])
        handoff.prepare(cut)
        self.assertEqual(cut,{})

    def test_metadata_only(self):
        s=session(True)
        s.anchor_refs[str(TAIL)]=[[i*.001,.9] for i in range(24)]
        req=child()
        handoff.plan_anchor(s,req)
        raw,meta,grid=canvas(req)
        self.assertEqual(json.loads(meta['h3_anchor_v1']),req['_anchor'])
        self.assertNotIn('reference',handoff.request_log(req)['_anchor'])
        np.testing.assert_array_equal(grid,canvas(child())[2])
        with self.assertRaises(ValueError):
            handoff.anchor_reference(TAIL.read_bytes())


if __name__=='__main__':
    unittest.main()
