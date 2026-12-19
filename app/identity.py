"""Stable cast descriptors shared by new and restored guest profiles."""
import re


# Older directors mixed styling into comma-separated English portrait prose.
# Parse only cast descriptions, never user input, dialogue or shot changes.
_BOUNDARY = re.compile(
    r'([,;.]\s*|\s+(?:and|with|in|under|against)\s+|\s+(?=(?:wears?|wearing|dressed|clad|lit|illuminated)\b))',
    re.I)
_STYLING = re.compile(
    r'^(?:(?:and|is) )?(?:wears?|wearing|dressed|clad|donning|accessori[sz]ed|lit|illuminated)\b'
    r'|\b(?:outfit|attire|clothing|clothes|costume|uniform|suit|dress|gown|skirt|blouse|shirt|'
    r'jacket|blazer|coat|waistcoat|sweater|hoodie|jeans|pants|trousers|robe|scarf|tie|necktie|hat|cap|glasses|'
    r'spectacles|sunglasses|earrings?|necklace|jewel(?:ry|lery)|bracelet|pendant|brooch|accessories|'
    r'background|backdrop|lighting|sunlight|daylight|studio|room|garden|beach|workshop|'
    r'cinematography|(?:color|colour) grad(?:e|ing)|(?:film|drama|cinematic|anime) style)$'
    r'|\b(?:soft|warm|cool|ambient|natural|bright|dim|studio|golden) light$', re.I)


def stable_traits(text):
    """Drop stale styling clauses while retaining adjacent features and punctuation."""
    pieces = _BOUNDARY.split(text.strip())
    result = ''
    for i in range(0, len(pieces), 2):
        part = pieces[i]
        relation = pieces[i-1].strip().lower() if i else ''
        # "Eyes under thick brows" describes anatomy, not illumination.
        if relation == 'under' and re.search(r'\b(?:eye)?brows?$', part, re.I):
            relation = ''
        if not part or _STYLING.search(part) or relation in ('under', 'against'):
            continue
        separator = pieces[i-1] if result else ''
        result += separator + part
    return result.strip(' ,;.')


def current_name(fields, preset):
    # Current roles keep the display name on the profile, including guests.
    return fields.get('name') or preset['name'].split('·')[0].strip()
