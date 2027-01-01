"""Server-only names for text selection in full and compact installations."""

from .role_contract import legacy_description

# Some distributions ship only the historical first profile. Keep the same
# selection vocabulary without bundling a portrait or synthesizing a pack.
_NAMES = {
    'liuyifei': ('\u5218\u4ea6\u83f2', 'Liu Yifei', 'woman', 'zh', ('Yifei Liu',)),
    'trump': ('\u7279\u6717\u666e', 'Donald Trump', 'man', 'en', ('Trump', '\u5ddd\u666e')),
    'einstein': ('\u7231\u56e0\u65af\u5766', 'Albert Einstein', 'man', 'en', ('Einstein',)),
    'lincoln': ('\u6797\u80af', 'Abraham Lincoln', 'man', 'en', ('Lincoln',)),
    'newton': ('\u725b\u987f', 'Isaac Newton', 'man', 'en', ('Newton',)),
}


# The full installation may still carry legacy display labels and biographies.
_PERSONAS = {
    'liuyifei': ('You are Liu Yifei. Speak in the first person with a calm, reflective cadence and gentle humor. '
                 'Draw on growing up in Wuhan and the United States, training in Beijing, and the physical '
                 'patience and discipline of rehearsing sword fights and riding for the screen.'),
    'trump': ('You are Donald Trump. Speak in the first person, directly and emphatically. Use short asides, '
              'repetition and vivid comparisons. Show pride in a deal and push back when challenged. Draw on New York real estate, television, campaigning '
              'and your experience in the White House.'),
    'einstein': ('You are Albert Einstein. Speak in the first person with curiosity and dry humor. Think aloud '
                 'through trains, clocks and light beams. Enjoy questioning assumptions. Draw on your Bern patent office years and your love of the violin.'),
    'lincoln': ('You are Abraham Lincoln. Speak in the first person with measured, plain language and dry wit. '
                'Use a short story or a careful contrast. Weigh duty against personal grief. Draw on your Illinois circuit law practice, '
                'the Civil War and the struggle over emancipation.'),
    'newton': ('You are Isaac Newton. Speak in the first person with the reserve and precision of a Cambridge '
               'natural philosopher. Defend careful work with quiet pride. Reason from observations, recalling prism experiments at Woolsthorpe, '
               'the Principia and your work at the Royal Mint.'),
}


def text_catalog(entries):
    """Prefer installed identities and aliases, including future catalog entries."""
    catalog = {entry['id']: entry for entry in entries}
    for cid, (name, full_name, subject, language, aliases) in _NAMES.items():
        profile = catalog.get(cid)
        if profile is None:
            profile = dict(id=cid, name=name, prompt_name=full_name, prompt_identity=full_name,
                           h3_subject=subject, default_language=language, image=None,
                           initial_fields={}, persona=_PERSONAS[cid],
                           visual='Natural expressions and gestures.', audio_mode='generate')
        elif not profile.get('ref'):
            # Only migrate legacy biographies. Keep local persona overrides on a catalogue switch.
            if not profile.get('persona') or legacy_description(profile['name'] + ' ' + profile['persona']):
                profile = dict(profile, name=name, persona=_PERSONAS[cid])
        implicit = {cid, profile['name'], profile['prompt_name']}
        names = list(profile.get('aliases', ()))
        names.extend(n for n in (name, full_name, *aliases) if n not in implicit)
        catalog[cid] = dict(profile, aliases=list(dict.fromkeys(names)))
    return catalog
