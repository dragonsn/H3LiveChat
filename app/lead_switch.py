"""Whole-turn lead commands shared by the message and microphone entry points."""
import re


# Only a standalone imperative or polite request owns the turn. The ordinary
# planner still owns descriptions, questions, quotations and combined shots.
_ZH = re.compile(
    r'(?:\u8bf7\u4f60?|\u9ebb\u70e6\u4f60?)?[\uff0c, ]*(?:\u4f60)?(?:\u53ef\u4ee5|\u80fd\u4e0d\u80fd|\u80fd\u5426|\u53ef\u4e0d\u53ef\u4ee5|\u80fd)?(?:\u5e2e\u6211|\u7ed9\u6211)?'
    r'(?:[\uff0c, ]*(?:(?:\u628a|\u5c06)?(?:\u4e3b\u89d2|\u89d2\u8272)[\uff0c, ]*'
    r'(?:\u5207\u6362|\u5207|\u6362|\u6539)(?:\u4e00\u4e0b)?(?:\u6210|\u5230|\u4e3a)'
    r'|\u53d8\u6210|\u6210\u4e3a|\u626e\u6f14|\u6539\u6f14)'
    r'|(?:\u8ba9\u6211|\u6211\u8981)\u53d8\u6210|(?P<next>\u63a5\u4e0b\u6765[\uff0c, ]*\u7531))'
    r'[\uff1a:,\uff0c ]*(?P<name>.+?)'
    r'(?:[\uff0c, ]*(?:\u5427|\u597d\u5417|\u4e00\u4e0b|\u597d\u4e0d\u597d|\u53ef\u4ee5\u5417|\u884c\u5417|\u5417))?')
_EN = re.compile(
    r'(?:(?:can|could|would) +you +|please[, ]+)?(?:please +)?'
    r'(?P<verb>(?:switch|change) +(?:the +)?(?:character|role|lead) +to|become|be|recast +as)'
    r'[ ,:\uff0c\uff1a]+(?P<name>.+?)(?:[, ]+please)?', re.I)
_NAME = re.compile(r"\w+(?:[ .\u00b7'\u2019\-]+\w+)*")
# These are other command operands, even when recognized in title case.
_SETTING = re.compile(
    r'(?:(?:\u7f8e\u5f0f|\u82f1\u5f0f|\u6807\u51c6)?(?:\u82f1\u8bed|\u82f1\u6587|\u4e2d\u6587|\u6c49\u8bed|\u666e\u901a\u8bdd|\u65e5\u8bed|\u65e5\u6587|\u97e9\u8bed|\u97e9\u6587|\u7ca4\u8bed|\u56db\u5ddd\u8bdd|\u4e1c\u5317\u8bdd)(?:\u8bf4\u8bdd|\u56de\u7b54)?'
    r'|(?:\u5bfc\u6f14|\u6e38\u620f|\u5bf9\u8bdd|\u5168\u5c4f|\u8bed\u97f3|\u6587\u5b57)(?:\u6a21\u5f0f)?|(?:\u7537|\u5973)[\u4e00\u4e8c12]\u53f7?|(?:\u4e2d|\u8fdc|\u8fd1|\u5168)\u666f|\u7279\u5199'
    r'|[\u4e0a\u4e0b\u524d\u540e]\u4e00?[\u6bb5\u4e2a\u5e55\u9996]|[\u4e0a\u4e0b\u5de6\u53f3\u524d\u540e][\u8fb9\u9762\u4fa7]?|.*(?:\u8272|\u4e00\u70b9|\u4e00\u4e9b)'
    r'|[\u4f60\u6211\u4ed6\u5979\u5b83](?:\u4eec|\u81ea\u5df1)?|[\u6625\u590f\u79cb\u51ac]\u5929|\u767d\u5929|\u665a\u4e0a'
    r'|(?:american |british )?(?:english|chinese|mandarin|japanese|korean|cantonese|sichuanese)'
    r'|(?:dialogue|director|game|voice|text|fullscreen)(?: mode)?|(?:.* )?(?:camera|angle|shot|view|mode|language)'
    r'|.*(?:seconds?|fps)|(?:black|white|red|green|blue|yellow)|(?:the )?(?:next|previous) .+)', re.I)
_DESCRIPTION = re.compile(
    r'^(?:an? |the |my |your |our |this |that |more |less |not |someone |very |so |too |'
    r'\u4e00[\u4e2a\u4f4d\u53ea\u4ef6\u6761\u5957]|\u53e6\u5916?\u4e00\u4e2a|\u5982\u679c|\u4eca\u5929|\u660e\u5929|\u4e0d\u8981|\u4ec0\u4e48|\u54ea\u4e2a|\u8c01|\u600e\u4e48|\u6bd4\u5982|\u4ee5\u540e)'
    r'|(?:\u7684|\u662f\u8c01|\u600e\u4e48\u6837|\u5982\u4f55|\u4f1a\u600e\u6837|\u4f1a\u600e\u4e48|\u4f1a\u4e0d\u4f1a|\u4f1a\u53d1\u751f|\u662f\u4ec0\u4e48|\u884c\u4e0d\u884c|\u4e3a\u4ec0\u4e48|\u7136\u540e|\u518d\u8bf4|\u5e76\u4e14|\u4e4b\u540e|\u53f0\u8bcd|\u7ffb\u8bd1|'
    r'\u955c\u5934|\u89c6\u89d2|\u80cc\u666f|\u573a\u666f|\u8863\u670d|\u5916\u5957|\u88d9\u5b50|\u989c\u8272|\u53d1\u578b|\u6a21\u5f0f|\u8bed\u97f3|\u58f0\u97f3|\u79d2\u949f?|\u5206\u949f)|(?:\u5462|\u5417|\u53ef\u4e0d\u53ef\u4ee5)$'
    r'|(?:^| )(?:if|when|and|then|or|instead of|without|after|tomorrow|later|for|to|in|like|is|will|would|'
    r'please|yourself|me|you|him|her|them|quiet|nice|careful|honest|patient|kind|sure|quick|shorter|louder|faster)(?: |$)', re.I)


