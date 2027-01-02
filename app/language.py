"""The director chooses a session-local voice and UI. Only trusted cues reach H3."""
import re
import unicodedata

# Target -> (H3 marker, UI locale, pronunciation cue, director vocabulary).
PROFILES = {
    'zh': ('Chinese', 'zh', 'Mandarin', 'Standard spoken Mandarin.'),
    'sc': ('Chinese', 'zh', 'the Sichuan dialect of Chinese with a distinct native Chengdu accent, '
           'local Sichuanese tones, pronunciation and lilting conversational rhythm',
           'Use authentic Chengdu Sichuanese vocabulary and idioms, beyond sentence endings.'),
    'yue': ('Chinese', 'zh', 'native Cantonese Chinese with a Guangzhou accent, Cantonese tones and rhythm',
            'Use colloquial written Cantonese vocabulary and syntax throughout.'),
    'dongbei': ('Chinese', 'zh', 'Northeastern Chinese with a native Harbin accent and lively Dongbei intonation',
                'Use natural Northeastern Chinese expressions and Harbin phrasing.'),
    'en': ('English', 'en', 'English', 'Natural conversational English, use contractions.'),
    'en-GB': ('English', 'en', 'British English with a natural standard Southern British accent',
              'British English, use natural British vocabulary.'),
    'en-US': ('English', 'en', 'American English with a natural General American accent',
              'American English, use natural American vocabulary.'),
    'ja': ('Japanese', 'ja', 'natural Japanese with a native Tokyo accent and Japanese pitch patterns',
           'Use natural spoken Japanese in kanji and kana, without romanization or translation.'),
    'ko': ('Korean', 'ko', 'natural Korean with a native Seoul accent and Korean intonation',
           'Use conversational Korean written in Hangul.'),
    'fr': ('French', 'en', 'natural French with a standard French accent, clear vowels and flowing liaison',
           'Use idiomatic conversational French with natural contractions, written with French accents.'),
    'es': ('Spanish', 'en', 'natural Spanish with clear native vowels, syllable timing and Spanish intonation',
           'Use idiomatic conversational Spanish with standard spelling, accents and punctuation.'),
    'de': ('German', 'en', 'natural German with a standard German accent, clear consonants and native stress',
           'Use idiomatic conversational German with natural word order, umlauts and noun capitalization.'),
    'ar': ('Arabic', 'en', 'natural Modern Standard Arabic with clear native consonants and Arabic rhythm',
           'Use natural spoken Modern Standard Arabic written in Arabic script, without romanization or translation.'),
    'ru': ('Russian', 'en', 'natural Russian with a standard Russian accent, native word stress and vowel reduction',
           'Use idiomatic conversational Russian written in Cyrillic, without romanization or translation.'),
}
TAGS = {code: profile[0] for code, profile in PROFILES.items()}
LOCALES = {code: profile[1] for code, profile in PROFILES.items()}
SPOKEN = {code: profile[2] for code, profile in PROFILES.items()}


def quoted_voice(text, target):
    """Use a matching pronunciation tag for a literal line without changing the session."""
    if target not in ('zh', 'en', 'en-US', 'en-GB'):
        return target
    letters = [ch for ch in text if ch.isalpha()]
    if target.startswith('en') and len(letters) >= 2 and all(
            unicodedata.name(ch, '').startswith(('CJK UNIFIED IDEOGRAPH-', 'CJK COMPATIBILITY IDEOGRAPH-'))
            for ch in letters):
        return 'zh'
    if (target == 'zh' and all(ch.isascii() for ch in letters)
            and len(re.findall(r"[A-Za-z]+(?:['\u2019-][A-Za-z]+)*", text)) >= 2):
        return 'en'
    return target


def current(session):
    code = getattr(session, 'language', 'zh')
    return dict(target=code, ui_language=getattr(session, 'ui_language', LOCALES[code]),
                pinned=bool(getattr(session, 'preference', None)))


def check(decision, previous):
    """Validate the model's decision, never infer another target from the input."""
    target = decision['target']
    if not decision['switch_language'] and target != previous['target']:
        raise ValueError('target 发生变化时 switch_language 必须是 true。')
    if target != 'zh' and LOCALES[target] == 'zh' and decision['ui_language'] != 'zh':
        raise ValueError('中文方言必须使用中文界面 ui_language=zh。')


