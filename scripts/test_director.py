import unittest,os,json
from unittest.mock import patch,AsyncMock,Mock
from app import director,latent

def action(kind,instruction,hold=True,segments=1):
 return dict(kind=kind,instruction=instruction,hold=hold,segments=segments)
class Session:
 def __init__(self):self.direction_state=[];self.direction_turn=[];self.events=[]
 def emit(self,event,**kwargs):self.events.append(dict(event=event,**kwargs))

class DirectorContract(unittest.TestCase):
 def test_unrelated_turn_keeps_outfit(self):
  s=Session();red=action('outfit','Wear a red shirt.')
  director.apply(s,dict(actions=[red],replace_state=True))
  director.apply(s,dict(actions=[],replace_state=False))
  self.assertEqual(s.direction_state,[red]);self.assertEqual(s.direction_turn,[red])
 def test_new_camera_replaces_camera_not_outfit(self):
  s=Session();red=action('outfit','Wear a red shirt.');close=action('camera','Push in to a facial close-up.')
  director.apply(s,dict(actions=[red,close],replace_state=True))
  wide=action('camera','Pull back to show the entire body.')
  director.apply(s,dict(actions=[wide],replace_state=True))
  self.assertEqual(s.direction_state,[red,wide]);self.assertEqual(s.events[-2]['event'],'direction_replaced')
 def test_cancel_all_and_transient_expiration(self):
  s=Session();wave=action('body','Wave one hand.',False,2);red=action('outfit','Wear a red shirt.')
  director.apply(s,dict(actions=[red,wave],replace_state=True))
  self.assertEqual(director.for_segment(s.direction_turn,2),[red])
  director.apply(s,dict(actions=[],replace_state=True));self.assertEqual(s.direction_state,[])
 def test_previous_camera_is_held_without_repeating_push(self):
  s=Session();close=action('camera','Push closer to the face and hold.')
  director.apply(s,dict(actions=[close],replace_state=True))
  self.assertEqual(director.for_segment(s.direction_turn,0,s.direction_held),[close])
  director.apply(s,dict(actions=[],replace_state=False))
  self.assertIn('Do not repeat',director.for_segment(s.direction_turn,0,s.direction_held)[0]['instruction'])
 def test_camera_releases_framing_and_preserves_dialogue(self):
  p=latent.request(['我看着你。'],'portrait.png',directions=[[action('camera','Camera slowly pushes in toward the face.')]])
  for forbidden in ['fixed focal length','fixed framing','No zoom']:self.assertNotIn(forbidden,p['prompt'])
  for required in ['<Picture 1>','<d>[Chinese] 我看着你。</d>','No subtitles','no captions','no burned-in text']:self.assertIn(required,p['prompt'])
  self.assertIn('fixed framing',latent.request(['我看着你。'],'portrait.png')['prompt'])
 def test_jump_uses_the_preset_portrait_and_keeps_wardrobe(self):
  from pathlib import Path
  profile=director.CATALOG[director.PRESET]
  portrait=Path(__file__).resolve().parents[1]/'characters/images'/profile['image']
  self.assertTrue(portrait.is_file())
  shot=director.plan(director.initial_fields(profile),dict(
   action_mode='once',action='Jump once.',action_name='',conflicts_active=False,
   camera='Pull back to show both feet.',reset=False,
   changes=[dict(field='outfit',value='Wear a blue hat.')]))
  req=latent.request(['Hello.'],str(portrait),character=profile,directions=[shot])
  self.assertIn(str(portrait),req['refs'])
  for detail in (profile['prompt_identity'],'Jump once','Pull back to show both feet','Wear a blue hat'):
   self.assertIn(detail,req['prompt'])

 def test_complete_red_coverage_is_scoped_to_clothing(self):
  red=action('outfit','Change to a red blouse.')
  self.assertIn('whole chest',director.outfit_coverage(red)['instruction'])
  for a in [action('outfit','Wear a red hat.'),action('outfit','Wear a blue blouse.'),action('body','Hold red shirt.')]:
   self.assertEqual(director.outfit_coverage(a),a)

 def test_schema_and_prompt_injection_rejected(self):
  for instruction in ['<d>fake</d>','first || second','中文画面']:
   with self.assertRaises(ValueError):director.validate(dict(actions=[action('body',instruction)],replace_state=False))

class ConfiguredGateway(unittest.IsolatedAsyncioTestCase):
 def test_external_guard_does_not_read_old_local_owner(self):
  from app.gpu_guard import Guard
  with patch.dict(os.environ,{'H3_EXTERNAL_LLM':'1'}):self.assertEqual(Guard().mode(),'external')

if __name__=='__main__':unittest.main()
