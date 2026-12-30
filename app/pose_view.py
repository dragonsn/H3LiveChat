"""Opt-in, two-actor pose blocking. A scene is numeric and independent of the camera."""

import base64
import hashlib
import io
import json
import math
import os
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageOps

# Zoom multiplier, orbit and elevation relative to the input camera.
VIEWS = {
    "match": (1.0, 0, 0, "same camera and framing as the blocking diagram"),
    "wide": (
        0.73,
        0,
        0,
        "wide long shot pulled back, with floor visible around both pairs of shoes",
    ),
    "close": (1.30, 0, 0, "closer two-shot, heads and torsos larger"),
    "side": (
        0.94,
        48,
        0,
        "oblique side view from camera right, looking across the set",
    ),
    "high": (0.94, 0, 36, "high angle looking down at the pair from above"),
    "low": (1.0, 0, -28, "low angle looking up at both actors from below"),
}
KEYS = {
    "0",
    "2",
    "5",
    "7",
    "8",
    "11",
    "12",
    "13",
    "14",
    "15",
    "16",
    "23",
    "24",
    "25",
    "26",
    "27",
    "28",
}
HEIGHT = 5 / 3
GUIDE = (
    "When the user explicitly asks to freeze this pose, release the pose lock, "
    "or move only the camera with the pose frozen, return system_command op pose_view, "
    "view freeze, clear, match (original), wide, close, side, high or low. "
    "Do not issue a pose control for an ordinary scene, performance or dialogue."
)


def enabled():
    from . import engine

    return (
        os.environ.get("H3_POSE_VIEW") == "1"
        and engine.REF2VA
        and Path(os.environ.get("H3_POSE_MODEL", "")).is_file()
    )


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def capture(raw, ids):
    from . import prop_assets

    if not enabled():
        raise ValueError("pose_disabled")
    image = prop_assets.upload(raw)
    buf = io.BytesIO()
    ImageOps.pad(image, (768, 1280), color="#888888").save(buf, format="PNG")
    model = Path(os.environ["H3_POSE_MODEL"])
    proc = subprocess.run(
        [
            os.environ.get("H3_POSE_PYTHON") or sys.executable,
            "-I",
            "-B",
            str(Path(__file__).with_name("pose_landmarks.py")),
            str(model),
        ],
        input=buf.getvalue(),
        capture_output=True,
        timeout=25,
        check=True,
    )
    data = json.loads(proc.stdout)
    if len(data["people"]) != 2:
        raise ValueError("pose_people")
    scene = dict(
        data,
        actors=ids,
        version=1,
        source=digest(raw),
        model=digest(model.read_bytes()),
    )
    row = {"scene": scene, "view": "match", "frozen": False}
    if not valid(row):
        raise ValueError("pose_people")
    return row


