"""Opt-in operator selections on the existing lens. No model loads here."""

import os
import re
import unicodedata
from contextvars import ContextVar

from . import camera, camera_focus, cast, engine, game_player

origin = ContextVar("camera_origin", default="text")
# A moving preset is consumed on the head. Only its endpoint survives publication.
PRESETS = {
    "default": ("", ""),
    "front": ("front view at eye level", ""),
    "side": ("side view in profile at eye level", ""),
    "back": ("rear view from behind the subjects", ""),
    "high": ("view from above, high angle looking down", ""),
    "low": ("view from below, low angle looking up", ""),
    "push": (
        "closer chest-up framing of the subjects",
        "Smoothly push in toward the subjects",
    ),
    "pull": (
        "wide long shot with the subjects visible head to toe",
        "Smoothly pull back from the subjects",
    ),
    "orbit": (
        "three-quarter side view of the subjects",
        "Orbit right in a short arc around the subjects",
    ),
}
EFFECTS = ("orbit360", "frozen", "bullet", "camera")
FOCUS = {
    **{"focus_" + key: dict(target=key) for key in camera_focus.POINTS},
    **{"dof_" + key: dict(dof=key) for key in camera_focus.DEPTHS},
    "rack_face_hand": dict(rack_from="face", target="hand"),
    "rack_head_feet": dict(rack_from="head", target="feet"),
    "rack_prop_face": dict(rack_from="prop", target="face"),
}
ACTIONS = ("keep", *PRESETS, "freeze", "release", "undo", "reset", *EFFECTS, "off", "rack_off", *FOCUS)
# These are localized command labels. Match a whole utterance, never a quoted line or a shot.
WORDS = {
    "keep": (
        "\u4fdd\u6301\u5f53\u524d\u6784\u56fe", "\u4fdd\u6301\u5f53\u524d", "\u4fdd\u6301\u5f53\u524d\u673a\u4f4d", "\u4e0d\u6362\u673a\u4f4d", "\u6784\u56fe\u4e0d\u53d8",
        "keep current framing", "keep framing", "keep current view",
        "hold current framing", "no camera change",
    ),
    "focus_auto": ("autofocus", "auto focus", "\u81ea\u52a8\u5bf9\u7126"),
    "front": (
        "\u6b63\u9762",
        "\u4ece\u6b63\u9762\u62cd",
        "\u6b63\u9762\u62cd",
        "front view",
    ),
    "side": (
        "\u4fa7\u9762",
        "\u4ece\u4fa7\u9762\u62cd",
        "\u4fa7\u9762\u62cd",
        "\u4fa7\u62cd",
        "side view",
    ),
    "back": (
        "\u80cc\u9762",
        "\u80cc\u9762\u62cd",
        "\u4ece\u80cc\u9762\u62cd",
        "\u4ece\u540e\u9762\u62cd",
        "rear view",
    ),
    "high": ("\u4fef\u62cd", "\u4ece\u4e0a\u9762\u62cd", "high angle"),
    "low": ("\u4ef0\u62cd", "\u4ece\u4e0b\u9762\u62cd", "low angle"),
    "push": (
        "\u63a8\u8fd1",
        "\u63a8\u8fd1\u4e00\u70b9",
        "\u955c\u5934\u63a8\u8fd1",
        "push in",
    ),
    "pull": (
        "\u62c9\u8fdc",
        "\u62c9\u8fdc\u4e00\u70b9",
        "\u955c\u5934\u62c9\u8fdc",
        "pull back",
    ),
    "orbit": ("\u73af\u7ed5", "\u73af\u7ed5\u62cd\u6444", "orbit right"),
    "orbit360": (
        "360\u73af\u7ed5",
        "360\u5ea6\u73af\u7ed5",
        "360\xb0\u73af\u7ed5",
        "\u4e09\u767e\u516d\u5341\u5ea6\u73af\u7ed5",
        "\u5b50\u5f39\u65f6\u95f4360",
        "360 orbit",
    ),
    "freeze": ("\u51bb\u7ed3\u59ff\u52bf", "\u4fdd\u6301\u59ff\u52bf", "freeze pose"),
    "release": (
        "\u89e3\u9664\u51bb\u7ed3",
        "\u89e3\u9664\u59ff\u52bf\u51bb\u7ed3",
        "release pose",
    ),
    "frozen": ("\u65f6\u95f4\u51bb\u7ed3", "\u51bb\u7ed3\u65f6\u95f4", "frozen world"),
    "bullet": (
        "\u5b50\u5f39\u65f6\u95f4",
        "\u52a8\u4f5c\u5b50\u5f39\u65f6\u95f4",
        "bullet time",
    ),
    "camera": ("\u8fd0\u955c\u589e\u5f3a", "camera motion"),
    "default": (
        "\u56de\u5230\u9ed8\u8ba4\u673a\u4f4d",
        "\u9ed8\u8ba4\u673a\u4f4d",
        "default view",
    ),
    "reset": ("\u91cd\u7f6e\u76f8\u673a", "\u76f8\u673a\u91cd\u7f6e", "reset camera"),
    "undo": ("\u64a4\u9500\u673a\u4f4d", "\u64a4\u9500\u76f8\u673a", "undo camera"),
    "off": (
        "\u5173\u95ed\u7279\u6548",
        "\u5173\u95ed\u76f8\u673a\u7279\u6548",
        "effects off",
    ),
}


