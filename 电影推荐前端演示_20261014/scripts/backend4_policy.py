"""Local recommendation policy, composed around the pinned backend contracts.

No schema changes, hidden model retries, persistent feedback inference or edits
to member 1/2/3 source. The existing coordinator still owns writes and replay.
"""
from contextlib import asynccontextmanager
from copy import deepcopy
import hashlib
import json
import re

from backend4_subjects import (SubjectScopeError, asks_for_saved_preferences, ground_reasons,
                              missing_preferences, resolve_subjects, scoped_store)

POLICY_VERSION = 'session-exclusions-count-and-subjects-v2'
_DIGITS = dict(zip('零〇一二两三四五六七八九', (0, 0, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9)))
_WORDS = dict(zip(('zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten'), range(11)))
_NUMBER = r'[0-9]+|[零〇一二两三四五六七八九十百]+'
_EN_NUMBER = r'[0-9]+|zero|one|two|three|four|five|six|seven|eight|nine|ten'
_CHANGE = re.compile(r'换(?:一|几|些|个|批|部|掉|成|别|其他)|更换|全(?:部|都)换|再来一批|其他(?:电影|影片)|'
                     r'这些(?:电影|影片)?我?都?(?:不喜欢|不要)|'
                     r'\b(?:different|replace|swap|none of these|other (?:movies|films)|change (?:them|these|all))\b', re.I)
_REWATCH = re.compile(r'重看|重温|再次(?:观看|看)|\brewatch\b|\bwatch\b.+\bagain\b', re.I)
_NEGATIVE = re.compile(r'不喜欢|不要|排除|不想看|\b(?:dislike|exclude|excluding|avoid|don.t want)\b', re.I)


def _number(text):
    text = text.lower()
    if text.isascii() and text.isdecimal():
        return int(text) if len(text) <= 6 else 1000000
    if text in _WORDS:
        return _WORDS[text]
    total = digit = 0
    for char in text:
        if char in _DIGITS:
            digit = _DIGITS[char]
        elif char in '十百':
            total += (digit or 1) * (10 if char == '十' else 100)
            digit = 0
        else:
            return None
    return total + digit


def requested_count(message):
    """Explicit quantity, not a year, runtime, ordinal or a rejected quantity.

    This deterministic layer covers common Chinese/English forms. Ambiguous
    language is left unspecified; it never guesses a count from prior messages.
    """
    found = []
    for match in re.finditer(r'(?<![第0-9])(' + _NUMBER + r')\s*部', message):
        before = message[max(0, match.start() - 30):match.start()]
        clause = re.split(r'[，,。！？!?；;\n]', before)[-1]
        if re.search(r'(?:不要|别|不想)(?:再)?\s*$', clause):
            continue
        if (re.search(r'推荐|挑|选|来|换|给我|想看|重看|重温|只要|就要', clause)
                or not before.strip()):
            found.append((match.start(), _number(match.group(1))))
    for match in re.finditer(r'\b(' + _EN_NUMBER + r')\s+(?:movies?|films?|picks?)\b', message, re.I):
        before = re.split(r'[,.!?;\n]', message[max(0, match.start() - 45):match.start()])[-1]
        if re.search(r'\b(?:not|no)\s*$', before, re.I):
            continue
        if re.search(r'\b(?:recommend|suggest|give|show|pick|choose|want|only|just|another)\b', before, re.I) or not before.strip():
            found.append((match.start(), _number(match.group(1))))
    for match in re.finditer(r'\b(?:only|just|recommend|suggest|give me)\s+(' + _EN_NUMBER + r')\s*(?:please\s*)?(?=[.!?,;]|$)', message, re.I):
        found.append((match.start(), _number(match.group(1))))
    return max(found, default=(0, None), key=lambda item: item[0])[1]


