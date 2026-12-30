"""Session-only Director identities. Never register a character or load a reference."""
from functools import lru_cache
import hashlib
import sys
import unicodedata

from . import character_pack


def valid(name):
    return (isinstance(name, str) and 0 < len(name) <= 120 and name.isprintable()
            and bool(name.strip()) and not set(name) & set('<>|'))


def identity(name):
    key = 'director-name:' + character_pack.normalized(name)
    return 'guest-' + hashlib.sha256(key.encode()).hexdigest()[:16]


@lru_cache(maxsize=128)
def render_name(name):
    """Keep the original spelling in UI and planner data. The visual track requires ASCII."""
    if name.isascii():
        return name
    if sys.platform == 'win32':
        # Windows ships ICU. Keep each transliterator local to its caller.
        import ctypes as c
        try:
            icu = c.CDLL('icu.dll', winmode=0x800)  # System32 only
            icu.utrans_openU.restype = c.c_void_p
            status = c.c_int32()
            handle = icu.utrans_openU('Any-Latin; Latin-ASCII', -1, 0, None, 0, None, c.byref(status))
            if handle:
                try:
                    buf = c.create_unicode_buffer(name, 2048)
                    size = c.c_int32(len(name.encode('utf-16-le')) // 2)
                    limit = c.c_int32(size.value)
                    icu.utrans_transUChars(c.c_void_p(handle), buf, c.byref(size), len(buf), 0,
                                           c.byref(limit), c.byref(status))
                    if status.value <= 0 and buf.value.isascii() and valid(buf.value):
                        return buf.value.strip()
                finally:
                    icu.utrans_close(c.c_void_p(handle))
        except (AttributeError, OSError):
            pass
    plain = ''.join(ch for ch in unicodedata.normalize('NFKD', name) if not unicodedata.combining(ch))
    if plain.isascii() and valid(plain):
        return plain
    return 'Performer ' + identity(name)[6:14]


CHOW = ('\u5468\u661f\u9a70', '\u661f\u7237', '\u661f\u4ed4', 'Stephen Chow', 'Zhou Xingchi', 'Chow Sing-chi')


def aliases(name):
    if character_pack.normalized(name) in {character_pack.normalized(x) for x in CHOW}:
        return CHOW
    return (name,)


def persona(name):
    if aliases(name) == CHOW:
        return (f'You are {name}. Speak in first person as Stephen Chow. Your Hong Kong comedy grows from '
                'sympathy for underdogs. Pause, then turn embarrassment into deadpan absurdity.')
    return (f'You are {name}. Speak in the first person. Let your memories, values and feelings shape '
            'your decisions, gestures, rhythm, humor and choice of words.')


def profile(name, subject='character'):
    from .cast import CommandError
    if not valid(name):
        raise CommandError('invalid_actor')
    name = name.strip()
    who = render_name(name)
    return dict(id=identity(name), name=name, label=name, prompt_name=name, text_name=name,
                persona=persona(name),
                prompt_identity=who, visual=who,
                h3_subject=subject, default_language=None, image=None, base_text=True,
                reference_mode='text')
