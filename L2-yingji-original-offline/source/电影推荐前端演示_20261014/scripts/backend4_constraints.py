"""Read-only recommendation constraints, independent of prompt memory top-k.

No Memory never enters the historical readers. Constraints do not rewrite movie
events, adopt memories, mark usage, or change the stored preference polarity.
"""
import re

from backend4_subjects import scoped_store

VERSION = 'recommendation-constraints-v1'
# Medium/strong explicit dislikes are hard constraints; weak evidence remains
# model context. This is a preference threshold, not extraction certainty.
DISLIKE_CONFIDENCE = 0.6
_REWATCH = re.compile(r'重看|重温|再次(?:观看|看)|\brewatch(?:ing)?\b|\bwatch(?:ing)?\b[^.!?;\n]{0,90}?\bagain\b', re.I)
_NEGATION = re.compile(r'不|别|勿|避免|禁止|拒绝|无需|不用|不要|\b(?:not|no|never|avoid|without|stop|don.t|can.t|won.t)\b', re.I)


def rewatch_allowed(message):
    """Only affirmative rewatch intent grants the novelty exception.

    Commas and contrast words separate intentions, so a dislike in another
    clause cannot negate an affirmative request. A later denial wins.
    """
    message = re.sub(r'《[^》]*》|“[^”]*”|"[^"\n]*"', '', message)
    allowed = False
    for clause in re.split(r'[，,。！？!?；;\n]|但是|不过|但|\bbut\b', message, flags=re.I):
        for match in _REWATCH.finditer(clause):
            before, after = clause[:match.start()], clause[match.end():]
            allowed = not (_NEGATION.search(before) or re.search(r'如果|是否|以前|之前|曾经|\b(?:if|whether|previously|used to)\b', before, re.I)
                           or re.match(r'\s*(?:就算了|不行|不要|免了|is not|isn.t)', after, re.I))
    return allowed


def _genres(value):
    return {g.strip().casefold() for g in value.split('|') if g.strip()}


def positive_movie_ids(message, movies, *, unresolved=None):
    """Resolve explicitly requested titles/IDs, never infer from genre words."""
    result = set()
    for clause in re.split(r'[，,。！？!?；;\n]|但是|不过|但|\bbut\b', message, flags=re.I):
        for match in re.finditer(r'《([^》]+)》|“([^”]+)”|"([^"\n]+)"', clause):
            prefix = clause[:match.start()]
            if not re.search(r'想看|要看|重看|重温|推荐|\b(?:watch|rewatch|recommend)\b', prefix, re.I) or _NEGATION.search(prefix):
                continue
            title = next(v for v in match.groups() if v is not None)
            found = movies.match_movie(title)
            if found['match_status'] == 'matched':
                result.add(found['movie_id'])
            elif unresolved is not None:
                unresolved.append(title)
        for match in re.finditer(r'(?:想看|要看|重看|推荐|\b(?:watch|rewatch|recommend))\s*(?:电影|movie)?\s*[_ ]?(?:id|编号)\s*[:：=]?\s*([0-9]+)', clause, re.I):
            if not _NEGATION.search(clause[:match.start()]):
                result.add(int(match.group(1)))
    return result


