"""Ground director boundaries in the current instruction, never in invented staging."""
import re

from . import staging

GUIDE = """
Director continuity has highest priority after explicit user instructions. Every beat continues
from the last published frame, including across takes. Keep camera position, framing, angle, focus,
set, light, identity, wardrobe and grade exactly as seen unless specifically directed to change them.
For walking forward, drawing a sword or speaking, keep world.op=keep, reset=false, actor_frame=keep,
camera and camera_source empty. Write movement in action, never rebuild the scene or widen to fit
a performer. A character moving in depth changes their apparent size, not the lens. Pose, light,
style or prop edits affect only the requested property. An offstage assignment is not an entrance.
A pan, push, tilt or orbit starts at the current frame. Cut only on a requested new shot, relocation,
reset, recast or real discontinuity. Copy the actual shot change cue in camera_source.
"""

_CUT = re.compile(
    r'(?:^|[,;.!?\n\u3002\uff0c\uff1b\uff01]|\u7136\u540e)\s*(?:\u8bf7|\u518d|\u76f4\u63a5|\u7acb\u5373|\u7acb\u523b)*'
    r'(?:\u786c\u5207|\u5207(?:\u6362)?(?:\u5230)?(?:\u65b0)?\u955c\u5934|'
    r'\u6362(?:\u4e2a)?(?:\u65b0)?\u955c\u5934|\u65b0\u955c\u5934|\u5207(?:\u6362)?\u5230[^,.\uff0c]{0,12}\u673a\u4f4d|'
    r'(?:(?:please|then|directly) )*(?:(?:hard|jump|smash)[- ]cut\b|cut to\b|(?:a )?new shot\b|change shots?\b))', re.I)
_TRAVEL = re.compile(
    r'\b(?:enter\w*|teleport\w*|relocat\w*|arriv\w*|travel\w*|scene|location|setting|backdrop|background|'
    r'world|set in|now in|at the|inside|outside|into|to (?:the |a )?(?!camera|lens|lead|him|her|me\b)\w+)\b|'
    r'\u573a\u666f|\u80cc\u666f|\u5730\u70b9|\u4e16\u754c|\u77ac\u79fb|\u7a7f\u8d8a|\u4f20\u9001|\u8fdb\u5165|'
    r'\u6765\u5230|\u8d70\u8fdb|\u8fdb\u5230|\u5207\u6362\u5230|\u6362\u5230|\u79bb\u5f00|\u8d70\u5230|\u8f6c\u573a', re.I)
_ACTION = re.compile(
    r'\b(?:walk\w*|run\w*|step\w*|move\w*|draw\w*|unsheath\w*|turn\w*|smil\w*|wave\w*|'
    r'raise\w*|nod\w*|stand\w*|sit\w*|dance\w*|say\w*|speak\w*|pose\w*)\b|'
    r'[\u8d70\u8dd1\u8df3\u6325\u7b11\u5750\u8bf4\u8bb2\u5531\u62d4]|\u62bd\u51fa|\u4e3e\u8d77|'
    r'\u70b9\u5934|\u8f6c\u8eab|\u6298\u8fd4|\u524d\u8fdb|\u540e\u9000|\u59ff\u52bf', re.I)
_LOOK = re.compile(
    r'\b(?:wear\w*|put on|take off|dress\w*|outfit|clothes|costume|hair|hat|glasses|lighting|light\w*|'
    r'color|style|grade|weather|night|daytime|rain\w*|reset|transform\w*|change|switch)\b|'
    r'[\u7a7f\u6234\u8131\u6362\u8863\u5e3d\u88d9\u5149\u706f\u8272\u96e8\u96ea]|\u53d1\u578b|\u91cd\u7f6e|'
    r'\u98ce\u683c|\u5929\u6c14|\u53d8\u6210|\u591c\u665a|\u767d\u5929|\u773c\u955c', re.I)


_EDIT = re.compile(
    r'\b(?:lit|lighting|relight|dim|brighten|color grading|grade|style|filter|exposure|contrast|saturation)\b|'
    r'\u5149\u7ebf|\u706f\u5149|\u6253\u5149|\u8c03\u8272|\u8272\u8c03|\u66dd\u5149|\u98ce\u683c|\u6ee4\u955c', re.I)
_JUMP = re.compile(r'\b(?:teleport\w*|instantly relocate\w*)\b|\u77ac\u79fb|\u4f20\u9001', re.I)


def teleport(source):
    return bool(_JUMP.search(source) and not re.search(
        r'\b(?:not|no|never|without)\b|\u4e0d|\u522b|[?\uff1f]', source, re.I))


def cut(message):
    return bool(_CUT.search(staging.unquoted(message)))


def movement(message):
    source = staging.unquoted(message)
    return bool(_ACTION.search(source) and not (_TRAVEL.search(source) or _LOOK.search(source) or _CUT.search(source)))


def guard(data, message, *, camera):
    """Reject unrequested changes to the set while retaining motion and local props."""
    if not message or not isinstance(data.get('shots'), list):
        return
    source = staging.unquoted(message)
    action_only = movement(message)
    local_edit = _EDIT.search(source) and not (_TRAVEL.search(source) or _CUT.search(source))
    world = data.get('world', {})
    if not isinstance(world, dict):
        return
    if action_only or (local_edit and world.get('op') != 'style'):
        data['world'] = dict(op='keep')
    if not (action_only or local_edit) or data.get('world', {}).get('op', 'keep') != 'keep':
        return
    for item in data['shots']:
        if not isinstance(item, dict) or not isinstance(item.get('changes'), list):
            continue
        item['reset'] = False
        if not camera:
            item['camera'] = ''
            for k in ('camera_source', 'cuts', 'focus'):
                item.pop(k, None)
            if 'actor_frame' in item and not re.search(
                    r'\b[MF][12]\b|[\u7537\u5973][\u4e00\u4e8c12]|\u4e24\u4eba|\u53cc\u4eba|\bboth\b', source, re.I):
                item['actor_frame'] = 'keep'
        changes = []
        for edit in item['changes']:
            if not isinstance(edit, dict) or 'field' not in edit:
                return  # Leave structural errors to the normal plan validator.
            field = edit['field']
            if field == 'scene' or (field == 'framing' and not camera):
                continue
            if action_only and not camera and field in (
                    'lighting', 'style', 'color_grade', 'time_of_day', 'ambient_light', 'weather',
                    'outfit', 'hat', 'eyewear', 'accessories'):
                continue
            changes.append(edit)
        item['changes'] = changes
        if 'explicit_fields' in item:
            kept = {e['field'] for e in changes}
            item['explicit_fields'] = [k for k in item['explicit_fields'] if k in kept]