# Detect requests for a planner decision, never a person by the shape of the operand.
_GENERIC = re.compile(
    r'(?<!\u4e3b\u89d2)(?<!\u89d2\u8272)(?:\u5207\u6362|\u5207|\u6362|\u6539)(?:\u4e00\u4e0b)?(?:\u6210|\u5230|\u4e3a)'
    r'|\u5207\u6362|\u8fdb\u5165[^!?.,\n]{1,100}(?:\u4e16\u754c|\u6e38\u620f)'
    r'|\b(?:(?:switch|change)\s+(?:to|into)\b|make it\b'
    r'|enter\s+(?:the\s+)?(?:world|game)\b)', re.I)
_NON_PERSON = re.compile(
    r'\u98ce\u683c|\u753b\u98ce|\u4e16\u754c|\u573a\u666f|\u6e38\u620f|\u7535\u5f71|\u955c\u5934|\u673a\u4f4d|\u4fa7\u9762|\u7279\u5199'
    r'|\b(?:style|scene|setting|world|game|camera|view|shot|film noir|close-up)\b', re.I)


def identity_turn(text):
    """Return a possible assignment operand, an empty string for a question, or None."""
    line = re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])', '', text.strip())
    if re.match(r'^(?:who are you\b|are you\b|\u4f60\u662f\u4e0d\u662f)', line, re.I):
        return ''
    match = re.fullmatch(r'(?:\u4f60(?:\u5c31)?\u662f\s*|you\s+are\s+)(.+)', line, re.I)
    if not match:
        return None
    name = match[1].strip(' .!\u3002\uff01')
    if re.search(r'[?\uff1f]$|[\u5417\u5462\u4e48\u561b\u5427]$|\u8c01|\u54ea\u4f4d|^(?:not\b|\u4e0d)', name, re.I):
        return ''
    if re.search(r'[,;:\uff0c\u3002\uff1b\n]', name) or len(name) > 120:
        return None
    return name


def requires_classification(text):
    if not isinstance(text, str):
        return False
    line = re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])', '', text)
    line = re.sub(r'(\u4e3b\u89d2|\u89d2\u8272)[\uff0c, ]+', r'\1', line)
    if identity_turn(line) is not None or _GENERIC.search(line):
        return True
    # An explicit recast may be followed by a separate shot description.
    command = _ZH.fullmatch(line) or _EN.fullmatch(line)
    return bool(command and _NON_PERSON.search(re.split(r'[,;.!?\uff0c\u3002\uff1b]', command['name'], 1)[0]))


def known_assignment(text):
    """Allow ASR-added punctuation only on a standalone, exact catalogue assignment."""
    if not isinstance(text, str):
        return None
    line = text.strip()
    if line.startswith('\u4f60'):
        line = line.rstrip('?\uff1f')
    name = identity_turn(line)
    if not name or _NON_PERSON.search(name):
        return None
    from . import cast
    try:
        cast.lookup(name)
    except cast.CommandError as exc:
        if exc.code != 'missing_pack':
            return None
    return name


def self_assignment(text):
    return bool(identity_turn(text.rstrip('?\uff1f')) or re.search(r'\u53d8\u6210|\u6210\u4e3a|\bbecome\b', text, re.I))


def voice_request(text):
    """Keep identity questions in normal turn-taking, including buffered game speech."""
    if known_assignment(text):
        return True
    if not isinstance(text, str) or identity_turn(text) == '':
        return False
    return bool(match(text) or requires_classification(text))


def match(text):
    if not isinstance(text, str) or not text or len(text) > 256 or '\n' in text.strip():
        return None
    line = re.sub(r'\s', ' ', text.strip()).rstrip(' .!?\u3002\uff01\uff1f')
    # ASR sometimes separates every Han character with spaces.
    line = re.sub(r'(?<=[\u3400-\u9fff]) +(?=[\u3400-\u9fff])', '', line)
    if requires_classification(line):
        return None
    command = _EN.fullmatch(line) or _ZH.fullmatch(line)
    if not command:
        return None
    name = command['name'].strip()
    if command.re is _ZH and command['next']:
        if not name.endswith('\u6765\u6f14'):
            return None
        name = name[:-2].strip()
    # Keep initials and short honorifics, but never absorb a second sentence.
    if re.search(r'(?<!\b[A-Za-z])(?<!\bDr)(?<!\bMr)(?<!\bMs)(?<!\bMrs)\. ', name, re.I):
        return None
    if not 1 <= len(name) <= 120 or not _NAME.fullmatch(name) or not any(c.isalpha() for c in name):
        return None
    normalized = ' '.join(name.split())
    if _SETTING.fullmatch(normalized) or _DESCRIPTION.search(normalized):
        return None
    # A lowercase word after "be" is often a predicate.
    if (command.re is _EN and command['verb'].lower() == 'be'
            and name.islower() and ' ' not in name and len(name) > 1):
        from . import cast, character_pack
        key = character_pack.normalized(name)
        if not any(key in cast.labels(a) for a in cast.library().values() if a):
            return None
    return name