# Preserve the established director routing for instructions that can also be planned moves.
DIALOGUE_WORDS = {
    **WORDS,
    "side": (*WORDS["side"],
             "turn the camera to the side", "rotate the camera to the side",
             "\u76f8\u673a\u8f6c\u5230\u4fa7\u9762", "\u955c\u5934\u8f6c\u5230\u4fa7\u9762"),
    "push": (*WORDS["push"], "\u62c9\u8fd1", "\u62c9\u8fd1\u4e00\u70b9",
             "zoom in", "zoom in a little", "dolly in"),
    "pull": (*WORDS["pull"], "zoom out", "zoom out a little", "dolly out"),
}


def enabled():
    return os.getenv("H3_CAMERA_CONTROLS") == "1"


def available(session, record=None):
    mode = getattr(session, "performance_mode", None)
    if enabled() and mode == "game" and (record or hasattr(session, "directory")):
        from . import director
        return game_player.occupied((record or director.load(session))["fields"])
    return enabled() and mode in ("dialogue", "director")


def match(session, text, verbatim=False):
    if not verbatim and available(session):
        return intent(text, dialogue=session.performance_mode == "dialogue")


def intent(text, *, dialogue=False):
    if change := camera_focus.parse(text or ""):
        return next((key for key, value in FOCUS.items() if change == value), change)
    value = re.sub(
        r"\s+", "", unicodedata.normalize("NFKC", text or "").casefold()
    ).rstrip("\u3002.!")
    value = re.sub(r"^(?:\u8bf7|\u9ebb\u70e6)?(?:\u5e2e\u6211)?", "", value)
    short = re.sub(r"^(?:\u628a)?(?:\u76f8\u673a|\u955c\u5934)?(?:\u518d)?", "", value)
    return next(
        (
            k
            for k, words in (DIALOGUE_WORDS if dialogue else WORDS).items()
            if any(w.replace(" ", "") in (value, short) for w in words)
        ),
        None,
    )


def blank():
    return {
        "preset": None,
        "queued": False,
        "frozen": False,
        "effect": None,
        "source": "default",
    }


def valid(state, *, history=True):
    if not isinstance(state, dict):
        return False
    current = state.copy()
    if "focus" in current and not camera_focus.valid(current.pop("focus")):
        return False
    if "undo" in current and (
        not history or not valid(current.pop("undo"), history=False)
    ):
        return False
    return (
        current.keys() == blank().keys()
        and current["preset"] in (None, *PRESETS)
        and type(current["queued"]) is bool
        and (not current["queued"] or current["preset"] is not None)
        and type(current["frozen"]) is bool
        and current["effect"] in (None, *EFFECTS)
        and current["source"] in ("default", "panel", "text", "voice")
    )


def public(record):
    fields = record["fields"]
    lens = camera.read(fields)
    state = lens.get("panel", blank()).copy()
    undo = "undo" in state
    state.pop("undo", None)
    pose = fields.get("pose_view")
    blocked = {}
    if pose:
        blocked.update(
            dict.fromkeys(
                (*PRESETS, *FOCUS, "focus", "rack_off", "freeze", "release", "reset", "undo"), "camera_pose"
            )
        )
    if not undo:
        blocked["undo"] = "camera_history"
    if engine.REF2VA:
        blocked.update(dict.fromkeys(EFFECTS, "camera_model"))
    state["focus_pending"] = "focus" in state
    state.setdefault("focus", lens.get("focus", camera_focus.AUTO))
    if game_player.occupied(fields):
        state["vehicle"] = fields["vehicle"]
    state["subject"] = None if game_player.hidden(fields) else fields.get("cast_focus")
    return dict(
        **state,
        selected=state["preset"] if state["queued"] else "keep",
        version=record["version"],
        current=camera.effective_view(fields),
        can_undo=undo,
        guide=bool(pose),
        guide_frozen=bool(pose and pose["frozen"]),
        model="ref2va" if engine.REF2VA else "fl2va",
        blocked=blocked,
        offline_only=list(EFFECTS),
        executable=state["effect"] is None,
        default_view=not lens.get("locked") and not lens.get("target"),
    )


