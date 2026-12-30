"""Session-owned reference PNGs. Store metadata and digests, never data URIs, in the shot."""

import base64
import hashlib
import hmac
import io
import re
import unicodedata
import warnings
from pathlib import Path

from PIL import Image, ImageOps

from . import cast, director, engine, storage
from .prop_reference import MAX_PICTURES, binding, capacity

MAX_BYTES = 6 * 1024 * 1024


def key(name):
    return unicodedata.normalize("NFKC", name).strip().casefold()


def label(value):
    if (
        not isinstance(value, str)
        or not 1 <= len(value.strip()) <= 64
        or not value.isprintable()
        or set(value) & set("<>|")
    ):
        raise cast.CommandError("invalid_prop")
    return value.strip()


def valid(rows):
    if not isinstance(rows, list) or len(rows) > MAX_PICTURES:
        return False
    try:
        return (
            len({key(label(row["name"])) for row in rows}) == len(rows)
            and len({row["sha256"] for row in rows}) == len(rows)
            and all(
                re.fullmatch("[a-f0-9]{64}", row["sha256"])
                and cast.valid_text(row["description"])
                and isinstance(row["source"], dict)
                and row["source"]["kind"] in ("upload", "frame")
                for row in rows
            )
        )
    except (KeyError, ValueError, TypeError, cast.CommandError):
        return False


def path(digest):
    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("Invalid prop digest")
    return director.ROOT / "runtime/private/props" / (digest + ".png")


