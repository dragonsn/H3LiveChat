"""Check player binding in H3 text without loading a portrait or running the GPU."""
import unittest

from scripts.test_world_state import GAME, GUEST, HOME, beat, plan, shot
from app import conversation, director, handoff, idle, latent


class WorldPlayer(unittest.TestCase):
    def test_catalogue_entry_followups_and_return(self):
        actor = director.CATALOG[director.PRESET]
        home = director.initial_fields(actor)
        first = dict(beat(), camera='Pan toward the bridge')
        for seconds, count in [(30, 6), (60, 12)]:
            parts = conversation.decode(plan(GAME, first), home, entry_seconds=seconds)
            self.assertEqual(len(parts), count)
            for i, part in enumerate(parts):
                direction = part['shot']
                fields = direction['fields']
                self.assertEqual(fields['identity'], home['identity'])
                payload = latent.request([part['text']], 'ref.png', directions=[direction], character=actor)
                prompt = payload['prompt']
                self.assertIn('foreground player and on-screen protagonist is ' + home['identity'], prompt)
                self.assertIn('exactly once', prompt)
                self.assertIn('simplifying freely', prompt)
                self.assertIn('Scenery alone fills the background', prompt)
                self.assertEqual(prompt.count(home['identity']), 1)
                if i == 0:
                    self.assertNotIn('<Picture', prompt)
                    self.assertFalse(payload.get('refs') or payload.get('first_frame'))
                    self.assertIn('throughout this camera move', prompt)
                else:
                    continued = handoff.without_picture(prompt, continuing=True)
                    self.assertNotIn('<Picture', continued)
                    self.assertNotIn('Use only their identity cues', continued)
                    self.assertIn('The player', direction['action'])
            restored, = conversation.decode(plan(dict(op='exit'), shot()), fields)
            self.assertEqual(restored['shot']['fields'], home)
            prompt = latent.request([restored['text']], 'ref.png', character=actor,
                                    directions=[restored['shot']])['prompt']
            self.assertIn(director.CHAT_CAMERA, prompt)
            self.assertNotIn('foreground player', prompt)
            self.assertNotIn('identity cues', prompt)

    def test_guest_recast_idle_and_style(self):
        entry, = conversation.decode(plan(GAME), HOME)
        fields = director.recast_fields(entry['shot']['fields'], GUEST)
        restyle = shot(changes=[dict(field='style', value='Cel animation')])
        part, = conversation.decode(plan(dict(op='style'), restyle), fields)
        record = dict(fields=part['shot']['fields'], tail='previous')
        for prompt in (latent.request([part['text']], None, character=GUEST,
                                      directions=[part['shot']])['prompt'],
                       idle.idle_request(record, GUEST, 'tail.png', None)[2]['prompt']):
            self.assertIn('on-screen protagonist is Lan', prompt)
            self.assertIn('Turquoise hair', prompt)
            self.assertIn('Cel animation', prompt)
            self.assertNotIn('Pixel art', prompt)
            self.assertNotIn('Use only their identity cues', prompt)
