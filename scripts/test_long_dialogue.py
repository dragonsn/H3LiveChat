"""Regression tests for the deployed director. No GPU, network or live state."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'releases/latent-20261214-live'))
from app import conversation, dialogue


def plan(text, **options):
    shot = dict(vocal='speech', reply=text, action_mode='keep', action_name='', action='', camera='',
                reset=False, changes=[], conflicts_active=False)
    return json.dumps(dict(requested_seconds=20,shots=[shot | options]))


class Dialogue(unittest.TestCase):
    def test_short(self):
        self.assertEqual(dialogue.split('嗯，我在呢。'), ['嗯，我在呢。'])

    def test_lossless(self):
        for text in ('沿着月光翻过山坡，终于看见了远处的小伙伴。'*9,
                     '没有标点也不能漏字'*16, '今天我们来聊聊 Playwright 和 JSON 的使用。'*4):
            lines=dialogue.split(text)
            self.assertGreater(len(lines),3)
            self.assertEqual(''.join(lines),text)
            self.assertTrue(all(len(x)<=30 and dialogue.estimate(x)<=dialogue.LIMIT for x in lines))
            self.assertFalse(any(x[0] in dialogue.PAUSE+dialogue.STOP for x in lines))

    def test_only_first_executes_edits(self):
        raw=plan('沿着月光翻过山坡，终于看见了远处的小伙伴。'*6,
                 action_mode='once',action='Wave once.',camera='Dolly back.',
                 changes=[dict(field='outfit',value='Blue coat.')])
        head,*tail=conversation.decode(raw, {})
        self.assertTrue(head['shot']['action'])
        self.assertTrue(tail)
        for part in tail:
            s=part['shot']
            self.assertEqual(s['fields'],head['shot']['fields'])
            self.assertFalse(s['action'] or s['camera'] or s['changed'] or s['edits'] or s['reset'])

    def test_timing_edit_keeps_action(self):
        raw=plan('长故事', action_mode='ongoing',action='Sway gently.')
        new=plan('小星星迷路了，萤火虫帮它找到了回家的路。'*5)
        parts=conversation.decode(conversation.retime(raw,new), {})
        self.assertGreater(len(parts),3)
        self.assertTrue(all(p['shot']['fields']['active_action']=='Sway gently.' for p in parts))

    def test_silence(self):
        part,=conversation.decode(plan('不应念出',action_mode='silence'),{})
        self.assertEqual(part['text'],'')

    def test_invalid_tags(self):
        for t in ('测试||分窗','<d>对白','你'*19+'||续'):
            with self.assertRaises(ValueError):
                dialogue.split(t)


if __name__=='__main__':
    unittest.main()