class _TurnPolicy:
    def __init__(self, options, dialogue=None):
        self.options = options
        self.dialogue = dialogue
        self.message = options['message']
        self.chinese = bool(re.search(r'[\u4e00-\u9fff]', self.message))
        self.count = requested_count(self.message)
        self.target = min(self.count, options['max_recommendations']) if self.count is not None else options['max_recommendations']
        self.request = {}
        self.previous = []
        self.excluded = set()
        self.notice = None
        self.final_reply = None
        self.subjects = ('self',)
        self.current_preferences = []
        self.missing_subjects = ()
        self.saved_preferences_requested = asks_for_saved_preferences(self.message)

    def text(self, chinese, english):
        return chinese if self.chinese else english

    def prepare(self, movies):
        from strategy_recommendation.snapshots import parse_assistant_snapshot
        from strategy_recommendation.chat_turn import DependencyFailure
        from sqlite3 import OperationalError, IntegrityError
        from storage_memory.store import MemoryStoreError

        history = []
        if self.options['strategy'] != 'no':
            try:
                history = self.options['storage'].get_messages(self.options['user_id'], self.options['session_id'])
            except (MemoryStoreError, OperationalError, IntegrityError):
                raise DependencyFailure('policy_history_unavailable') from None
        unknown = False
        explicit_history = set()
        for row in history:
            if row['session_id'] != self.options['session_id']:
                raise DependencyFailure('policy_history_scope_invalid')
            if row['turn_id'] >= self.options['turn_id']:
                continue
            if row['role'] == 'user':
                explicit_history.update(self.explicit_exclusions(movies, row['text'])[0])
                continue
            snapshot = parse_assistant_snapshot(row['meta'])
            if snapshot['snapshot_status'] not in ('complete', 'legacy'):
                unknown = True
                continue
            cards = snapshot['recommendations']
            if cards:
                self.previous = cards
                self.excluded.update(card['movie_id'] for card in cards)
        self.excluded.update(explicit_history)
        if _REWATCH.search(self.message):
            self.excluded.clear()  # Explicit rewatch is an exception to session novelty.
        explicit, unresolved = self.explicit_exclusions(movies)
        self.excluded.update(explicit)
        changing = bool(_CHANGE.search(self.message))
        if self.count is None and changing and self.previous:
            self.target = min(len(self.previous), self.options['max_recommendations'])
        if self.count == 0:
            self.notice = self.text('本轮不推荐电影。需要选片时，请说明希望推荐几部。', 'No movies requested this turn. Tell me how many you would like when ready.')
        elif unresolved:
            self.notice = self.text('要排除的片名未能唯一匹配，请补充年份或使用电影 ID。', 'An excluded title could not be matched uniquely. Please provide its year or movie ID.')
        elif changing and ((not self.previous and not explicit) or unknown):
            self.notice = self.text(
                '请在本条消息注明要排除的片名或电影 ID，例如“排除《Up》，推荐一部其他电影”。无记忆模式不会读取上一轮片单；其他模式需要有效的历史推荐卡片。',
                'Please name the titles or movie IDs to exclude in this message, for example: Exclude "Up" and recommend one different movie. No Memory does not read previous picks; other modes need a valid prior recommendation snapshot.')
        if not self.notice and self.saved_preferences_requested:
            if self.options['strategy'] == 'no':
                self.notice = self.text('当前为 No Memory 模式，不读取已保存偏好。请在本轮说明选片要求，或切换记忆策略。',
                    'No Memory does not read saved preferences. State the preferences in this message or choose a memory strategy.')
            elif self.missing_subjects:
                self.notice = missing_preferences(self.missing_subjects, self.chinese)

    def explicit_exclusions(self, movies, message=None):
        result, unresolved = set(), False
        for clause in re.split(r'[。！？!?；;\n]', self.message if message is None else message):
            if not _NEGATIVE.search(clause):
                continue
            # IDs require an explicit exclusion marker, never a bare year/count.
            pattern = r'(?:排除|不要|不喜欢|exclude|excluding|avoid)\s*(?:电影|movie)?\s*[_ ]?(?:ids?|编号)\s*[:：=]?\s*([0-9][0-9,，、 \t]*)'
            for match in re.finditer(pattern, clause, re.I):
                result.update(int(x) for x in re.findall(r'[0-9]+', match.group(1)) if 0 < int(x) < 2**63)
            # Require quoted film names to avoid guessing genre words as titles.
            for match in re.finditer(r'《([^》]+)》|“([^”]+)”|"([^"\n]+)"', clause):
                prefix = clause[:match.start()]
                negatives = list(_NEGATIVE.finditer(prefix))
                positives = list(re.finditer(r'推荐|想看|\b(?:recommend|suggest|want to watch)\b', prefix, re.I))
                if not negatives or (positives and positives[-1].start() > negatives[-1].start()):
                    continue
                title = next(value for value in match.groups() if value is not None)
                matched = movies.match_movie(title)
                if matched['match_status'] == 'matched':
                    result.add(matched['movie_id'])
                else:
                    unresolved = True
        return result, unresolved

    def reply(self, original, cards):
        if self.notice:
            return self.notice
        if self.dialogue is not None:
            return self.dialogue.render(self, original, cards)
        return self.recommendation_reply(original, cards)

    def recommendation_reply(self, original, cards):
        notices = []
        if self.count is not None and self.count > self.options['max_recommendations']:
            cap = self.options['max_recommendations']
            notices.append(self.text(f'当前每轮最多推荐 {cap} 部电影。', f'This service returns at most {cap} movies per turn.'))
        if len(cards) < self.target:
            notices.append(self.text(f'本轮返回 {len(cards)} 部符合约束的推荐，少于目标 {self.target} 部；没有用重复或不合条件的电影补足数量。',
                                     f'This turn returned {len(cards)} of the requested {self.target} picks; no repeated or ineligible movies were added to fill the count.'))
        return '\n'.join([*notices, original])


