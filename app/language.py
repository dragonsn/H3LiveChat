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
}
TAGS = {code: profile[0] for code, profile in PROFILES.items()}
LOCALES = {code: profile[1] for code, profile in PROFILES.items()}
SPOKEN = {code: profile[2] for code, profile in PROFILES.items()}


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


def join(lines):
    """Do not fuse words across LLM sentence/shot boundaries."""
    result = ''
    for line in lines:
        if needs_space(result, line):
            result += ' '
        result += line
    return result
