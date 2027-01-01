"""Session-only Director identities. Never register a character or load a reference."""
import hashlib

from . import character_pack


def valid(name):
    return (isinstance(name, str) and 0 < len(name) <= 120 and name.isprintable()
            and bool(name.strip()) and not set(name) & set('<>|'))


def identity(name):
    key = 'director-name:' + character_pack.normalized(name)
    return 'guest-' + hashlib.sha256(key.encode()).hexdigest()[:16]


def aliases(name):
    return (name,)


def persona(name):
    if not name.isascii():
        name = 'the selected character'
    return (f'You are {name}. Speak in the first person. Let your memories, values and feelings shape '
            'your decisions, gestures, rhythm, humor and choice of words.')


def profile(name, subject='character'):
    """Use a text-only fallback without inventing a portrait or personal traits."""
    from . import role_cards
    return role_cards.profile(dict(name=name), subject=subject)
