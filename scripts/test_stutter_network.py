"""No live requests, no user state. Point --src at a prepared selftest or the release."""
import argparse
import asyncio
import hashlib
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import av
from jsonschema import ValidationError

ROOT=Path(__file__).resolve().parents[1]
ap=argparse.ArgumentParser()
ap.add_argument('--src',type=Path,default=ROOT/'releases/latent-20261214-live')
ap.add_argument('--fixture',default='net-base')
args=ap.parse_args()
sys.path.insert(0,str(args.src.resolve()))
from app import conversation, dialogue, media, pipeline, server
from app.profiling import Trace


def plan(reply,seconds=20,**changes):
    shot=dict(reply=reply,action_mode='keep',action_name='',action='',camera='',
              reset=False,changes=[],conflicts_active=False)
    return json.dumps(dict(requested_seconds=seconds,shots=[shot|changes]))


class Plan(unittest.IsolatedAsyncioTestCase):
    def test_duration(self):
        for text,n in [('讲二十秒',4),('40 秒',8),('两分钟',24),('十秒',2)]:
            self.assertEqual(dialogue.timing_hint(text)['total_windows'],n)
        self.assertIsNone(dialogue.timing_hint('你好'))
        self.assertIsNone(dialogue.timing_hint('100000秒'))

    def test_schema_does_not_leak_across_calls(self):
        initial=json.dumps(conversation.SCHEMA)
        for size in (20,40):
            schema=conversation.timed_schema(dialogue.timing_hint(f'{size}秒'))
            slots=schema['properties']['shots']['items']['properties']['reply']['anyOf'][0]
            self.assertEqual(len(slots['required']),size//5)
        self.assertEqual(initial,json.dumps(conversation.SCHEMA))

    def test_order_and_single_action(self):
        lines=['一颗星星躲在云朵背后静静看着远方。','它举起手来轻轻敲了敲小伙伴的窗。']
        parts=conversation.decode(plan(dict(s02=lines[1],s01=lines[0]),10,
                                  action_mode='once',action='Wave once.'),{})
        self.assertEqual([p['text'] for p in parts],lines)
        self.assertTrue(parts[0]['shot']['action'])
        self.assertFalse(parts[1]['shot']['action'])
        with self.assertRaises(ValueError):conversation.decode(plan(dict(s02='失序')),{})

    def test_single_final_pause(self):
        line='小星星说，谢谢你们，我以后再也不贪玩走远啦。'
        self.assertEqual(dialogue.split(line),[line])
        self.assertEqual(dialogue.split(''),[''])

    def test_preserve_timed_closing_clause(self):
        lines=['第二天清晨，小星星早早醒来了。']*7+['它笑着飞回家，心里暖暖的。']
        self.assertEqual([p['text'] for p in conversation.decode(plan(lines,40),{})],lines)

    def test_subframe_rounding_does_not_add_five_seconds(self):
        lines=['终于，小瓢虫找到了自己的叶子屋，开心地转圈。',
               '小星星也笑了，它知道，帮助别人就是最好的冒险。']
        self.assertEqual([p['text'] for p in conversation.decode(plan(lines,10),{})],lines)

    def test_no_truncation(self):
        text='它走了好久好久，终于又看到了自己的家。'*15
        parts=conversation.decode(plan(text,10),{})
        self.assertEqual(''.join(p['text'] for p in parts),text)
        self.assertTrue(all(len(p['text'])<=30 for p in parts))
        with self.assertRaises(ValueError):conversation.decode(plan(['不能写入<d>','后文']),{})

    def test_overlong_slot_is_repartitioned_without_rewrite(self):
        long='草地上有只小萤火虫正发愁，说自己的灯芯被风吹灭了，找不到回家的路。'
        for reply in ([long,'它看见灯光了。'],dict(s01=long,s02='它看见灯光了。')):
            parts=conversation.decode(plan(reply,10),{})
            self.assertEqual(''.join(p['text'] for p in parts),long+'它看见灯光了。')
            self.assertTrue(all(0<len(p['text'])<=30 for p in parts))
        with self.assertRaises(ValidationError):conversation.decode(plan([long]*50),{})
        with self.assertRaises(ValidationError):conversation.decode(plan([long,{}]),{})

    def test_only_spaced_short_continuations(self):
        lines=['它躲在云朵后面，害怕得直发抖。']*8
        parts=conversation.decode(plan(lines,40),{})
        self.assertEqual(len(parts),8)
        parts[1]['shot']['camera']='Pan left.'
        parts[2]['shot']['changed']=True
        compact=sorted(dialogue.compact_windows(parts))
        self.assertEqual(compact,[3,6])
        self.assertFalse(dialogue.compact_windows(parts[:3]))

    def test_silence_and_multi_shot(self):
        one=json.loads(plan(['停下。'],action_mode='silence'))
        first=conversation.decode(json.dumps(one),{})
        self.assertEqual(first[0]['text'],'')
        two=json.loads(plan('看一看天空。',action_mode='once',action='Look up.'))
        two['shots']+=json.loads(plan(['草地上开出了好多漂亮的小花。'],camera='Pan down.'))['shots']
        shots=conversation.decode(json.dumps(two),{})
        self.assertEqual([p['shot']['camera'] for p in shots],['','Pan down.'])

    async def test_one_valid_plan_even_if_over_budget(self):
        s=SimpleNamespace(cid='einstein',revision=2,closed=False,prompt='',history_version=1,history=[])
        text='请跟着我从桥上走过，去看那一片星光。'*6
        decision=dict(switch_language=False,target='zh',ui_language='zh',pinned=False,switch_only=False)
        role=dict(target='keep',use_default_language=False)
        call=AsyncMock(return_value=(json.dumps(dict(json.loads(plan(text,10)), language=decision,role=role)),{}))
        with patch.object(conversation.director,'load',return_value=dict(version=1,fields={})), \
             patch.object(conversation,'call',call):
            r=await conversation.prepare(s,'讲十秒的故事','test',Trace())
        call.assert_awaited_once()
        self.assertEqual(r['text'],text)
        self.assertGreater(len(r['parts']),2)
        self.assertEqual(r['timing']['model_calls'],1)

    async def test_full_answer_and_cancel(self):
        s=SimpleNamespace(closed=False,revision=1,pipeline_error=None,
                          pipeline_outstanding={1,2},pipeline_signal=asyncio.Event())
        self.assertTrue(await asyncio.wait_for(pipeline.reserve(s,1,4),.2))
        task=asyncio.create_task(pipeline.reserve(s,1))
        await asyncio.sleep(.02)
        self.assertFalse(task.done())
        s.revision=2
        s.pipeline_signal.set()
        self.assertFalse(await task)
        self.assertFalse(await pipeline.reserve(s,1,4))

    def test_same_encoded_packets_and_presentation_timestamps(self):
        folder=ROOT/'qa-records/long-dialogue'/args.fixture
        self.assertTrue((folder/'state/selftest.json').exists())
        sid=json.loads((folder/'browser.json').read_bytes())['sid']
        def signature(src):
            with av.open(src) as container:
                return sorted((p.stream.type,p.pts*p.time_base,p.dts*p.time_base,
                               hashlib.sha256(bytes(p)).digest())
                              for p in container.demux() if p.dts is not None)
        files=list((folder/'runtime'/sid).glob('[0-9][0-9][0-9][0-9].mp4'))
        self.assertGreater(len(files),1)
        for path in files:
            fragments=media.fragment_mp4(path)
            self.assertGreater(fragments.count(b'moof'),1)
            self.assertEqual(signature(path),signature(io.BytesIO(fragments)),path.name)
        print(f'Checked H.264/AAC packets and PTS/DTS on {len(files)} clips')


if __name__=='__main__':
    unittest.main(argv=[sys.argv[0]],verbosity=2)
