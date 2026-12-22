"""H3 frame orientation belongs to the output window, never to director state."""
from math import gcd
from .h3_prompt import structured
import os
import re


def orientation_phrase(width, height):
    if width == height or min(width, height) <= 0 or os.getenv('H3_ORIENTATION_PROMPT', '1') == '0':
        return ''
    framing = 'Vertical portrait' if height > width else 'Horizontal landscape'
    divisor = gcd(width, height)
    return f'{framing} video, {width // divisor}:{height // divisor}.'


# Only manage our own complete cue. Leave camera moves, subjects and dialogue alone.
_CUE = re.compile(r'(?<!\S)(?:Vertical portrait|Horizontal landscape) video, \d+:\d+\.(?=\s|$)')


def orient_prompt(prompt, size):
    """Idempotent for assembled requests, including multiple Tela windows."""
    width, height = map(int, size.split('x'))
    cue = orientation_phrase(width, height)

    def window(part):
        # Structured windows are already oriented by the composer. Rejoining
        # whitespace here would move section boundaries in silent windows.
        if structured(part):
            return part
        visual, tag, speech = part.partition('<d>')
        pieces = _CUE.split(visual)
        if len(pieces) > 1:
            # Replace in place so the vocal cue stays next to the transcript.
            parts = [pieces[0].rstrip(), cue, *(p.strip() for p in pieces[1:]), tag + speech]
            return ' '.join(filter(None, parts))
        if not cue:
            return part
        return f'{cue} {part}' if tag else f'{part} {cue}'

    return ' || '.join(window(part) for part in prompt.split(' || '))
