"""Ordered object conditioning for H3. No actor or speaker slots are consumed."""

import re

# The application supports up to four picture inputs on the Ref2VA path.
MAX_PICTURES = 4


def capacity(actors, props):
    if actors + props > MAX_PICTURES:
        raise ValueError(
            "Too many reference images (actors and props combined, maximum 4)"
        )


def binding(prop, index, picture):
    label = prop["name"] if prop["name"].isascii() else f"P{index}"
    return label, f"is the inanimate prop {label} in <Picture {picture}>."


def inject(prompt, props, pictures, *, people=None):
    """Bind objects after portrait images, keeping picture and subject ordinals separate."""
    if not props:
        return prompt
    capacity(pictures, len(props))
    subject = max((int(n) for n in re.findall(r"<Subject (\d+)>", prompt)), default=0)
    definitions, retention, details = [], [], []
    for i, prop in enumerate(props, 1):
        obj = f"<Subject {subject + i}>"
        pic = f"<Picture {pictures + i}>"
        label, definition = binding(prop, i, pictures + i)
        desc = prop["description"].strip() or "Match the pictured object"
        definitions.append(f"{obj} {definition}")
        retention.append(
            f"{pic}: reference - Match only the object. Preserve its silhouette, proportions, "
            f"colors, materials and the size and placement of every button, panel and grille. "
            f"Ignore the reference background and lighting."
        )
        details.append(
            f"{obj}, {label}: {desc.rstrip('.')}. One such prop only. It is not a person."
        )
    if people == 2:
        details.append("Exactly two people in frame. No other people.")
    if "subject_definitions:\n" not in prompt:
        prompt = (
            "subject_definitions:\n\n\nsummary:\n[reference generation] One continuous shot."
            "\n\nretention_analysis:\n\n\ndetailed_description:\n" + prompt
        )
    if (
        "\n\nsummary:" not in prompt
        or "\n\ndetailed_description:" not in prompt
        or "retention_analysis:" not in prompt
    ):
        raise ValueError("Expected a structured H3 reference prompt")
    prompt = prompt.replace(
        "\n\nsummary:", "\n" + "\n".join(definitions) + "\n\nsummary:", 1
    )
    prompt = prompt.replace(
        "\n\ndetailed_description:",
        "\n" + "\n".join(retention) + "\n\ndetailed_description:",
        1,
    )
    head, sep, tail = prompt.partition("\n\noverall_soundscape:")
    return head + " " + " ".join(details) + sep + tail
