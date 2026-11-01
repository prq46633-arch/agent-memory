"""Current-turn Chinese/English output policy; never infer locale from history."""
import re

VERSION = 'current-turn-reply-language-v1'
HAN = re.compile(r'[\u3400-\u4dbf\u4e00-\u9fff]')
QUOTED = re.compile(r'《[^》]*》|「[^」]*」|“[^”]*”|"[^"\n]*"|(?<![A-Za-z])\'[^\'\n]*\'(?![A-Za-z])')
DIRECTIVE = re.compile(
    r'(?:请)?(?:用|使用|以)(中文|汉语|普通话|英文|英语)(?:来)?(?:回复|回答|说明|解释|作答)'
    r'|\b(?:answer|reply|respond|write|explain)(?:\s+to\s+me)?\s+in\s+(English|Chinese|Mandarin)\b', re.I)


def response_language(message):
    # Quoted film names and quoted instructions are content, not a locale choice.
    plain = QUOTED.sub(' ', message)
    if not plain.strip() and HAN.search(message):
        return 'zh'
    directives = []
    for match in DIRECTIVE.finditer(plain):
        label = (match.group(1) or match.group(2)).lower()
        language = 'en' if label in ('英文', '英语', 'english') else 'zh'
        before = plain[max(0, match.start()-20):match.start()]
        if re.search(r'(?:不要|别|不想|\bdo not|\bdon[’\']t|\bnever)\s*$', before, re.I):
            language = 'zh' if language == 'en' else 'en'
        directives.append(language)
    if directives:
        return directives[-1]
    han = len(HAN.findall(plain))
    words = re.findall(r'\b[A-Za-z]+\b', plain)
    if not han or (len(words) >= 3 and sum(map(len, words)) > han * 2):
        return 'en'
    return 'zh'


def reply_matches_language(reply, language, *, message='', titles=()):
    # Original movie titles and literal quotations from this user's message may
    # retain their script; they cannot hide an otherwise mismatched response.
    prose = reply
    for title in sorted(set(t for t in titles if isinstance(t, str) and len(t) >= 2), key=len, reverse=True):
        prose = prose.replace(title, ' ')
    for quote in QUOTED.findall(message):
        prose = prose.replace(quote, ' ')
    has_han = bool(HAN.search(prose))
    return has_han if language == 'zh' else not has_han
