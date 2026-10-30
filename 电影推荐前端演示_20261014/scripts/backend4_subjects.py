"""Subject boundaries for the local runtime, without changing pinned sources."""
from copy import deepcopy
import re

from storage_memory.store import MemoryStore

SUBJECTS = ('self', 'partner', 'child', 'friend', 'family', 'other')
LABELS = {
    'self': ('本人', 'you'), 'partner': ('伴侣', 'your partner'),
    'child': ('孩子', 'your child'), 'friend': ('朋友', 'your friend'),
    'family': ('家人', 'your family'), 'other': ('其他人', 'the other person'),
}
_ENTITY = r'伴侣|男朋友|女朋友|丈夫|妻子|老公|老婆|孩子|儿子|女儿|朋友|家人|父母|我自己|我本人|本人|自己|我'
_SAVED = re.compile(r'已保存|已记住|已记录|长期口味|长期偏好|saved\s+(?:preferences?|taste|memor)|remembered\s+(?:preferences?|taste)|long[- ]term\s+(?:preferences?|taste)', re.I)
_HISTORY_CLAIM = re.compile(r'根据.{0,12}(?:记忆|已保存)|已保存.{0,12}(?:喜欢|偏好|口味)|长期(?:偏好|喜欢|喜爱)|saved\s+(?:preferences?|taste|memor)|remember(?:ed)?\s+(?:your|their)|long[- ](?:term|standing)\s+(?:preference|taste)', re.I)
_PREFERENCE_CLAIM = re.compile(r'(?:伴侣|男朋友|女朋友|本人|孩子|朋友|家人|你|您)[^。！？.!?；;]{0,18}(?:喜欢|喜爱|偏爱|偏好|口味)|\b(?:you|your|your partner|your child|your friend|your family)\b[^.!?;]{0,25}\b(?:like|likes|prefer|prefers|preferences?|taste|favorite)\b', re.I)
_GENRES = dict(zip(
    ('action', 'adventure', 'animation', 'children', 'comedy', 'crime', 'documentary', 'drama', 'fantasy', 'film-noir', 'horror', 'musical', 'mystery', 'romance', 'sci-fi', 'thriller', 'war', 'western'),
    ('动作', '冒险', '动画', '儿童', '喜剧', '犯罪', '纪录', '剧情', '奇幻', '黑色', '恐怖', '歌舞', '悬疑', '爱情', '科幻', '惊悚', '战争', '西部')))


class SubjectScopeError(ValueError):
    pass


def _subject(entity):
    if entity in ('我', '我自己', '我本人', '本人', '自己', 'me', 'myself', 'self'):
        return 'self'
    if entity in ('伴侣', '男朋友', '女朋友', '丈夫', '妻子', '老公', '老婆', 'partner', 'boyfriend', 'girlfriend', 'husband', 'wife'):
        return 'partner'
    if entity in ('孩子', '儿子', '女儿', 'child', 'son', 'daughter'):
        return 'child'
    if entity in ('朋友', 'friend'):
        return 'friend'
    if entity in ('家人', '父母', 'family', 'parents'):
        return 'family'
    return 'other'


def resolve_subjects(message, request):
    """Honor explicit recipients; mere mention of another person is not a target.

    The extractor remains responsible for general language understanding. These
    explicit recipient forms also cover omitted/wrong extractor for_whom values.
    Only current-turn text is read, including in No Memory mode.
    """
    text = message.casefold()
    pair = re.search(r'(?:我\s*(?:和|与|跟)\s*(?:我的)?(?:伴侣|男朋友|女朋友|丈夫|妻子)|(?:伴侣|男朋友|女朋友|丈夫|妻子)\s*(?:和|与|跟)\s*我|\b(?:my partner and (?:me|i)|(?:me|i) and my partner)\b)', text)
    # A later explicit switch to just one recipient wins over an earlier mention.
    explicit = list(re.finditer(r'(?:替|为|给)\s*(?:我的\s*)?(' + _ENTITY + r')[^。！？!?；;\n]{0,16}?(?:选(?:择)?(?:电影|影片|片)|挑(?:选)?(?:电影|影片|片)|推荐)', text))
    explicit += list(re.finditer(r'\bfor\s+(?:my\s+)?(partner|boyfriend|girlfriend|husband|wife|child|son|daughter|friend|family|parents|me|myself)\b', text))
    explicit = [m for m in explicit if not re.search(r'(?:不是|并非|不要|别|not)\s*$', text[max(0, m.start()-6):m.start()])]
    if pair and (not explicit or pair.start() >= max(m.start() for m in explicit)):
        return ('self', 'partner')
    if explicit:
        recipient = max(explicit, key=lambda m: m.start())
        # "for my partner and me" starts before the explicit match ends.
        if pair and pair.start() <= recipient.end() and pair.end() >= recipient.start():
            return ('self', 'partner')
        return (_subject(recipient.group(1)),)
    values = request.get('for_whom')
    if values is None or values == []:
        return ('self',)
    if not isinstance(values, list) or any(not isinstance(x, str) or x not in SUBJECTS for x in values):
        raise SubjectScopeError('invalid_subject_scope')
    return tuple(dict.fromkeys(values))


