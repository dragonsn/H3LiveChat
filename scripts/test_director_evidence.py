"""Ensure retained action/browser artifacts match final prompt assembly exactly."""
import json,unittest
from pathlib import Path
from app import latent
ROOT=Path(__file__).resolve().parents[1]
class EvidencePrompt(unittest.TestCase):
 def test_all_retained_prompts_match_current_assembly(self):
  batch=ROOT/'evidence/director/20261212-103019'
  requests=[]
  for path in batch.glob('*/case.json'):
   r=json.loads(path.read_text('utf-8'))
   requests.append((r['request'],next(e['actions'] for e in r['events'] if e['event']=='direction_prompt'),r['segment']['texts'],r['segment']['prompt']))
  br=json.loads((ROOT/'evidence/acceptance/director-browser-20261212-103843/B/result.json').read_text('utf-8'))
  events=[json.loads(x) for x in (ROOT/'runtime'/br['session']/'events.jsonl').read_text('utf-8').splitlines()]
  for seg in br['segments']:
   p=json.loads((ROOT/'runtime'/br['session']/f'{seg["sequence"]:04}.attempt0.h3.request.json').read_text('utf-8'))
   a=next(e['actions'] for e in events if e['event']=='direction_prompt' and e['sequence']==seg['sequence'])
   requests.append((p,a,seg['texts'],seg['prompt']))
  self.assertEqual(len(requests),18)
  for p,actions,texts,persona in requests:
   actual=latent.request(texts,p['refs'][0],persona=persona,subject='woman',seed=p['seed'],directions=actions)['prompt']
   actual='Begin the quoted dialogue immediately, without an introductory pause. '+actual
   source=Path(p['first_frame'])
   if source.parent==ROOT/'runtime/h3idle/archived-cast' and not source.name.startswith('fallback-'):
    actual=actual.replace(' No subtitles,',' Remove any subtitle lettering inherited from the input frame; keep clothing free of lettering. No subtitles,')
   self.assertEqual(actual,p['prompt'])
if __name__=='__main__':unittest.main()