def preview(s, record, action, source):
    """Validate and stage only panel edits, without claiming the current render version."""
    change = action if isinstance(action, dict) else FOCUS.get(action)
    if isinstance(action, dict):
        action = "focus"
    if not available(s, record) or (action not in ACTIONS and not change):
        raise cast.CommandError("invalid_command")
    reason = public(record)["blocked"].get(action)
    if reason:
        raise cast.CommandError(reason)
    fields = record["fields"]
    lens = camera.read(fields)
    state = lens.get("panel", blank()).copy()
    state.pop("undo", None)
    # Re-selecting the active choice must also preserve the previous undo entry.
    selected = state["preset"] if state["queued"] else "keep"
    if action == selected:
        return action, None
    if action == "undo":
        state = lens["panel"]["undo"]
    else:
        state = dict(state, undo=state, source=source)
        if change or action == "rack_off":
            current = state.get("focus", lens.get("focus", camera_focus.AUTO))
            state["focus"] = camera_focus.merge(current, change or dict(target=current["target"]))
        elif action == "keep":
            state.update(preset=None, queued=False)
        elif action in PRESETS:
            state.update(preset=action, queued=True)
        elif action == "reset":
            state["focus"] = camera_focus.AUTO.copy()
            state.update(preset="default", queued=True, frozen=False, effect=None)
        elif action in ("freeze", "release"):
            state["frozen"] = action == "freeze"
            if action == "release" and state["effect"] == "frozen":
                state["effect"] = None
        else:
            state["effect"] = None if action == "off" else action
    return action, state


def save(s, record, state):
    from . import director

    # Bind the panel to the latest published lens and tail, including an in-flight reply.
    fields = record["fields"]
    fields = dict(fields, camera=dict(camera.read(fields), panel=state))
    saved = director.commit(s, record["version"], record["preset"], fields,
                            director.tail(record), record.get("guest"))
    if getattr(s, "anchor_version", None) == record["version"]:
        s.anchor_version = saved["version"]
    if s.history_version == record["version"]:
        s.history_version = saved["version"]
    return saved


def change(s, record, action, source):
    action, state = preview(s, record, action, source)
    saved = save(s, record, state) if state else record
    return {
        "action": action,
        "shot_version": saved["version"],
        "offline": action in EFFECTS,
    }


def archive(payload, shot, version):
    """Record the actual per-window route alongside the settled selection."""
    fields = shot["fields"]
    lens = camera.read(fields)
    if enabled() and "panel" in lens:
        payload["_camera_control"] = dict(
            public({"fields": fields, "version": version}),
            path=lens.get("path"),
            live_effect=None,
        )


def apply(shot):
    """Project a queued preset only on a directed head, never on idle or redraw."""
    fields = shot["fields"]
    lens = camera.read(fields)
    panel = lens.get("panel")
    if not enabled() or not panel or fields.get("pose_view"):
        return shot
    state = {k: v for k, v in panel.items() if k != "undo"}
    if state["queued"]:
        target, path = PRESETS[state["preset"]]
        previous = lens.get("focus")
        lens = camera.frame(fields, target, path)
        if previous and not target:
            lens["focus"] = previous
        state["queued"] = False
        shot["explicit_fields"] = sorted(
            set(shot.get("explicit_fields", ())) | {"framing"}
        )
        if state["preset"] == "default":
            shot["camera_reset"] = True
        elif not path:
            shot["camera_cut"] = True
        if engine.REF2VA:
            owners = set(fields.get("user_fields", ()))
            if target:
                owners.add("camera")
            else:
                owners.discard("camera")
            fields["user_fields"] = sorted(owners)
    if pending := state.pop("focus", None):
        lens = camera_focus.apply(lens, pending)
    fields["camera"] = dict(lens, panel=state)
    if state["frozen"]:
        fields.pop("active_action", None)
        fields.pop("active_action_silent", None)
        if "user_fields" in fields:
            fields["user_fields"] = [
                key for key in fields["user_fields"] if key != "active_action"
            ]
        shot.pop("director_landing", None)
        shot.update(action_mode="stop", hold_still=True, action="", user_action=False)
    return shot
