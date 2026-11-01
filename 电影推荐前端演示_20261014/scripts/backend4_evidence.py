"""Render recommendation reasons only from verified catalog evidence."""
from copy import deepcopy

from backend4_subjects import SubjectScopeError, LABELS, _GENRES, _HISTORY_CLAIM, _PREFERENCE_CLAIM, _memory_fact
from backend4_semantics import canonical_genres

VERSION = 'recommendation-evidence-v1'


def differentiate_reasons(cards, candidates, policy):
    if len(cards)<2:
        return cards
    films={m['movie_id']:m for m in candidates}
    for card in cards:
        movie=films[card['movie_id']]
        others=[films[c['movie_id']] for c in cards if c['movie_id']!=card['movie_id']]
        distinctive=set(canonical_genres(movie['genres']))-set(g for m in others for g in canonical_genres(m['genres']))
        if distinctive:
            names='、'.join(_GENRES.get(g,g) for g in sorted(distinctive)) if policy.chinese else ', '.join(sorted(distinctive))
            card['reason']+=policy.text(f'与本轮其他选择相比，本片还包含{names}类型。',f' Compared with the other picks, it also includes {names}.')
        elif movie['year'] is not None and all(m['year'] is not None for m in others):
            if all(movie['year']<m['year'] for m in others):
                card['reason']+=policy.text('这是本轮片单中年份最早的一部。',' This is the earliest-year film in this set.')
            elif all(movie['year']>m['year'] for m in others):
                card['reason']+=policy.text('这是本轮片单中年份最新的一部。',' This is the latest-year film in this set.')
    return cards


def verified_reasons(cards, *, memories, candidates, policy):
    by_id, films = {m['memory_id']:m for m in memories}, {m['movie_id']:m for m in candidates}
    result = deepcopy(cards)
    for card in result:
        movie, support = films[card['movie_id']], []
        genres = set(canonical_genres(movie['genres']))
        for mid in card['used_memory_ids']:
            m = by_id[mid]
            if m['about'] not in policy.subjects:
                raise SubjectScopeError('memory_subject_mismatch')
            if m['type']=='genre':
                values = set(canonical_genres([m['value']]))
                matches = values & genres
                if m['sentiment'] in ('like','want') and matches:
                    relation = policy.text('与影片类型匹配','matches the film genres')
                elif m['sentiment']=='dislike' and not matches:
                    relation = policy.text('影片避开了这些类型','the film avoids these genres')
                elif m['sentiment']=='dislike' and matches<=policy.constraints.override_genres:
                    relation = policy.text('本轮明确要求覆盖这条历史偏好','the explicit current request overrides this saved dislike')
                else:
                    raise SubjectScopeError('unsupported_genre_evidence')
            elif m['type']=='movie' and m.get('seen')=='yes' and m.get('movie_id')!=movie['movie_id']:
                # A viewing fact supports avoiding a repeat, not a claim of taste.
                relation = policy.text('本片不是该已看影片','this is a different movie from the viewed film')
            elif m['type']=='movie' and m.get('movie_id')==movie['movie_id'] and m['sentiment'] in ('like','want'):
                relation = policy.text('与明确点名的影片一致','matches the explicitly named film')
            else:
                raise SubjectScopeError('catalog_cannot_verify_evidence')
            support.append(_memory_fact(m,policy.chinese)+'，'+relation if policy.chinese else _memory_fact(m,False)+'; '+relation)
        if not support and (_HISTORY_CLAIM.search(card['reason']) or _PREFERENCE_CLAIM.search(card['reason'])):
            current = [m for m in policy.current_preferences if m.get('about') in policy.subjects and m['type']=='genre'
                       and m.get('sentiment') in ('like','want') and set(canonical_genres([m['value']])) & genres]
            if not current:
                raise SubjectScopeError('uncited_historical_preference')
            support = [_memory_fact(m,policy.chinese) for m in current]
        # Model prose cannot invent cast, runtime, ratings, availability or plot.
        names = '、'.join(_GENRES.get(g,g) for g in sorted(genres)) if policy.chinese else ', '.join(sorted(genres))
        title = movie['title']
        year = movie.get('year')
        requested = set(canonical_genres(policy.request.get('genres',[]))) & genres
        if policy.chinese:
            base = f'《{title}》'+(f'（{year}）' if year is not None else '')+(f'的已知类型是{names}。' if names else '来自本轮有效候选。')
            if movie.get('web_sources'):
                base = '网页资料显示，' + base
            match = '符合本轮'+ '、'.join(_GENRES.get(g,g) for g in sorted(requested))+'类型要求。' if requested else ''
            card['reason'] = ('记忆依据：'+'；'.join(support)+'。' if support and card['used_memory_ids'] else '本轮输入依据：'+'；'.join(support)+'。' if support else '')+base+match
        else:
            base = title+(f' ({year})' if year is not None else '')+(f' has verified genres: {names}.' if names else ' is in the eligible catalog pool.')
            if movie.get('web_sources'):
                base = 'According to the web source, ' + base.replace('verified genres', 'listed genres')
            card['reason'] = ('Saved evidence: '+'; '.join(support)+'. ' if support and card['used_memory_ids'] else 'Current-message evidence: '+'; '.join(support)+'. ' if support else '')+base+(' It matches the requested genres.' if requested else '')
    return result
