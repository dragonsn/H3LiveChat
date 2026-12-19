"""Offline checks only. No listener, port, launch, NVML or real request."""
import csv, json, tempfile, unittest
from pathlib import Path
from unittest.mock import Mock,patch
import bench as b

class Tests(unittest.TestCase):
    def test_plan(self):
        for arm in ('euler4','ancestral4','ancestral3'):
            spec=b.plan(arm)
            self.assertEqual(spec['args'][3],'127.0.0.1:18767')
            for size in b.TARGETS:
                group=[j for j in spec['jobs'] if j['wire']['size']==size]
                self.assertEqual([j['role'] for j in group],['cold']+['change']*3+['repeat']*2)
                self.assertEqual(len({j['wire']['prompt'] for j in group}),4)
                self.assertEqual(group[-1]['wire'],group[-3]['wire'])
    def test_block(self):
        with patch.object(b.subprocess,'check_output',return_value=b'"tela.exe","1234"'),patch.object(b.socket,'socket') as sock,patch.object(b.subprocess,'Popen') as proc:
            with self.assertRaisesRegex(RuntimeError,'Existing Tela'):b.execute(b.plan('euler4'))
            sock.assert_not_called()
            proc.assert_not_called()
    def test_parse(self):
        log=(b.ROOT/'runtime/tela.stderr.log').read_text(encoding='utf8',errors='replace').splitlines()
        with (b.OUT/'mem_runtime.csv').open(encoding='utf-8-sig') as f:
            records={row['perf_line']:row for row in csv.DictReader(f)}
        with (b.OUT/'history.csv').open(encoding='utf-8-sig') as f:
            rows=list(csv.DictReader(f))
        for v in rows:
            parsed=b.markers('\n'.join(log[int(v['log_begin'])-1:int(v['log_perf'])]))
            self.assertEqual(parsed['text'],v['text'])
            expected=records[v['log_perf']]['text_mode']
            self.assertEqual(parsed['text'],'prefix' if expected=='KV' else expected)
            self.assertEqual(parsed['text_evictions'],'0')
        self.assertEqual(len(rows),258)
        with self.assertRaises(RuntimeError):b.markers('no perf')
    def test_offline_job(self):
        src=b.ANCHOR.with_name('0007.attempt0.h3.mp4')
        ref=json.loads(src.with_name('0007.quality.json').read_text(encoding='utf8'))[0]['render']
        lines=(b.ROOT/'runtime/tela.stderr.log').read_text(encoding='utf8',errors='replace').splitlines()
        with (b.OUT/'history.csv').open(encoding='utf-8-sig') as f:
            v=next(row for row in csv.DictReader(f) if row['render']==str(ref['health_after']['renders']))
        with tempfile.TemporaryDirectory(dir=b.OUT) as tmp:
            path=Path(tmp);log=path/'fake.log';log.touch()
            state=[False]
            def post(endpoint,json):
                self.assertEqual(endpoint,'/v1/videos')
                self.assertEqual(json['refs'][0],json['first_frame'])
                state[0]=True
                log.write_text('\n'.join(lines[int(v['log_begin'])-1:int(v['log_perf'])]),encoding='utf8')
                return Mock(json=lambda:dict(status='queued',id=ref['job']['id']))
            def get(endpoint):
                if endpoint=='/health':return Mock(json=lambda:ref['health_after' if state[0] else 'health_before'])
                if endpoint.endswith('/content'):return Mock(content=src.read_bytes())
                return Mock(json=lambda:ref['job'])
            client=Mock(post=post,get=get)
            board=Mock(sample=Mock(return_value=(1,100,30,70,0,0)))
            child=Mock(poll=Mock(return_value=None))
            row=b.work(client,board,b.plan('ancestral4')['jobs'][1],path,log,1,child)
            self.assertEqual(row['peak_board_MiB'],30)
            self.assertEqual(row['text'],v['text'])
            self.assertEqual(b.aggregate([row,row])[0]['wall_s_p50'],row['wall_s'])
if __name__=='__main__':unittest.main(verbosity=2)
