"""Fit one spoken answer into separately published native H3 windows."""
import re
import unicodedata
from typing import Literal, get_args
from . import camera

# Mandarin syllables, decimal digits and approximate English word syllables.
# Long dialogue delivers 119/24 s. Budget in whole frames, retaining seven
# for breath and decoder priming. Sub-frame rounding must not add a window.
LIMIT = (119 - 7) / 24
MAX_CHARS = 30
PAUSE = "，、：；,;:"
STOP = "。！？.!?…"
CLOSING = "”’）】》」』)]"
OPENING = "“‘（【《「『(["
SMALL_KANA = 'ゃゅょぁぃぅぇぉャュョァィゥェォ'
TOKEN = re.compile(r"[A-Za-z]+(?:['-][A-Za-z]+)*|.", re.S)


def char_limit(code):
    # English needs more characters per syllable. The time budget never changes.
    return 80 if code.startswith('en') else MAX_CHARS


def timing_hint(message, code='zh'):
    """Budget hint only. A duration mentioned in a question need not be a request."""
    # These are durations, never language selectors.
    numbers = {'ten':'10','fifteen':'15','twenty':'20','thirty':'30','forty':'40','sixty':'60'}
    match = re.search(r'(\d+|[一二两三四五六七八九十]{1,3}|\b(?:ten|fifteen|twenty|thirty|forty|sixty)\b)[\s-]*(分钟|秒|分間?|초|분|minutes?\b|seconds?\b)', message.lower())
    if not match:
        return None
    amount, unit = match.groups()
    digits = '零一二三四五六七八九'
    amount = numbers.get(amount,amount).replace('两','二')
    if amount.isdecimal():
        if len(amount)>3:return None
        value = int(amount)
    elif amount in digits and len(amount)==1:
        value = digits.index(amount)
    elif re.fullmatch('[一二三四五六七八九]?十[一二三四五六七八九]?',amount):
        tens, ones = amount.split('十')
        value = digits.index(tens or '一')*10+digits.index(ones or '零')
    else:
        return None
    seconds = value*(60 if unit in ('分钟','分','分間','분') or unit.startswith('minute') else 1)
    if not 10<=seconds<=300:return None
    count = round(seconds/5)
    # The target language is decided in the same plan as the timing slots.
    return dict(if_requested_seconds=seconds, total_windows=count,
                instruction='同一镜头指定时长必须写下列 reply 对象，严格每格一句，所有格子合起来才是一个回答。'
                            '包括标点，中文和方言17至19字，日语和韩语13至16字，英文8至10个单词。'
                            '唱歌时每格英文4至5个词，其他语言7至9字。用完格子，末格收尾。'
                            '不同动作的多个镜头分别用字符串，合计符合要求。',
                reply={f's{i+1:02d}':'line' if i<count-1 else 'ending' for i in range(count)})


def estimate(text, *, singing=False, code='zh'):
    # Leave room for held vowels within the same native video window.
    syllable = .44 if singing else .22
    seconds = 0.
    # The release margin already covers a final punctuation pause. Charging
    # it again can allocate a second five-second window for a single word.
    for token in TOKEN.findall(text.rstrip(STOP + PAUSE + CLOSING)):
        if token in STOP:
            seconds += .22
        elif token in PAUSE or token == '\n':
            seconds += .13
        elif token.isspace() or token in CLOSING + OPENING + '"':
            continue
        elif token[0].isascii() and token[0].isalpha():
            seconds += syllable * max(1, len(re.findall('[aeiouy]+', token.lower())))
        elif code == 'ja' and not singing:
            # Approximate Japanese morae within the same frame budget. Contracted
            # kana share the preceding beat, kanji often have longer readings.
            if token in SMALL_KANA:
                continue
            seconds += .15 if 'ぁ' <= token <= 'ヿ' else .25
        else:
            seconds += syllable
    return round(seconds, 3)