class RecommendationConstraints:
    def __init__(self):
        self.movie_ids = set()
        self.genres = set()
        self.override_memory_ids = set()
        self.override_genres = set()
        self.override_movie_ids = set()
        self.movie_memory_ids = {}

    @classmethod
    def for_turn(cls, policy, movies):
        result = cls()
        result.genres.update(g.casefold() for g in policy.request.get('exclude_genres', []))
        desired = {g.casefold() for g in policy.request.get('genres', [])} - result.genres
        positive_ids = positive_movie_ids(policy.message, movies) if policy.options['strategy'] != 'no' or policy.allow_rewatch else set()
        policy.rewatch_movie_ids = positive_ids if policy.allow_rewatch else set()
        # Current-turn assertions remain usable in No Memory, without a DB read.
        memories = policy.current_preferences
        viewing = None
        hard_ids = set()
        if policy.options['strategy'] != 'no':
            memories = scoped_store(policy.options['storage'], policy.subjects).get_all_memories(
                policy.options['user_id'], policy.options['session_id'])
            from backend4_semantics import hard_negative_ids
            hard_ids = hard_negative_ids(policy.options['storage']._store,policy.options['user_id'])
            if 'self' in policy.subjects:
                from backend4_viewing import recommendation_state
                viewing = recommendation_state(policy.options['storage'], policy.options['user_id'])
                result.override_movie_ids.update(viewing['disliked'] & positive_ids)
                result.movie_ids.update(viewing['disliked'] - positive_ids)
                result.movie_ids.update(mid for mid in viewing['seen'] if not policy.allow_rewatch or
                                        (policy.rewatch_movie_ids and mid not in policy.rewatch_movie_ids))
        for memory in memories:
            if memory.get('about') not in policy.subjects:
                continue
            if memory.get('type') == 'genre' and memory.get('sentiment') == 'dislike':
                values = _genres(memory['value'])
                if values & desired:
                    result.override_genres.update(values & desired)
                    if memory.get('memory_id') is not None:
                        result.override_memory_ids.add(memory['memory_id'])
                if memory.get('memory_id') in hard_ids or memory.get('confidence', {'weak': .4, 'medium': .6, 'strong': .8}.get(memory.get('strength'), .6)) >= DISLIKE_CONFIDENCE:
                    result.genres.update(values - desired)
            if memory.get('type') != 'movie':
                continue
            mid = memory.get('movie_id')
            if mid is None:
                match = movies.match_movie(memory.get('movie_title') or memory['value'], year_hint=memory.get('movie_year'))
                mid = match['movie_id'] if match['match_status'] == 'matched' else None
            if mid is None:
                continue  # Ambiguous titles never exclude a guessed movie.
            self_id = memory.get('memory_id')
            if self_id is not None:
                result.movie_memory_ids[self_id] = mid
            if memory.get('sentiment') == 'dislike':
                if mid in positive_ids:
                    result.override_movie_ids.add(mid)
                    if memory.get('memory_id') is not None:
                        result.override_memory_ids.add(memory['memory_id'])
                elif memory.get('memory_id') in hard_ids or memory.get('confidence', {'weak': .4, 'medium': .6, 'strong': .8}.get(memory.get('strength'), .6)) >= DISLIKE_CONFIDENCE:
                    result.movie_ids.add(mid)
            if memory.get('seen') == 'yes' and (not policy.allow_rewatch or
                    (policy.rewatch_movie_ids and mid not in policy.rewatch_movie_ids)):
                if viewing is not None and memory['about'] == 'self':
                    # A voided adopted event must not be resurrected by its
                    # source memory. Later explicit new facts may exclude again.
                    voided_at = viewing['voided_memories'].get(memory.get('memory_id'))
                    if voided_at and voided_at >= (memory.get('updated_at') or ''):
                        continue
                    corrected_at = viewing['corrected_seen'].get(mid)
                    if corrected_at and corrected_at >= (memory.get('updated_at') or ''):
                        continue
                result.movie_ids.add(mid)
        # Extraction can legitimately update a stored dislike before selection.
        # Keep a read-only trace of the displaced preference for this response.
        for memory in getattr(policy, 'prior_dislikes', []):
            if memory['type'] == 'genre' and _genres(memory['value']) & desired:
                result.override_genres.update(_genres(memory['value']) & desired)
                result.override_memory_ids.add(memory['memory_id'])
            elif memory['type'] == 'movie' and memory.get('movie_id') in positive_ids:
                result.override_movie_ids.add(memory['movie_id'])
                result.override_memory_ids.add(memory['memory_id'])
        return result

    def allows(self, movie):
        return movie['movie_id'] not in self.movie_ids and not self.genres.intersection(g.casefold() for g in movie['genres'])

    def citations_support(self, card, memories, movie):
        """A valid ID cannot turn a conflicting negative fact into support."""
        for mid in card['used_memory_ids']:
            memory = memories[mid]
            if memory['sentiment'] != 'dislike':
                continue
            if memory['type'] == 'genre' and (_genres(memory['value']) - self.override_genres).intersection(g.casefold() for g in movie['genres']):
                return False
            if memory['type'] == 'movie' and self.movie_memory_ids.get(mid, memory.get('movie_id')) == movie['movie_id'] and movie['movie_id'] not in self.override_movie_ids:
                return False
        return True

    def overrides(self, movie):
        return movie['movie_id'] in self.override_movie_ids or bool(self.override_genres.intersection(g.casefold() for g in movie['genres']))

    def metadata(self):
        return {'version': VERSION, 'excluded_movie_ids': sorted(self.movie_ids),
                'excluded_genres': sorted(self.genres), 'overridden_memory_ids': sorted(self.override_memory_ids)}
