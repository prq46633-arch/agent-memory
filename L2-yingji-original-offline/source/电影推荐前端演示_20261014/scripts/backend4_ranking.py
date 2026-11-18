"""Metadata-based retrieval, hard positive constraints and scoped top-k."""
from copy import deepcopy
import re

from backend4_semantics import canonical_genres, mentioned_genres
from backend4_feedback import adjustment

VERSION = 'scoped-feedback-ranking-v2'


def positive_requirements(message):
    clauses = re.split(r'[，,。！？!?；;\n]', re.sub(r'《[^》]*》|"[^"\n]*"', '', message))
    required, mode = [], 'any'
    for clause in clauses:
        match = re.search(r'只要|只能|必须|一定要|仅限|\b(?:only|must|strictly)\b', clause, re.I)
        if not match or re.search(r'不要|不是|不必|\bnot\b',clause[:match.start()],re.I):
            continue
        values = mentioned_genres(clause[match.end():])
        if values:
            required.extend(values)
            mode = 'all' if re.search(r'同时|而且|并且|兼具|和|且|\band\b',clause[match.end():],re.I) and not re.search(r'或者|或|\bor\b',clause[match.end():],re.I) else 'any'
    return list(dict.fromkeys(required)),mode


def required_match(movie, required, mode):
    genres = set(canonical_genres(movie['genres']))
    return not required or (set(required)<=genres if mode=='all' else bool(genres.intersection(required)))


def choose_memories(memories, request, subjects, k, movies=None):
    """No unrelated padding. Coverage is reserved before global score filling."""
    desired = set(canonical_genres((request.get('genres') or [])+(request.get('exclude_genres') or [])))
    similar = set()
    if movies is not None:
        for title in request.get('similar_to') or []:
            match = movies.match_movie(title)
            if match['match_status']=='matched':
                film = movies.get_movie(match['movie_id'])
                if film:
                    similar.update(canonical_genres(film['genres']))
    desired |= similar
    people = {x.casefold() for x in request.get('people') or []}
    styles = {x.casefold() for x in request.get('styles') or []}
    ranked, seen = [], set()
    for m in memories:
        if m['about'] not in subjects:
            continue
        key = (m['about'],m['type'],m.get('movie_id') or m['value'],m['sentiment'])
        values = set(canonical_genres([m['value']])) if m['type']=='genre' else set()
        relevant = (1.0 if values & desired else .5 if not desired and values else 0)
        if m['type'] in ('actor','director') and m['value'].casefold() in people:
            relevant = 1
        if m['type']=='style' and m['value'].casefold() in styles:
            relevant = 1
        if m['type']=='movie' and (m.get('movie_title') or m['value']) in (request.get('similar_to') or []):
            relevant = 1
        if request.get('_memory_query')=='all' or (request.get('_memory_query')=='seen' and m['type']=='movie'):
            relevant = 1
        if relevant <= 0:
            continue
        score = 0.65*relevant + 0.25*m['confidence'] + (0.10 if m['layer']=='short' else 0)
        item = deepcopy(m)
        item.update(score=round(score,4),match_reason='本轮相关偏好；按人物保留覆盖' if len(subjects)>1 else '与本轮需求或通用选片任务相关')
        ranked.append((score,m.get('updated_at') or '',m['memory_id'],key,item))
    ranked.sort(key=lambda x:(x[1],-x[2]),reverse=True)
    ranked.sort(key=lambda x:-x[0])
    dedup = []
    for row in ranked:
        if row[3] not in seen:
            seen.add(row[3]); dedup.append(row[4])
    selected = []
    for subject in subjects:
        item = next((m for m in dedup if m['about']==subject),None)
        if item is not None and len(selected)<k:
            selected.append(item)
    ids = {m['memory_id'] for m in selected}
    selected.extend(m for m in dedup if m['memory_id'] not in ids)
    return selected[:k]


def rank_candidates(candidates, policy, movies, target):
    """Union task/preference/similar/exploration routes, then diversify."""
    desired = set(canonical_genres(policy.request.get('genres',[])))
    similar = set()
    for title in policy.request.get('similar_to') or []:
        match = movies.match_movie(title)
        if match['match_status']=='matched':
            movie = movies.get_movie(match['movie_id'])
            if movie:
                similar.update(canonical_genres(movie['genres']))
    prefs = {}
    for m in policy.selected_memories:
        if m['type']=='genre':
            weight = (1 if m['sentiment'] in ('like','want') else -1 if m['sentiment']=='dislike' else 0)*m['confidence']
            for g in canonical_genres([m['value']]):
                prefs[g]=prefs.get(g,0)+weight
    # A purely generic cold start preserves the deterministic exploration order.
    learned = getattr(policy, 'feedback', {})
    if not desired and not similar and not prefs and not learned.get('count'):
        return candidates[:target]
    def score(movie):
        gs = set(canonical_genres(movie['genres']))
        return 4*len(gs&desired)+2*len(gs&similar)+sum(prefs.get(g,0) for g in gs)+adjustment(movie, learned)
    scored = sorted(enumerate(candidates),key=lambda x:(-score(x[1]),x[0]))
    # Keep 20% eligible exploration, never outside hard constraints.
    relevant = [m for _,m in scored if score(m)>0]
    take = min(len(relevant),max(policy.target,round(target*.8)))
    pool = relevant[:take]
    ids = {m['movie_id'] for m in pool}
    pool.extend(m for m in candidates if m['movie_id'] not in ids)
    pool = pool[:target]
    ordered = []
    while pool:
        def diverse(movie):
            genres = set(canonical_genres(movie['genres']))
            overlap = max((len(genres & set(canonical_genres(m['genres'])))/max(1,len(genres | set(canonical_genres(m['genres'])))) for m in ordered),default=0)
            return score(movie)-.3*overlap
        winner = max(range(len(pool)),key=lambda i:diverse(pool[i]))
        ordered.append(pool.pop(winner))
    return ordered