def boundary(text, i, code='zh'):
    if i == len(text):
        return 0
    left, right = text[i-1], text[i]
    if right in PAUSE + STOP + CLOSING or left in OPENING:
        return 50
    if left in STOP + CLOSING:
        return 0
    if left in PAUSE or left.isspace():
        return .35
    if left.isascii() and left.isalnum() and right.isascii() and right.isalnum():
        return 45
    if code == 'ja':
        if '一' <= left <= '鿿' and '一' <= right <= '鿿':
            return 20  # Avoid splitting kanji compounds.
        if left in 'はをがにでとへも':
            return 3
    if text.startswith(('然后', '可是', '因为', '所以', '后来', '于是', '但是', '接着'), i):
        return 2
    return 8


def split(text, windows=0, *, singing=False, code='zh'):
    """Minimize awkward cuts and very short tails globally. Never drop text."""
    if '<' in text or '||' in text:
        raise ValueError('台词不能包含标签或分窗符')
    duration = estimate(text, singing=singing, code=code)
    limit = char_limit(code)
    if len(text) <= limit and duration <= LIMIT and (windows<=1 or duration<windows*2.8):
        return [text]
    # Precompute legal edges once. Prefer the planned duration when it can
    # fit the full text. Never pad, omit words or change a shot to force a fit.
    edges = [[] for _ in range(len(text)+1)]
    for end in range(1, len(text)+1):
        if code == 'ja' and end < len(text) and (text[end] in SMALL_KANA + 'ーっッ' or text[end-1] in 'っッ'):
            continue
        penalty = boundary(text, end, code)
        if code.startswith('en') and end < len(text) and (penalty == 45 or text[end-1] in "'’-" or text[end] in "'’-"):
            continue
        for start in range(end-1, max(-1, end-limit-1), -1):
            part = text[start:end]
            seconds = estimate(part, singing=singing, code=code)
            if seconds > LIMIT:
                break
            if not part.strip(PAUSE + STOP + CLOSING + OPENING + ' \n\t'):
                continue
            edges[end].append((start, 1.5 + (4.15-seconds)**2 + penalty))

    def step(previous, current):
        for end, options in enumerate(edges):
            for start, cost in options:
                if start in previous:
                    total = previous[start][0]+cost
                    if end not in current or current[end][0]>total:
                        current[end] = (total,start)

    best = {0:(0.,0)}
    step(best,best)
    if len(text) not in best:
        raise ValueError('请用有实际读音的短句，减少连续符号')
    layers = [{0:(0.,0)}]
    if 1 < windows <= min(80,duration/2.8):
        for _ in range(windows):
            layer = {}
            step(layers[-1],layer)
            layers.append(layer)
    # Prefer an extra natural phrase over multiple forced mid-word cuts.
    constrained = len(text) in layers[-1] and layers[-1][len(text)][0]<=best[len(text)][0]+6
    parts = []
    end = len(text)
    while end:
        start = (layers.pop() if constrained else best)[end][1]
        parts.append(text[start:end])
        end = start
    return parts[::-1]


NATURAL_SEGMENTS = """
For ordinary untimed speech write shots[].reply as an array, one string per fixed five-second window.
Never put the whole long answer into one string or array item. Plan short complete sentences as you
write the answer, typically 15–20 spoken syllables per item at normal pace. Give each item a complete
sentence or several short sentences that fit together. A sentence can end early and leave a pause.
After a complete sentence, add another sentence only when it fits in full.
Split an oversized sentence only at a clause or natural pause. Keep words intact and combine short
items when they fit whole. Use as many items as the content needs. Include all punctuation, spaces
and paragraph breaks inside the strings, so joining with an empty separator gives the exact answer.
For languages that space sentences, keep the separator inside the array item itself, for example
["The soil was still wet.", " A snail crossed the path."] with a leading space on the second item.
This is speech segmentation inside a shot, independent of scene and camera changes.
Use a string for exact wording, a brief greeting or an empty reply. Singing and cutscene rules still
apply. For an explicitly requested duration, divide
requested_seconds by five for the line count and use the exact reply keys in timing_hint when present.
Otherwise use an array of connected five-second lines for long timed replies.
"""


