"""Current-message evidence and transactional memory corrections."""
from copy import deepcopy
import json
import re

from storage_memory.store import MemoryStore

VERSION = 'evidence-scoped-memory-v1'
GENRES = dict(zip(('动作','冒险','动画','儿童','喜剧','犯罪','纪录','剧情','奇幻','黑色电影','恐怖','歌舞','悬疑','爱情','科幻','惊悚','战争','西部'),
                 ('action','adventure','animation','children','comedy','crime','documentary','drama','fantasy','film-noir','horror','musical','mystery','romance','sci-fi','thriller','war','western')))
ALIASES = {**GENRES, **{v:v for v in GENRES.values()}, 'science fiction':'sci-fi', 'romantic':'romance', 'comedies':'comedy', 'kids':'children'}
TEMPORARY = re.compile(r'今天|今晚|这次|本轮|本次|这轮|暂时|现在只|只要|仅限|\b(?:today|tonight|this time|for now|only)\b', re.I)
UNCERTAIN = re.compile(r'如果|假如|假设|是否|是不是|要不要|\b(?:if|suppose|whether)\b', re.I)
UNSEEN = re.compile(r'没(?:有)?看过|未看过|其实没看|\b(?:haven.t|have not|never)\s+(?:seen|watched)\b', re.I)
HARD = re.compile(r'绝不|坚决不|禁止|不要再推荐|永远不|必须排除|\b(?:never recommend|must exclude|strictly avoid)\b', re.I)