class _Extractor:
    def __init__(self, original, policy):
        self.original, self.policy = original, policy

    def extract(self, *, message):
        from strategy_recommendation.chat_turn import DependencyFailure
        from strategy_recommendation.adapters.real_extractor import ExtractorContractError
        try:
            result = (self.policy.dialogue.extract(self.original, message) if self.policy.dialogue is not None
                      else self.original.extract(message=message))
        except (DependencyFailure, ExtractorContractError):
            if self.policy.dialogue is None:
                raise
            self.policy.dialogue.extraction_failed = True
            result = {'status': 'empty', 'source_text': message, 'candidates': [], 'current_request': None}
        if self.policy.dialogue is not None and isinstance(result, dict) and result.get('status') == 'error':
            self.policy.dialogue.extraction_failed = True
            result = {'status': 'empty', 'source_text': message, 'candidates': [], 'current_request': None}
        if isinstance(result, dict) and (result.get('current_request') is None or isinstance(result.get('current_request'), dict)):
            result = deepcopy(result)
            self.policy.request = deepcopy(result.get('current_request') or {})
            if self.policy.dialogue is not None:
                plan = self.policy.dialogue.classify(result)
                self.policy.request['for_whom'] = plan['for_whom']
                if self.policy.count is None and plan['recommendation_count'] is not None:
                    self.policy.count = plan['recommendation_count']
                    self.policy.target = min(self.policy.count, self.policy.options['max_recommendations'])
                if self.policy.count == 0:
                    self.policy.dialogue.plan['recommend_now'] = False
            try:
                self.policy.subjects = resolve_subjects(message, self.policy.request)
            except SubjectScopeError:
                self.policy.subjects = ()
                self.policy.notice = self.policy.text('请明确这次为谁选电影：本人、伴侣，还是共同观看。',
                    'Please clarify who these picks are for: you, your partner, or both.')
            self.policy.request['for_whom'] = list(self.policy.subjects)
            result['current_request'] = deepcopy(self.policy.request)
            self.policy.current_preferences = [deepcopy(c) for c in result.get('candidates', [])
                if isinstance(c, dict) and c.get('intent') == 'assert' and c.get('type') in ('genre', 'style', 'actor', 'director', 'trait')]
        return result  # History is never introduced into extraction or memory writes.