# Only exact, immediate playback/connection controls bypass the director.
# Keep them available across locales, including while the model is busy.
_CONTROLS = {
    'hangup': r'挂断(?:电话|通话)?|结束通话|挂了吧|hang ?up(?: the (?:phone|call))?|end (?:the |this )?call|disconnect|'
              r'(?:電話|通話)を?切って(?:ください)?|通話(?:を)?終了(?:して(?:ください)?)?|切断して|'
              r'收線|收线|掛斷|結束通話|끊어(?:줘|주세요)?|전화 ?끊어(?:줘|주세요)?|통화 ?종료',
    'playback': r'停止(?:朗读|播放)|别读了|stop (?:reading|playback)|'
                r'(?:再生|読み上げ)(?:を)?(?:停止(?:して)?|止めて)(?:ください)?|停止朗讀|재생 ?중지|재생을 멈춰',
    'stop': r'停止|停(?:下|下来|一下|到起)?|别动|stop(?: moving)?|freeze|止まって|止めて|ストップ|動かないで|停低|멈춰',
}


_LANGUAGE_WORD = re.compile(
    r'\u4e2d\u6587|\u6c49\u8bed|\u56fd\u8bed|\u666e\u901a\u8bdd|\u82f1\u6587|\u82f1\u8bed|\u65e5\u8bed|\u65e5\u6587|\u97e9\u8bed|\u97e9\u6587|\u7ca4\u8bed|\u5e7f\u4e1c\u8bdd|\u56db\u5ddd\u8bdd|\u4e1c\u5317\u8bdd|\u65b9\u8a00|\u53e3\u97f3|\u8bed\u8a00|'
    r'\u6f22\u8a9e|\u570b\u8a9e|\u5ee3\u6771\u8a71|\u8a9e\u8a00|\u7cb5\u8a9e|\u4e2d\u56fd\u8a9e|\u65e5\u672c\u8a9e|\u82f1\u8a9e|\u97d3\u56fd\u8a9e|\u8a00\u8a9e|\uc911\uad6d\uc5b4|\ud55c\uad6d\uc5b4|\uc77c\ubcf8\uc5b4|\uc601\uc5b4|\uc5b8\uc5b4|'
    r'法语|法語|法文|西班牙语|西班牙語|西班牙文|德语|德語|德文|阿拉伯语|阿拉伯語|阿拉伯文|俄语|俄語|俄文|'
    r'\b(?:french|spanish|german|arabic|russian|français|español|deutsch|العربية|بالعربية|русский|русском|русски)\b|'
    r'\b(?:chinese|mandarin|cantonese|english|japanese|korean|dialect|accent|language|sichuanese)\b', re.I)


def explicit_language(message):
    """A language-only operation needs evidence in the user's words."""
    return bool(_LANGUAGE_WORD.search(unicodedata.normalize('NFKC', message or '')))


def intent(message):
    text = ' '.join(unicodedata.normalize('NFKC', message).casefold().split()).strip(' 。,.!?~')
    text = re.sub(r'^(?:请你?|麻烦你|please[, ]+)', '', text)
    for key, pattern in _CONTROLS.items():
        suffix = r'(?:吧|,? please)?' if key == 'hangup' else r'(?:吧|嘛|噻|哈|了|,? please)?'
        if re.fullmatch('(?:' + pattern + ')' + suffix, text):
            return key
    return None


def needs_space(left, right):
    return bool(left and right and left[-1].isascii() and not left[-1].isspace()
                and right[0].isascii() and right[0].isalnum())


def published_delta(shot, texts, previous):
    """Share exact speaker attribution and spacing between history and game planning."""
    delta = ''.join(texts)
    if shot.get('supporting_speaker'):
        delta = f"[{shot['supporting_speaker']}] {delta}"
    return (' ' + delta if previous and shot.get('natural_window') != 'continuation'
            and needs_space(previous[-1], delta) else delta)


def planned_text(parts):
    """Use exact slices within a shot and legacy spacing between shots."""
    replies = []
    for part in parts:
        if replies and part['shot'].get('natural_window') == 'continuation':
            replies[-1] += part['text']
        else:
            replies.append(part['text'])
    return join(replies)


def join(lines):
    """Do not fuse words across LLM sentence/shot boundaries."""
    result = ''
    for line in lines:
        if needs_space(result, line):
            result += ' '
        result += line
    return result