def asks_for_saved_preferences(message):
    return bool(_SAVED.search(message)) and not bool(re.search(r'请记住|帮我记住|remember this|please remember', message, re.I))


class ScopedMemoryStore(MemoryStore):
    """Filter before the existing scorer/priority/top-k code runs."""
    def __init__(self, original, subjects):
        super().__init__(original.conn, original.cfg, original.clock, original.movie_matcher)
        self.subjects = frozenset(subjects)
        self.available_subjects = set()

    def _usable_rows(self, user_id, session_id):
        allowed = [row for row in super()._usable_rows(user_id, session_id) if row['about'] in self.subjects]
        self.available_subjects = {row['about'] for row in allowed}
        return allowed


def scoped_store(storage, subjects):
    original = getattr(storage, '_store', None)
    if not isinstance(original, MemoryStore):
        raise SubjectScopeError('subject_scoping_requires_memory_store')
    return ScopedMemoryStore(original, subjects)


def missing_preferences(subjects, chinese):
    names = '、'.join(LABELS[x][0] for x in subjects) if chinese else ', '.join(LABELS[x][1] for x in subjects)
    if chinese:
        return f'未找到{names}已保存的有效偏好。请补充{names}的电影口味；本轮不会用其他人的偏好代替，也不会把通用推荐说成记忆推荐。'
    return f'No saved, valid preferences were found for {names}. Please share their film preferences before requesting picks based on their saved taste.'


def _memory_fact(memory, chinese):
    about, kind, value = memory['about'], memory['type'], memory['value']
    name = LABELS[about][0 if chinese else 1]
    layer = memory['layer']
    sentiment = memory['sentiment']
    if chinese:
        period = {'long': '长期', 'short': '本轮', 'event': ''}[layer]
        action = {'like': '喜欢', 'dislike': '不喜欢', 'want': '想看', 'neutral': '提到'}[sentiment]
        content = '、'.join(_GENRES.get(v, v) for v in value.split('|')) + '电影' if kind == 'genre' else value
        if kind == 'movie':
            content = '《' + (memory.get('movie_title') or value) + '》'
            if memory.get('seen') == 'yes':
                return f'{name}已看过{content}，态度为{action}'
        label = {'actor': '演员', 'director': '导演', 'style': '风格', 'context': '情境', 'constraint': '条件', 'trait': '特征'}.get(kind, '')
        return f'{name}的{period}记录：{action}{label}{content}'
    period = {'long': 'long-term', 'short': 'current-session', 'event': 'recorded'}[layer]
    action = {'like': 'likes', 'dislike': 'dislikes', 'want': 'wants', 'neutral': 'mentioned'}[sentiment]
    return f'{name}: {period} {kind} record — {action} {memory.get("movie_title") or value}'


def ground_reasons(recommendations, *, memories, candidates, subjects, chinese, current_preferences=()):
    """Authorize subjects and render cited facts from records, never model claims.

    Free-form model text cannot change the subject, polarity or value of a cited
    memory. Uncited historical claims have no saved evidence and are rejected.
    """
    by_id = {m['memory_id']: m for m in memories}
    films = {m['movie_id']: m for m in candidates}
    checked = deepcopy(recommendations)
    for card in checked:
        cited = [by_id[mid] for mid in card['used_memory_ids']]
        if any(m.get('about') not in subjects for m in cited):
            raise SubjectScopeError('memory_subject_mismatch')
        if not cited:
            if not (_HISTORY_CLAIM.search(card['reason']) or _PREFERENCE_CLAIM.search(card['reason'])):
                continue
            cited = [m for m in current_preferences if m.get('about') in subjects]
            if not cited:
                raise SubjectScopeError('uncited_historical_preference')
        movie = films[card['movie_id']]
        facts = [_memory_fact(m, chinese) for m in cited]
        if chinese:
            genres = '、'.join(_GENRES.get(g.casefold(), g) for g in movie.get('genres', []))
            movie_fact = f'影片《{movie["title"]}》' + (f'的类型为{genres}。' if genres else '来自本轮候选片单。')
            prefix = '记忆依据：' if card['used_memory_ids'] else '本轮输入依据：'
            card['reason'] = prefix + '；'.join(facts) + '。' + movie_fact
        else:
            genres = ', '.join(movie.get('genres', []))
            prefix = 'Saved evidence: ' if card['used_memory_ids'] else 'Current-message evidence: '
            card['reason'] = prefix + '; '.join(facts) + '. Film: ' + movie['title'] + (f' ({genres}).' if genres else '.')
    return checked