class _Movies:
    def __init__(self, original, policy):
        self.original, self.policy = original, policy

    def search_movies(self, **kwargs):
        from strategy_recommendation.filtering import filter_movie_candidates
        from strategy_recommendation.chat_turn import DependencyFailure
        p = self.policy
        if p.dialogue is not None and not p.dialogue.recommends:
            return []  # A normal conversation turn never queries the movie catalog.
        p.prepare(self.original)
        if p.options['strategy'] != 'no' and 'self' in p.subjects and not _REWATCH.search(p.message):
            from backend4_viewing import recommendation_exclusions
            p.excluded.update(recommendation_exclusions(p.options['storage'],p.options['user_id']))
        if p.notice:
            return []
        # Stable for the registered turn; independent of process hash/randomness.
        seed_input = [POLICY_VERSION, kwargs['seed'], p.options['user_id'], p.options['session_id'], p.options['turn_id']]
        kwargs['seed'] = int.from_bytes(hashlib.sha256(json.dumps(seed_input).encode()).digest()[:8], 'big')
        target = kwargs['limit']
        size = target + len(p.excluded)
        while True:
            raw = self.original.search_movies(**{**kwargs, 'limit': size})
            try:
                allowed = filter_movie_candidates(raw, p.request)
            except (TypeError, ValueError):
                raise DependencyFailure('policy_invalid_candidates') from None
            allowed = [movie for movie in allowed if movie['movie_id'] not in p.excluded]
            if len(allowed) >= target or len(raw) < size:
                return allowed[:target]
            if size >= 100000:
                p.notice = p.text('本轮候选查询达到上限，请缩小年份或类型范围后再试。', 'The candidate scan limit was reached. Please narrow the year or genre constraints.')
                return []
            size = min(size * 2, 100000)


class _Recommender:
    def __init__(self, original, policy):
        self.original, self.policy = original, policy

    def generate(self, *, system_prompt, user_prompt):
        from strategy_recommendation.validation import validate_recommendations, RecommendationValidationError
        p = self.policy
        payload = json.loads(user_prompt)
        payload['max_recommendations'] = p.target
        payload['recommendation_policy'] = {'version': POLICY_VERSION, 'requested_count': p.target,
            'previous_picks': [{key: card[key] for key in ('movie_id', 'title') if key in card} for card in p.previous],
            'for_whom': list(p.subjects)}
        # Scope authorization is repeated at the generator boundary. The scorer
        # filters before top-k; a malformed/custom provider cannot bypass it.
        payload['memories'] = [m for m in payload['memories'] if m.get('about') in p.subjects]
        system_prompt += '\nReturn exactly min(max_recommendations, number of suitable candidates) picks when possible. The candidate list already excludes prior session picks unless rewatch was explicitly requested. Never select outside it. If fewer suitable movies exist, return fewer; do not fabricate or fill with rejected movies. Use the language of the current user message for reasons.\n'
        system_prompt += ('\nEach memory.about is the person the fact describes, not the account owner. '
            'Never transfer preferences between self, partner, child, friend or family. '
            'for_whom identifies the current recipients. Joint viewing does not make preferences shared. '
            'Cite only records whose actual subject and content support the pick. '
            'If no saved evidence exists, do not claim a remembered or long-term preference. '
            'The service renders cited memory facts from their actual records.\n')
        parsed = self.original.generate(system_prompt=system_prompt, user_prompt=json.dumps(payload, ensure_ascii=False, allow_nan=False))
        # Authorize the whole result before truncation: invalid IDs/references in
        # even a discarded tail must never enter snapshots or usage feedback.
        try:
            raw = parsed.get('recommendations') if isinstance(parsed, dict) else None
            if not isinstance(raw, list) or len(raw) > len(payload['candidates']):
                raise RecommendationValidationError('invalid_recommendations', 'invalid result')
            checked = validate_recommendations(parsed, strategy=p.options['strategy'], candidates=payload['candidates'],
                memories=payload['memories'], max_recommendations=max(len(raw), p.target))
            checked = ground_reasons(checked, memories=payload['memories'], candidates=payload['candidates'],
                subjects=p.subjects, chinese=p.chinese, current_preferences=p.current_preferences)
        except (RecommendationValidationError, SubjectScopeError):
            p.notice = p.text('模型返回的片单不符合候选或记忆约束，本轮未采用该片单。请调整需求后继续。',
                             'The model returned picks that did not meet candidate or memory constraints. No picks from that result were accepted. You can adjust your request and continue.')
            return {'recommendations': []}
        return {'recommendations': checked[:p.target]}