def _word_character(char):
    return char in "'’-" or (char.isalnum() and unicodedata.east_asian_width(char) not in ('W', 'F'))


def _natural_boundary(text, index, preferred):
    left, right = text[index - 1], text[index]
    if _word_character(left) and _word_character(right):
        return None
    if (left == '.' and index not in preferred and index > 1
            and _word_character(text[index - 2]) and _word_character(right)):
        return None
    if right in PAUSE + STOP + CLOSING or left in OPENING or unicodedata.combining(right):
        return None
    # Keep the whitespace untouched, wherever the planner put it.
    prefix = text[:index].rstrip()
    if '\n' in text[len(prefix):index] or prefix.rstrip(CLOSING + '"').endswith(tuple(STOP)):
        return 0 if index in preferred else .1
    if index in preferred:
        return .25
    if prefix.rstrip(CLOSING + '"').endswith(tuple(PAUSE)):
        return 1.5
    return 10 if left.isspace() or right.isspace() else 24


def reply_slices(lines):
    """Repair a missing sentence separator in legacy or unconforming arrays."""
    result = []
    for line in lines:
        prior = result[-1] if result else ''
        if (prior.rstrip(CLOSING + '"').endswith(('.', '!', '?', ',', ';', ':'))
                and line and line[0].isalpha() and _word_character(line[0])):
            line = ' ' + line
        result.append(line)
    return result


def natural_windows(text, segments, *, code='zh'):
    """Keep exact slices of speech and use local boundaries to repair poor fits."""
    if not text.strip():
        return ['']
    limit = char_limit(code)
    preferred = set()
    offset = 0
    for segment in segments:
        offset += len(segment)
        preferred.add(offset)

    # Use global costs so an oversized clause can borrow room on either side.
    # A complete, fitting sentence can leave a pause without forcing a word cut.
    size = len(text)
    boundaries = [(index, _natural_boundary(text, index, preferred)) for index in range(1, size)]
    boundaries.append((size, 0))
    if segments and all(len(part) <= limit and 2.5 <= estimate(part.strip(), code=code) <= LIMIT
                        for part in segments) and all(boundaries[index - 1][1] is not None for index in preferred):
        return segments
    # Try sentence and clause edges first, then word and unspaced text edges.
    # Only an impossible token or punctuation run can need the last pass.
    for max_penalty in (1.5, 24, 100):
        best = {0: (0., 0)}
        sentence_end = 0
        for end, penalty in boundaries:
            if penalty in (0, .1):
                sentence_end = end
            penalty = 100 if penalty is None else penalty
            if penalty > max_penalty:
                continue
            for start in range(max(0, end - limit), end):
                if start not in best:
                    continue
                part = text[start:end].strip()
                if not part:
                    continue
                seconds = estimate(part, code=code)
                if seconds > LIMIT:
                    continue
                cost = best[start][0] + 1 + .35 * (4.15 - seconds)**2 + 4 * max(0, 2.5 - seconds)**2 + penalty
                if (penalty > .1 and start < sentence_end < end
                        and estimate(text[start:sentence_end].strip(), code=code) >= 1.4):
                    cost += 12  # Leave the pause instead of borrowing part of the next sentence.
                if end not in best or cost < best[end][0]:
                    best[end] = cost, start
        if size in best:
            parts = []
            end = size
            while end:
                start = best[end][1]
                parts.append(text[start:end])
                end = start
            return parts[::-1]
    # A whitespace run longer than a whole text slot cannot be spoken on its own.
    # Preserve the words and continue through the existing text splitter.
    return split(re.sub(r'\s{' + str(limit) + r',}', ' ', text), code=code)