def initialize_semantics(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS app_memory_evidence (
        evidence_id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
        memory_id INTEGER NOT NULL REFERENCES memories(memory_id), session_id INTEGER,
        source_text TEXT NOT NULL, evidence TEXT NOT NULL, strength TEXT NOT NULL,
        temporal TEXT NOT NULL, hard_negative INTEGER NOT NULL, correction INTEGER NOT NULL,
        supersedes_id INTEGER, created_at TEXT NOT NULL)''')
    conn.execute('CREATE INDEX IF NOT EXISTS idx_memory_evidence ON app_memory_evidence(user_id,memory_id,evidence_id)')


def canonical_genres(values):
    result = []
    for value in values or []:
        for part in value.casefold().split('|'):
            canonical = ALIASES.get(part.strip(), part.strip())
            if canonical in GENRES.values() and canonical not in result:
                result.append(canonical)
    return result


def mentioned_genres(text):
    found = []
    for alias, value in ALIASES.items():
        pattern = re.escape(alias) if re.search(r'[\u4e00-\u9fff]', alias) else r'\b'+re.escape(alias)+r'\b'
        match = re.search(pattern, text, re.I)
        if match:
            found.append((match.start(), value))
    return list(dict.fromkeys(v for _,v in sorted(found)))


def evidence_clause(candidate, message):
    evidence = candidate.get('evidence') or message
    if evidence not in message:
        return None
    # Recover the surrounding current-message clause. An extractor may quote
    # "喜欢恐怖" from "不喜欢恐怖"; the prefix still controls the assertion.
    clauses = [s.strip() for s in re.split(r'[，,。！？!?；;\n]|但是|不过|但', message) if s.strip()]
    if candidate.get('type') == 'genre':
        values = set(canonical_genres([candidate.get('value','')]))
        matched = [s for s in clauses if values.intersection(mentioned_genres(s))]
    elif candidate.get('type') == 'movie':
        title = candidate.get('movie_title') or candidate.get('value','')
        matched = [s for s in clauses if title.casefold() in s.casefold()]
    else:
        matched = [s for s in clauses if candidate.get('value','').casefold() in s.casefold()]
    if len(matched)==1:
        return matched[0]
    linked=[s for s in matched if evidence in s or s in evidence]
    if len(linked)==1:
        return linked[0]
    if len(matched)>1:
        if candidate.get('about')=='partner':
            scoped=[s for s in matched if re.search(r'伴侣|女朋友|男朋友|\bpartner\b',s,re.I)]
        else:
            scoped=[s for s in matched if re.search(r'我(?!的|伴侣)|\bI\b',s,re.I) and not re.search(r'伴侣|女朋友|男朋友|\bpartner\b',s,re.I)]
        return scoped[0] if len(scoped)==1 else None
    return evidence


def normalize_extraction(payload, message):
    """Narrow ambiguous assertions; never treat quoted/conditional speech as fact."""
    if not isinstance(payload, dict) or payload.get('status') not in ('ok','empty'):
        return payload
    result = deepcopy(payload)
    candidates = []
    expanded=[]
    for c in result.get('candidates',[]):
        values=canonical_genres([c.get('value','')]) if c.get('type')=='genre' else []
        if len(values)>1:
            expanded.extend({**c,'value':value} for value in values)
        else: expanded.append(c)
    for c in expanded:
        evidence = evidence_clause(c, message)
        if not evidence or UNCERTAIN.search(evidence) or evidence.endswith('吗') or re.search(re.escape(evidence)+r'\s*[？?]',message):
            continue
        if re.search(r'^(?:她|他|他们|她们)\s*(?:喜欢|不喜欢|想看|看过|没看过)',evidence) and not re.search(r'伴侣|女朋友|男朋友|孩子|朋友|家人',message):
            continue  # No current-message antecedent identifies this person.
        # Quoted speech is not the speaker's own preference assertion.
        if re.search(r'(?:他说|她说|有人说|引用|举例|例子|假话|\b(?:quote|someone said|example)\b)', evidence, re.I):
            continue
        if re.search(r'不是不|不再不|并非不|\bnot\s+(?:unhappy|dislike)\b',evidence,re.I):
            continue  # Double negation does not justify a guessed preference.
        c['evidence'] = evidence
        if c.get('type') != 'movie' and TEMPORARY.search(evidence) and not re.search(r'长期|永远|一贯|一直|\b(?:long.term|always|forever)\b',evidence,re.I):
            c['layer'] = 'short'
        if re.search(r'不太|有点|也许|可能|\b(?:slightly|maybe|perhaps)\b', evidence, re.I):
            c['strength'] = 'weak'
        if c.get('type')=='genre':
            values=set(canonical_genres([c.get('value','')]))
            # Anchor polarity to the mentioned genre, not a word elsewhere in
            # a multi-clause message. The evidence must identify this genre.
            if values.intersection(mentioned_genres(evidence)):
                negative=re.search(r'不(?:是)?(?:很|太)?喜欢|不想看|不要|排除|绝不看|讨厌|\b(?:dislike|avoid|don.t want|never recommend)\b',evidence,re.I)
                if negative:
                    c['sentiment']='dislike'
                elif re.search(r'喜欢|喜爱|偏爱|\b(?:like|love|prefer)\b',evidence,re.I):
                    c['sentiment']='like'
                elif re.search(r'想看|要看|\bwant to watch\b',evidence,re.I):
                    c['sentiment']='want'
                    if not re.search(r'长期|一直|\balways\b',evidence,re.I):
                        c['layer']='short'
        # A unique explicit subject in this evidence takes precedence over a
        # model's default self. Mixed-subject evidence is not guessed.
        if re.search(r'伴侣|女朋友|男朋友|老婆|老公|\b(?:my partner|my wife|my husband)\b', evidence, re.I) and not re.search(r'我(?!的)|\b(?:I|me)\b', evidence, re.I):
            c['about'] = 'partner'
        if c.get('type') == 'movie' and UNSEEN.search(evidence):
            c['seen'] = 'no'
        candidates.append(c)
    # Resolve this explicit correction entirely from the current sentence. No
    # assistant text or historical message is ever re-extracted.
    correction = re.search(r'(?:^|[。！!；;\n])\s*我(?:其实)?(?:没(?:有)?看过|未看过)\s*《([^》]+)》\s*[，,]?\s*是(?:我的)?(?:伴侣|女朋友|男朋友|老婆|老公)看过', message)
    if correction and (UNCERTAIN.search(message) or re.match(r'\s*(?:吗|么|[？?])',message[correction.end():])):
        correction=None
    if correction:
        result['_local_correction']=True
        title = correction.group(1)
        candidates = [c for c in candidates if c.get('type') != 'movie' or (c.get('movie_title') or c.get('value')) != title]
        for subject, seen in (('self','no'), ('partner','yes')):
            candidates.append({'intent':'assert','about':subject,'layer':'event','type':'movie','value':title,
                'movie_title':title,'movie_year':None,'seen':seen,'sentiment':'neutral','strength':'strong',
                'evidence':correction.group(0)})
    result['candidates'] = candidates
    result['status'] = 'ok' if candidates else 'empty'
    return result


class EvidenceMemoryStore(MemoryStore):
    def _maybe_promote(self, *args, **kwargs):
        if getattr(self,'_temporary_assertion',False):
            return []
        return super()._maybe_promote(*args,**kwargs)

    def _apply_one(self, user_id, session_id, index, c, source):
        self._temporary_assertion = bool(TEMPORARY.search(c.get('evidence') or source))
        changes = super()._apply_one(user_id, session_id, index, c, source)
        if not changes or changes[0]['op'] == 'rejected':
            return changes
        mid = changes[0]['memory_id']
        evidence = c.get('evidence') or source
        correction = c.get('type') == 'movie' and c.get('seen') == 'no' and (bool(UNSEEN.search(evidence)) or getattr(self,'_manual_input',False))
        if correction and self._snapshot(mid)['seen'] != 'no':
            changes.append(self._update_memory(mid, session_id, 'update', '用户明确纠正未看过', seen='no', source_text=source))
        if self.conn.execute("SELECT 1 FROM sqlite_master WHERE name='app_memory_evidence'").fetchone():
            previous = self.conn.execute('SELECT evidence_id FROM app_memory_evidence WHERE user_id=? AND memory_id=? ORDER BY evidence_id DESC LIMIT 1', (user_id,mid)).fetchone()
            self.conn.execute('''INSERT INTO app_memory_evidence
                (user_id,memory_id,session_id,source_text,evidence,strength,temporal,hard_negative,correction,supersedes_id,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)''', (user_id,mid,session_id,source,evidence,c.get('strength','medium'),
                'session' if c['layer']=='short' else 'persistent',
                int(c.get('sentiment')=='dislike' and bool(HARD.search(evidence))),int(correction),previous[0] if previous else None,self.clock()))
        return changes


def evidence_store(store):
    return EvidenceMemoryStore(store.conn, store.cfg, store.clock, store.movie_matcher)


def hard_negative_ids(store, uid):
    if not store.conn.execute("SELECT 1 FROM sqlite_master WHERE name='app_memory_evidence'").fetchone():
        return set()
    return {r[0] for r in store.conn.execute('''SELECT e.memory_id FROM app_memory_evidence e JOIN memories m USING(memory_id)
        WHERE e.user_id=? AND m.user_id=? AND m.status='active' AND m.sentiment='dislike' AND e.hard_negative=1
        AND e.evidence_id=(SELECT max(x.evidence_id) FROM app_memory_evidence x WHERE x.memory_id=e.memory_id AND x.user_id=e.user_id)''', (uid,uid))}


def install_fact_routes(app):
    from fastapi import APIRouter,Request
    from types import SimpleNamespace
    from strategy_recommendation.api.routes import _runtime,_positive_query_id
    from strategy_recommendation.http_dto import HTTPDTOError
    from backend4_constraints import RecommendationConstraints
    router = APIRouter(prefix='/api/v1')
    @router.get('/users/{uid}/memory-facts')
    def facts(request:Request,uid:str,session_id:str=None):
        if set(request.query_params)!={'session_id'} or len(request.query_params.getlist('session_id'))!=1:
            raise HTTPDTOError('invalid_request')
        owner,sid = _positive_query_id(uid,'invalid_user_id'),_positive_query_id(session_id,'invalid_session_id')
        def read(r):
            r.store.get_session(owner,sid)
            policy = SimpleNamespace(options={'strategy':'all','storage':r.storage,'user_id':owner,'session_id':sid},
                subjects=('self','partner','child','friend','family','other'),request={},current_preferences=[],message='',allow_rewatch=False)
            scoped_constraints={}
            hard_ids = hard_negative_ids(r.store,owner)
            rows=[]
            for m in r.store.conn.execute('SELECT * FROM memories WHERE user_id=? ORDER BY memory_id',(owner,)):
                active = m['status']=='active' and (m['layer']!='short' or m['session_id']==sid)
                evidence = r.store.conn.execute('SELECT * FROM app_memory_evidence WHERE user_id=? AND memory_id=? ORDER BY evidence_id DESC LIMIT 1',(owner,m['memory_id'])).fetchone()
                if m['about'] not in scoped_constraints:
                    policy.subjects=(m['about'],)
                    scoped_constraints[m['about']]=RecommendationConstraints.for_turn(policy,r.movies)
                rows.append({'memory_id':m['memory_id'],'about':m['about'],'active_for_session':active,
                    'hard_negative':active and m['memory_id'] in hard_ids,
                    'seen_exclusion':active and m['type']=='movie' and m['seen']=='yes' and m['movie_id'] in scoped_constraints[m['about']].movie_ids,
                    'evidence':dict(evidence) if evidence else None,
                    'scope': 'current_session' if m['layer']=='short' else 'persistent',
                    'source_status':m['status']})
            return {'user_id':owner,'session_id':sid,'facts':rows,'viewing_rule':'effective_union_with_explicit_corrections'}
        return _runtime(request).run_sync(read)
    app.include_router(router)