def read(row):
    raw = path(row["sha256"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != row["sha256"]:
        raise ValueError("Prop image changed")
    return raw


def recover(row, recorded):
    """The archived asset can restore a missing cache, never overwrite a conflicting one."""
    if not hmac.compare_digest(hashlib.sha256(recorded).hexdigest(), row["sha256"]):
        raise ValueError("Recorded prop changed")
    dest = path(row["sha256"])
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        storage.atomic_bytes(dest, recorded)
    read(row)


def upload(raw):
    if not raw or len(raw) > MAX_BYTES:
        raise cast.CommandError("invalid_image")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as im:
                if (
                    im.format not in ("PNG", "JPEG", "WEBP")
                    or min(im.size) < 32
                    or im.width * im.height > 12_000_000
                    or getattr(im, "is_animated", False)
                ):
                    raise cast.CommandError("invalid_image")
                return ImageOps.exif_transpose(im).convert("RGB")
    except (
        OSError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as exc:
        raise cast.CommandError("invalid_image") from exc


def isolate(image, description):
    """Find an isolated foreground component. Reject ambiguous results and portrait crops."""
    import cv2
    import numpy as np

    rgb = np.array(image)
    height, width = rgb.shape[:2]
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    hues = [
        (r"turquoise|teal|cyan|\u9752\u7eff|\u84dd\u7eff", 72, 100),
        (r"\byellow\b|\u9ec4", 18, 37),
        (r"\bblue\b|\u84dd", 101, 130),
        (r"\bgreen\b|\u7eff", 38, 79),
        (r"\bred\b|\u7ea2", 170, 10),
    ]
    hue, sat, val = cv2.split(hsv)
    for words, lo, hi in hues:
        if re.search(words, description, re.IGNORECASE):
            match = (hue >= lo) & (hue <= hi) if hi >= lo else (hue >= lo) | (hue <= hi)
            mask = (match & (sat > 54) & (val > 69)).astype(np.uint8)
            break
    else:
        # A box can be touching the hands that hold it. Separate saturated panels
        # from their surroundings instead of following the hands' shared outline.
        if re.search(r"\b(box|case|cube)\b|\u76d2|\u7bb1", description, re.IGNORECASE):
            mask = ((sat > 80) & (val > 62) & (hue >= 32) & (hue < 170)).astype(
                np.uint8
            )
        else:
            mask = cv2.Canny(rgb, 48, 120)
    radius = max(3, min(width, height) // 64) | 1
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((radius, radius), np.uint8))
    candidates = []
    for contour in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[
        0
    ]:
        x, y, w, h = cv2.boundingRect(contour)
        if min(w, h) < 32 or w * h > width * height * 0.6 or not 0.28 < w / h < 3.5:
            continue
        if (
            min(x, y, width - x - w, height - y - h) < 2
            or cv2.contourArea(contour) < w * h * 0.48
        ):
            continue
        patch = rgb[y : y + h, x : x + w]
        if patch.std() < 10:
            continue
        center = (
            abs(x + w / 2 - width / 2) / width + abs(y + h / 2 - height * 0.62) / height
        )
        candidates.append((w * h / (1 + center), (x, y, w, h)))
    candidates.sort(reverse=True)
    if (
        not candidates
        or len(candidates) > 1
        and candidates[1][0] > 0.76 * candidates[0][0]
    ):
        raise cast.CommandError("prop_crop")
    x, y, w, h = candidates[0][1]
    pad = max(4, round(max(w, h) * 0.09))
    rect = (
        max(0, x - pad),
        max(0, y - pad),
        min(width, x + w + pad),
        min(height, y + h + pad),
    )
    patch = image.crop(rect)
    classifier = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    if classifier.exists():
        faces = cv2.CascadeClassifier(str(classifier)).detectMultiScale(
            cv2.cvtColor(np.array(patch), cv2.COLOR_RGB2GRAY), 1.1, 5, minSize=(30, 30)
        )
        if len(faces):
            raise cast.CommandError("prop_crop")
    return patch, list(rect)


def create(name, description, raw, *, frame=False):
    image = upload(raw)
    source = {
        "kind": "frame" if frame else "upload",
        "input_sha256": hashlib.sha256(raw).hexdigest(),
        "input_size": list(image.size),
        "version": 1,
    }
    if frame:
        image, source["crop"] = isolate(image, description + " " + name)
    image.thumbnail((1536, 1536), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    png = buf.getvalue()
    digest = hashlib.sha256(png).hexdigest()
    dest = path(digest)
    dest.parent.mkdir(exist_ok=True, parents=True)
    storage.atomic_bytes(dest, png)
    source.update(size=list(image.size), bytes=len(png))
    return {
        "name": name,
        "description": description,
        "sha256": digest,
        "source": source,
    }


def ensure_room(actor, fields, number):
    portraits = sum(bool(a.get("ref")) for a in cast.members(actor, fields).values())
    try:
        capacity(portraits, number + int(bool(fields.get("pose_view"))))
    except ValueError as exc:
        raise cast.CommandError("prop_limit") from exc


def change(s, record, command, raw=None):
    from . import visuals

    if not engine.REF2VA:
        raise cast.CommandError("prop_model")
    name = label(command.get("name"))
    fields = dict(record["fields"])
    rows = list(fields.get("prop_refs", []))
    match = next((r for r in rows if key(r["name"]) == key(name)), None)
    if command["op"] == "remove_prop":
        if not match:
            raise cast.CommandError("prop_missing", name=name)
        rows.remove(match)
    else:
        if match:
            raise cast.CommandError("prop_duplicate", name=name)
        ensure_room(cast.lead(record), fields, len(rows) + 1)
        description = command.get("description", "")
        if not cast.valid_text(description):
            raise cast.CommandError("invalid_description")
        if raw is None:
            source = director.tail(record)
            if not source or source.stat().st_size > MAX_BYTES:
                raise cast.CommandError("prop_crop")
            row = create(name, description, source.read_bytes(), frame=True)
        else:
            row = create(name, description, raw)
        if any(item["sha256"] == row["sha256"] for item in rows):
            raise cast.CommandError("prop_duplicate", name=name)
        rows.append(row)
    if rows:
        fields["prop_refs"] = rows
    else:
        fields.pop("prop_refs", None)
    saved = visuals.clear_tail(s, record, fields=fields, force=True, notify=False, reason='props')
    s.history_version = saved["version"]
    return {"name": name, "shot_version": saved["version"], "count": len(rows)}


def append_wire(wire):
    rows = wire.pop("_prop_refs", [])
    if not rows:
        return
    if (
        not engine.REF2VA
        or not valid(rows)
        or wire.get("audio_file")
        or wire.get("refmod")
    ):
        raise ValueError("Invalid prop conditioning")
    refs = list(wire.get("refs", []))
    voice = refs.pop() if refs and str(refs[-1]).startswith("data:audio/") else None
    capacity(len(refs), len(rows))
    for i, r in enumerate(rows, 1):
        _, definition = binding(r, i, len(refs) + 1)
        if any(
            definition not in window.partition("\n\nsummary:")[0]
            for window in wire["prompt"].split(" || ")
        ):
            raise ValueError("Missing prop prompt")
        refs.append("data:image/png;base64," + base64.b64encode(read(r)).decode())
    if voice:
        refs.append(voice)
    wire["refs"] = refs
