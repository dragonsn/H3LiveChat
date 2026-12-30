"""Resolve installed text entries without injecting historical profiles."""


def text_catalog(entries):
    return {entry['id']: entry for entry in entries}
