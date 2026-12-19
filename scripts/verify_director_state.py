"""CPU-only replay of the four model responses against the candidate release."""
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from .director_state_lab import stage
else:
    from director_state_lab import stage


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def verify(run):
    from app import conversation, director, idle, latent

    actor, = read(run / 'characters/characters.json')
    cases = [
        ('持续开始跳舞', 'ongoing', False, 'new'),
        ('你好', 'keep', False, 'inherited'),
        ('开始跑步', 'ongoing', True, 'new'),
        ('停下', 'stop', False, 'none'),
    ]
    for i, (user, mode, conflict, origin) in enumerate(cases, 1):
        entry = read(run / f'{i:02}.json')
        before = director.load()
        assert entry['before'] == before and entry['user'] == user
        part, = conversation.decode(entry['responses'][-1], before['fields'])
        shot = part['shot']
        assert (shot['action_mode'], shot['conflicts_active']) == (mode, conflict)
        source = run / entry['source']
        assert hashlib.sha256(source.read_bytes()).hexdigest() == entry['sha256']
        submitted = read(source.with_suffix('.submitted.json'))
        request = read(source.with_suffix('.request.json'))
        assert submitted['job_id'] == entry['job_id']
        payload = latent.request([part['text']], before['tail'], subject=actor['h3_subject'],
                                 directions=[shot], character=actor)
        assert payload['prompt'] == request['prompt'] == submitted['prompt']
        info = director.prompt_info(request, shot['fields'], i, 'head', shot)
        assert info == entry['panel'] and info['action_source'] == origin
        # Keep the original relative anchor names. No frames or user files are written.
        anchor = director.ROOT / 'runtime' / entry['snapshot']['tail']
        state = director.commit(before['version'], actor['id'], shot['fields'], anchor)
        assert state == entry['snapshot']
        _, audible, follow = idle.idle_request(state, actor, anchor, 'breathe')
        assert not audible and follow['prompt'] == entry['successor_prompt']
        old = before['fields'].get('active_action')
        active = state['fields'].get('active_action')
        if i == 2:
            assert old == active
        for prompt in (request['prompt'], follow['prompt']):
            if i < 4:
                assert active and prompt.count(active.rstrip(' .')) == 1
            if i >= 3:
                assert old.rstrip(' .') not in prompt
        if i == 4:
            assert 'active_action' not in state['fields']
            assert director.REST in request['prompt'] and 'Quiet breathing' in follow['prompt']
        print(i, mode, origin, submitted['job_id'], 'OK')
    assert director.load() == read(run / 'state/current.json')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error('Verification requires Python assertions')
    with TemporaryDirectory() as tmp:
        stage(Path(tmp) / 'replay')
        verify(args.run)