class _Storage:
    def __init__(self, original, policy):
        self.original, self.policy = original, policy

    def __getattr__(self, name):
        return getattr(self.original, name)

    def _subject_store(self):
        try:
            return scoped_store(self.original, self.policy.subjects)
        except SubjectScopeError:
            from strategy_recommendation.chat_turn import DependencyFailure
            raise DependencyFailure('subject_scope_unavailable') from None

    def get_all_memories(self, user_id, session_id):
        store = self._subject_store()
        memories = store.get_all_memories(user_id, session_id)
        self.policy.missing_subjects = tuple(x for x in self.policy.subjects if x not in store.available_subjects)
        if self.policy.dialogue is not None:
            self.policy.dialogue.memories = deepcopy(memories)
        return memories

    def get_relevant_memories(self, user_id, session_id, current_request, k=10):
        store = self._subject_store()
        memories = store.get_relevant_memories(user_id, session_id, current_request, k=k)
        self.policy.missing_subjects = tuple(x for x in self.policy.subjects if x not in store.available_subjects)
        if self.policy.dialogue is not None:
            self.policy.dialogue.memories = deepcopy(memories)
        return memories

    def apply_candidates(self, user_id, session_id, turn_id, payload):
        result = self.original.apply_candidates(user_id, session_id, turn_id, payload)
        if (self.policy.dialogue is not None and isinstance(result, dict)
                and type(result.get('duplicate')) is bool and isinstance(result.get('changes'), list)):
            self.policy.dialogue.write_result = deepcopy(result)
        return result

    def append_message(self, user_id, session_id, turn_id, role, text, meta=None):
        if role == 'assistant':
            text = self.policy.reply(text, meta['recommendations'])
            self.policy.final_reply = text
        return self.original.append_message(user_id, session_id, turn_id, role, text, meta=meta)


def policy_chat_turn(*, dialogue=None, **options):
    from strategy_recommendation.chat_turn import chat_turn
    policy = _TurnPolicy(options, dialogue)
    result = chat_turn(**{**options, 'storage': _Storage(options['storage'], policy),
        'extractor': _Extractor(options['extractor'], policy), 'movies': _Movies(options['movies'], policy),
        'recommender': _Recommender(options['recommender'], policy)})
    if policy.final_reply is not None:
        result['reply'] = policy.final_reply
    return result


def create_app(config, *, movie_module=None, dependencies, dialogue_enabled=None):
    """Reuse unchanged HTTP routes/errors/CORS with an explicit local runtime."""
    from strategy_recommendation.api.app import create_app as original_app
    from strategy_recommendation.api.runtime import AppRuntime
    from strategy_recommendation.adapters.real_extractor import RequestContext
    from strategy_recommendation.request_coordinator import RequestCoordinator
    from strategy_recommendation.http_dto import validate_chat_request
    from backend4_sessions import initialize_visibility, install_visibility_routes
    from backend4_dialogue import dialogue_chat_turn
    from backend4_viewing import initialize_viewing, install_viewing_routes
    from backend4_memory_inputs import initialize_memory_inputs, install_memory_input_routes

    if dialogue_enabled is None:
        dialogue_enabled = dependencies.mode == 'real'
    turn_runner = dialogue_chat_turn if dialogue_enabled else policy_chat_turn

    class PolicyRuntime(AppRuntime):
        def run_chat(self, payload):
            request = validate_chat_request(payload)
            context = RequestContext(request['user_id'], request['session_id'])
            return self.run_sync(lambda r: RequestCoordinator(r.store, config=self.config.execution,
                turn_runner=turn_runner).execute(request, storage=r.storage, movies=r.movies,
                    extractor=r.extractor, recommender=r.recommender), request_context=context)

    app = original_app(config, movie_module=movie_module, dependencies=dependencies)

    @asynccontextmanager
    async def lifespan(app):
        app.state.runtime = None
        runtime = PolicyRuntime(config, movie_module=movie_module, dependencies=dependencies)
        try:
            runtime.start()
            runtime.run_sync(lambda r: initialize_visibility(r.store.conn))
            runtime.run_sync(lambda r: initialize_viewing(r.store.conn))
            runtime.run_sync(lambda r: initialize_memory_inputs(r.store.conn))
            app.state.runtime = runtime
            yield
        finally:
            app.state.runtime = None
            runtime.close()

    app.router.lifespan_context = lifespan
    install_visibility_routes(app)
    install_viewing_routes(app)
    install_memory_input_routes(app)
    return app