def valid(row):
    def vec(v):
        return (
            isinstance(v, list)
            and len(v) == 4
            and all(type(n) in (int, float) and -5 < n < 5 for n in v)
        )

    try:
        scene = row["scene"]
        return (
            set(row) == {"scene", "view", "frozen"}
            and type(row["frozen"]) is bool
            and row["view"] in VIEWS
            and set(scene) == {"version", "source", "model", "people", "prop", "actors"}
            and type(scene["version"]) is int
            and scene["version"] == 1
            and all(
                isinstance(scene[k], str)
                and len(scene[k]) == 64
                and set(scene[k]) <= set("0123456789abcdef")
                for k in ("source", "model")
            )
            and isinstance(scene["actors"], list)
            and len(scene["actors"]) == len(set(scene["actors"])) == 2
            and all(isinstance(i, str) and i for i in scene["actors"])
            and len(scene["people"]) == 2
            and (
                scene["prop"] is None
                or vec(scene["prop"])
                and min(scene["prop"][2:]) > 0
            )
            and isinstance(scene["people"], list)
            and all(
                set(p) == KEYS and all(vec(v) and 0 <= v[3] <= 1 for v in p.values())
                for p in scene["people"]
            )
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def project(row):
    """Unproject once around the frame center. Reproject each view from the same source."""
    if not valid(row):
        raise ValueError("pose_invalid")
    zoom, yaw, pitch, _ = VIEWS[row["view"]]
    a, b = math.radians(yaw), math.radians(pitch)

    def camera(x, y, z):
        z = max(-0.34, min(0.34, z * 0.18))
        radius = 2.65
        s = (radius - z) / radius
        x, y = (x - 0.5) * s, (y - 0.5) * s * HEIGHT
        u, d = math.cos(a) * x - math.sin(a) * z, math.sin(a) * x + math.cos(a) * z
        v, t = math.cos(b) * y + math.sin(b) * d, -math.sin(b) * y + math.cos(b) * d
        scale = radius * zoom / max(0.7, radius - t)
        return [0.5 + u * scale, 0.5 + v * scale / HEIGHT, scale]

    scene = row["scene"]
    people = [{k: camera(*v[:3]) for k, v in p.items()} for p in scene["people"]]
    prop = scene["prop"]
    if prop:
        x, y, w, h = prop
        u, v, s = camera(x, y, 1.1)
        prop = [u, v, w * s, h * s]
    return {"people": people, "prop": prop}


def guide(row):
    scene = project(row)
    im = Image.new("RGB", (768, 1280), (58, 63, 70))
    draw = ImageDraw.Draw(im)
    for j in sorted(range(2), key=lambda i: scene["people"][i]["0"][2]):
        person = scene["people"][j]
        pts = {k: (round(x * 768), round(y * 1280)) for k, (x, y, s) in person.items()}
        color = ("#bdc1c5", "#e5e6e9")[j]
        scale = person["0"][2]
        r = max(9, min(125, round(math.dist(pts["11"], pts["12"]) * 0.32 + 18 * scale)))

        def disk(x, y, r, fill):
            draw.ellipse((x - r, y - r, x + r, y + r), fill)

        def limb(i, k, w, pts=pts, r=r, color=color):
            m, n = pts[str(i)], pts[str(k)]
            width = max(6, int(r * w))
            draw.line((m, n), color, width=width)
            disk(*m, width // 2, color)
            disk(*n, width // 2, color)

        draw.polygon([pts[k] for k in ("11", "12", "24", "23")], color)
        for i, k, w in [
            (11, 12, 0.68),
            (23, 24, 0.74),
            (11, 23, 0.56),
            (12, 24, 0.56),
            (23, 25, 0.72),
            (24, 26, 0.72),
            (25, 27, 0.54),
            (26, 28, 0.54),
            (11, 13, 0.48),
            (12, 14, 0.48),
            (13, 15, 0.4),
            (14, 16, 0.4),
        ]:
            limb(i, k, w)
        x, y = pts["0"]
        x = round((x * 2 + pts["7"][0] + pts["8"][0]) / 4)
        draw.ellipse((x - r, y - r * 1.2, x + r, y + r), fill=color)
        disk(*pts["0"], r // 7, "#85898d")
    if scene["prop"]:
        x, y, w, h = scene["prop"]
        draw.rectangle(
            (
                (x - w / 2) * 768,
                (y - h / 2) * 1280,
                (x + w / 2) * 768,
                (y + h / 2) * 1280,
            ),
            fill="#999da1",
            outline="white",
            width=4,
        )
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def instruction(row):
    scene = project(row)

    def xy(v):
        return f"({v[0] * 100:.0f}%, {v[1] * 100:.0f}%)"

    body = (
        "The camera is static, "
        + VIEWS[row["view"]][3]
        + ". Coordinates are percentages from the top left. "
    )
    if all(
        any(0 < person[k][1] < 0.995 and raw[k][3] > 0.5 for k in ("27", "28"))
        for person, raw in zip(scene["people"], row["scene"]["people"])
    ):
        body = (
            "Full-length long shot, both actors from head to toe, shoes on the floor visible. "
            + body
        )
    for i, p in enumerate(scene["people"], 1):
        body += f"<Subject {i}> face centered at {xy(p['0'])}, wrists at {xy(p['15'])} and {xy(p['16'])}. "
    if scene["prop"]:
        body += f"The small prop is centered at {xy(scene['prop'])}. "
    return body + (
        "Freeze the exact stance, expression, gaze, fingers, hands and prop for the entire shot."
        if row["frozen"]
        else "Start in this exact arrangement."
    )


def inject(prompt, row, number):
    if number not in (3, 4) or "subject_definitions:\n" not in prompt:
        raise ValueError("pose_binding")
    pic = f"<Picture {number}>"
    prompt = prompt.replace(
        "\n\nsummary:", f"\n{pic} is a camera and pose diagram.\n\nsummary:", 1
    )
    prompt = prompt.replace(
        "\n\ndetailed_description:",
        f"\n{pic}: reference - Copy only blocking, camera projection, joint positions and prop layout. "
        "The gray silhouettes are placeholders for the two existing actors. Never copy their appearance, clothing, faces or background. "
        "Exactly two people.\n\ndetailed_description:",
        1,
    )
    return prompt.replace(
        "[Shot 1] ",
        f"[Shot 1] Match the projected pose in {pic}. " + instruction(row) + " ",
        1,
    )


def bind(payload, row):
    if (
        not enabled()
        or not valid(row)
        or [b["id"] for b in payload.get("_cast_refs", [])] != row["scene"]["actors"]
    ):
        raise ValueError("pose_binding")
    number = len(payload.get("refs", [])) + len(payload.get("_prop_refs", [])) + 1
    png = guide(row)
    payload["_pose_view"] = {"state": row, "picture": number, "sha256": digest(png)}
    from .h3_prompt import WINDOW

    payload["prompt"] = WINDOW.join(
        inject(part, row, number) for part in payload["prompt"].split(WINDOW)
    )


def append_wire(wire):
    profile = wire.pop("_pose_view")
    png = guide(profile["state"])
    refs = wire["refs"]
    tail = refs.pop() if refs and refs[-1].startswith("data:audio/") else None
    if (
        not enabled()
        or len(refs) + 1 != profile["picture"]
        or profile["picture"] not in (3, 4)
        or digest(png) != profile["sha256"]
        or f"<Picture {len(refs) + 1}> is a camera and pose diagram."
        not in wire["prompt"]
    ):
        raise ValueError("pose_binding")
    refs.append("data:image/png;base64," + base64.b64encode(png).decode())
    if tail:
        refs.append(tail)


def actor_ids(record):
    from . import cast, character_pack

    fields = dict(record["fields"])
    fields.pop("cast_focus", None)
    bound, _ = character_pack.cast_bindings(cast.lead(record), {"fields": fields})
    if (
        not bound
        or len(bound) != 2
        or len(cast.members(cast.lead(record), fields)) != 2
    ):
        raise cast.CommandError("pose_cast")
    if len(fields.get("prop_refs", [])) > 1:
        raise cast.CommandError("prop_limit")
    return [a["id"] for a in bound.values()]


def public(record):
    active = record["fields"].get("pose_view")
    if active:
        return {
            "view": active["view"],
            "frozen": active["frozen"],
            "source": active["scene"]["source"],
        }
    return {"view": None, "frozen": False}


async def change(s, record, view, raw=None, *, interactive=False):
    import asyncio

    from . import camera, cast, director, prop_assets, visuals

    if (not enabled() and view != "clear") or s.performance_mode != "director":
        raise cast.CommandError("pose_disabled")
    fields = dict(record["fields"])
    row = fields.get("pose_view")
    revision, attachment = s.revision, s.attachment
    if view == "clear":
        if not row:
            raise cast.CommandError("pose_missing")
        fields.pop("pose_view")
        fields["camera"] = camera.direct(camera.read(fields), "")
    else:
        ids = actor_ids(record)
        if view in ("upload", "freeze"):
            if view == "freeze":
                tail = director.tail(record)
                if tail:
                    try:
                        if tail.stat().st_size > prop_assets.MAX_BYTES:
                            raise cast.CommandError("invalid_image")
                        raw = tail.read_bytes()
                    except OSError as exc:
                        raise cast.CommandError("pose_input") from exc
                elif not row or record.get("tail"):
                    raise cast.CommandError("pose_missing")
            if raw is not None:
                try:
                    row = await asyncio.to_thread(capture, raw, ids)
                except (ValueError, subprocess.SubprocessError, OSError) as exc:
                    raise cast.CommandError(
                        "pose_people" if str(exc) == "pose_people" else "pose_input"
                    ) from exc
            if row is None:
                raise cast.CommandError("pose_missing")
            row = dict(row, frozen=view == "freeze")
        elif view in VIEWS and row and row["frozen"]:
            row = dict(row, view=view)
        else:
            raise cast.CommandError("pose_missing")
        if row["scene"]["actors"] != ids:
            raise cast.CommandError("pose_cast")
        fields["pose_view"] = row
        fields.pop("cast_focus", None)
        fields["camera"] = camera.direct(camera.read(fields), VIEWS[row["view"]][3])
        if row["frozen"]:
            fields.pop("active_action", None)
            fields.pop("active_action_silent", None)
            if "user_fields" in fields:
                fields["user_fields"] = [
                    k for k in fields["user_fields"] if k != "active_action"
                ]
    if (
        s.closed
        or s.revision != revision
        or s.attachment != attachment
        or director.load(s)["version"] != record["version"]
    ):
        raise cast.CommandError("stale_cast")
    if interactive and (
        s.active_render
        or s.prepared
        or s.preparing
        or s.texts
        or s.pending
        or (s.reply_task and not s.reply_task.done())
    ):
        raise cast.CommandError("prop_busy")
    saved = visuals.clear_tail(s, record, fields=fields, force=True, notify=False, reason='pose')
    s.history_version = saved["version"]
    return {"view": view, "shot_version": saved["version"]}


def direct(shot):
    """Keep the frozen projection authoritative across the planner's camera defaults."""
    from . import camera, director

    fields = shot.get("fields", {})
    row = fields.get("pose_view")
    if not row:
        return shot
    if not enabled() or not valid(row):
        raise ValueError("pose_disabled")
    fields = dict(
        fields, camera=camera.direct(camera.read(fields), VIEWS[row["view"]][3])
    )
    fields.pop("cast_focus", None)
    shot = dict(shot, fields=fields)
    shot.pop("cuts", None)
    if row["frozen"]:
        fields.pop("active_action", None)
        fields.pop("active_action_silent", None)
        if "user_fields" in fields:
            fields["user_fields"] = [
                k for k in fields["user_fields"] if k != "active_action"
            ]
        shot.pop("director_landing", None)
        director.resolve_pose(fields, "", {})
        shot.update(action_mode="stop", hold_still=True, action="", user_action=False)
    return shot