def compact_windows(parts):
    """At most one underfilled continuation per four windows, never adjacent."""
    choices=[]
    for i,part in enumerate(parts):
        shot=part['shot']
        if (0<i<len(parts)-1 and 0<part.get('estimated_s',0)<=3.25 and not shot.get('natural_window')
                and shot.get('vocal','speech')=='speech'
                and shot['action_mode']=='keep' and not shot['action']
                and not shot['changed'] and not camera.directed(shot) and 'pose' not in shot.get('edits', {})):
            choices.append((part['estimated_s'],i))
    selected=set()
    for _,i in sorted(choices):
        if len(selected)>=len(parts)//4:break
        if all(abs(i-j)>=3 for j in selected):
            selected.add(i)
    return selected


# One visual beat per spoken shot. Never interpolate model prose into H3.
EXPRESSIONS = {
    'delight': 'The eyes brighten on the first words, then the cheeks lift into a small smile that softens at the end.',
    'surprise': 'The shot opens with raised brows and slightly wider eyes. '
                'The brows settle within the first second as the eyes soften.',
    'puzzlement': 'The eyes focus as the inner brows draw together. A slight squint eases as the question ends.',
    'teasing': 'One eyebrow rises while the other stays still. The brow relaxes into a hint of a smile.',
    'empathy': 'The inner brows lift slightly and the eyes soften.',
    'thought': 'The gaze dips briefly under relaxed brows, then returns to the listener as the eyes soften.',
    'refusal': 'The gaze steadies and the chin dips slightly on the emphasis.',
    'comfort': 'The eyes soften with one small reassuring nod.',
}

ExpressionTier = Literal['reserved', 'natural', 'expressive']
EXPRESSION_TIERS = get_args(ExpressionTier)

_RESERVED = {
    'delight': 'delighted micro expressions as the eyes crinkle softly and the cheeks barely lift',
    'surprise': 'surprised micro expressions as the eyes open a fraction and the brows barely lift',
    'puzzlement': 'puzzled micro expressions as the gaze focuses and the inner brows draw slightly together',
    'teasing': 'playful micro expressions as the gaze steadies and a hint of a smile reaches the eyes',
    'empathy': 'sympathetic micro expressions as the eyes soften beneath relaxed brows',
    'thought': 'thoughtful micro expressions as the gaze lowers a fraction and returns',
    'refusal': 'resolute micro expressions as the gaze briefly steadies',
    'comfort': 'reassuring micro expressions as the eyes soften slightly',
}

_EXPRESSIVE = {
    'delight': 'The eyes brighten and the cheeks lift into a warm smile. A small nod settles as the smile softens.',
    'surprise': 'Both brows lift as the eyes open wider on the first word. '
                'The brows settle within a second and a slight head tilt eases.',
    'puzzlement': 'The eyes focus and the inner brows draw together with a small questioning tilt. '
                  'The brows relax as the head straightens.',
    'teasing': 'One brow lifts higher than the other. A slight head tilt settles as a playful smile reaches the eyes.',
    'empathy': 'The inner brows rise in concern on the first words, then the eyes soften with a small nod.',
    'thought': 'The gaze drops with a small chin dip. The eyes lift back to the listener as the brows relax.',
    'refusal': 'The gaze firms on the first words, then the brows lower with a small decisive chin dip.',
    'comfort': 'The eyes soften on the first words, then a warm smile follows with a gentle nod.',
}


def expression_cue(name, tier='natural'):
    if name not in EXPRESSIONS:
        return ''
    if tier == 'reserved':
        return ('The head stays level and still. Subdued, nearly neutral delivery with only faint '
                f'{_RESERVED[name]} on the first words, then relax.')
    if tier == 'expressive':
        return _EXPRESSIVE[name]
    return EXPRESSIONS[name]


def continuation(fields):
    # Retain the effective state, never repeat a change, camera path or one-off.
    return dict(fields=camera.settled(fields), action='', action_mode='keep',
                conflicts_active=False, changed=False, reset=False, edits={})
