"""Real HTTP/SQLite coverage for the five optimization areas; offline models."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch
import uuid

PROJECT=Path(__file__).resolve().parents[1]
BACKEND=PROJECT/'local-real/backend-runtime'
sys.path[:0]=[str(BACKEND/'src'),str(BACKEND),str(PROJECT/'scripts')]
from fastapi.testclient import TestClient
from backend4_policy import create_app
from backend4_semantics import normalize_extraction
from backend4_ranking import choose_memories
from strategy_recommendation.api.config import AppConfig
from strategy_recommendation.api.mock_dependencies import DependencyFactories, MockExtractor
from strategy_recommendation.request_coordinator import ExecutionConfig
from strategy_recommendation.chat_turn import DependencyFailure
from test_backend4_policy import RecordingRecommender


class InputExtractor(MockExtractor):
    def __init__(self):
        self.candidates=[];self.request={}
    def extract(self, *, message):
        return {'status':'ok' if self.candidates else 'empty','source_text':message,
            'candidates':[{**deepcopy(c),'evidence':c.get('evidence',message)} for c in self.candidates],
            'current_request':deepcopy(self.request)}


class OptimizationHTTP(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        root=Path(temp.name);self.db=root/'memories.db';movies=root/'movies.db'
        with closing(sqlite3.connect(movies)) as conn,conn:
            conn.execute('CREATE TABLE movies(movie_id INTEGER PRIMARY KEY,title TEXT,year INTEGER,genres TEXT)')
            conn.executemany('INSERT INTO movies VALUES(?,?,?,?)',[(n,f'Film {n}',1990+n,
                json.dumps(['Comedy'] if n%2 else ['Horror'])) for n in range(1,41)])
            conn.execute('INSERT INTO movies VALUES(80,\'Rare Film\',2020,\'["Sci-Fi","Comedy"]\')')
        spec=importlib.util.spec_from_file_location('optimized_'+uuid.uuid4().hex,BACKEND/'movie_matcher.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        self.extractor,self.model=InputExtractor(),RecordingRecommender()
        dependencies=DependencyFactories('five-part-offline',lambda:self.extractor,lambda:self.model)
        config=AppConfig(self.db,movies,ExecutionConfig(10,7,3,10,dependencies.profile))
        self.app=create_app(config,movie_module=module,dependencies=dependencies)
        self.client=TestClient(self.app);self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)
        self.sid=self.client.post('/api/v1/sessions',json={'user_id':7,'request_id':'create'}).json()['session_id']
        self.last=None

    def chat(self,message='推荐三部电影',strategy='selective',rid=None):
        self.last={'user_id':7,'session_id':self.sid,'request_id':rid or uuid.uuid4().hex,'strategy':strategy,'message':message}
        result=self.client.post('/api/v1/chat',json=self.last)
        self.assertEqual(result.status_code,200,result.text)
        return result.json()

    def seed(self,value='comedy',about='self',**extra):
        candidate={'about':about,'layer':'long','type':'genre','value':value,'sentiment':'like','strength':'strong',**extra}
        result=self.client.post('/api/v1/users/7/memories',json={'request_id':uuid.uuid4().hex,
            'source_text':extra.pop('source_text','Synthetic explicit memory'), 'candidates':[candidate]})
        self.assertEqual(result.status_code,200,result.text)
        return result.json()['memories'][0]

    def lookup(self,rid=None,uid=7,sid=None):
        return self.client.get(f'/api/v1/users/{uid}/requests/{rid or self.last["request_id"]}',params={'session_id':sid or self.sid})

    def rows(self):
        with closing(sqlite3.connect(self.db)) as conn:
            return {table:conn.execute('SELECT * FROM '+table+' ORDER BY rowid').fetchall() for table in
                ('memories','messages','processed_turns','turn_requests','app_request_traces','app_memory_evidence')}

    def test_status_lookup_returns_exact_receipt_without_writes_or_models(self):
        original=self.chat()
        before=self.rows();calls=len(self.model.prompts)
        result=self.lookup();self.assertEqual(result.status_code,200,result.text)
        state=result.json();self.assertEqual(state['response'],original);self.assertFalse(state['automatic_retry_allowed'])
        stages={s['stage'] for s in state['stages']}
        self.assertTrue({'registration','extraction','memory_write','memory_retrieval','recall','selection','validation','receipt'}<=stages)
        self.assertEqual(self.rows(),before);self.assertEqual(len(self.model.prompts),calls)
        replay=self.client.post('/api/v1/chat',json=self.last)
        self.assertEqual(replay.json(),original);self.assertEqual(len(self.model.prompts),calls)

    def test_lookup_rejects_foreign_scope_unknown_and_duplicate_query(self):
        self.chat()
        other=self.client.post('/api/v1/sessions',json={'user_id':8,'request_id':'other'}).json()['session_id']
        self.assertEqual(self.lookup(uid=8,sid=other).status_code,404)
        self.assertEqual(self.lookup(uid=8).status_code,404)
        self.assertEqual(self.lookup(rid='missing').status_code,404)
        path=f'/api/v1/users/7/requests/{self.last["request_id"]}?session_id={self.sid}&session_id={self.sid}'
        self.assertEqual(self.client.get(path).status_code,400)

    def test_failed_stage_and_confirmed_partial_writes_remain_queryable(self):
        self.model.override=lambda p: (_ for _ in ()).throw(DependencyFailure('test failure'))
        self.last={'user_id':7,'session_id':self.sid,'request_id':'failure','strategy':'all','message':'推荐一部电影'}
        result=self.client.post('/api/v1/chat',json=self.last)
        self.assertEqual(result.status_code,500)
        state=self.lookup().json();self.assertEqual(state['status'],'failed');self.assertIsNone(state['response'])
        self.assertTrue(any(s['stage']=='selection' and s['status']=='failed' for s in state['stages']))
        self.assertTrue(any(s['stage']=='user_message' and s['status']=='confirmed' for s in state['stages']))

    def test_in_progress_lookup_does_not_wait_for_model_or_take_over(self):
        started,release=Event(),Event()
        def block(p):
            started.set();release.wait(8)
            return {'recommendations':[]}
        self.model.override=block
        body={'user_id':7,'session_id':self.sid,'request_id':'blocked','strategy':'all','message':'推荐一部电影'}
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(self.client.post,'/api/v1/chat',json=body)
            try:
                self.assertTrue(started.wait(5))
                state=self.lookup(rid='blocked').json()
                self.assertEqual(state['status'],'in_progress');self.assertIsNone(state['response'])
                self.assertTrue(any(s['stage']=='memory_write' and s['status']=='confirmed' for s in state['stages']))
            finally: release.set()
            self.assertEqual(future.result().status_code,200)

    def test_temporary_dislike_stays_short_and_cannot_promote_on_repetition(self):
        self.extractor.candidates=[{'intent':'assert','about':'self','layer':'long','type':'genre','value':'horror','seen':'unknown','sentiment':'dislike','strength':'strong'}]
        for n in range(3):
            self.chat('今天不想看恐怖片，推荐一部电影')
            self.client.post(f'/api/v1/sessions/{self.sid}/end',json={'user_id':7})
            self.sid=self.client.post('/api/v1/sessions',json={'user_id':7,'request_id':'next-'+str(n)}).json()['session_id']
        records=self.client.get('/api/v1/users/7/memories?status=all').json()['memories']
        self.assertTrue(all(m['layer']=='short' for m in records))
        self.assertTrue(all(m['status']=='expired' for m in records))

    def test_only_this_turn_does_not_reverse_long_term_dislike_even_in_no_memory(self):
        self.seed('horror',sentiment='dislike')
        self.extractor.candidates=[{'intent':'assert','about':'self','layer':'long','type':'genre','value':'horror',
            'seen':'unknown','sentiment':'like','strength':'strong'}]
        result=self.chat('只要恐怖片，给我自己推荐一部电影','no')
        self.assertTrue(all('Horror' in c['genres'] for c in result['recommendations']))
        records=self.client.get('/api/v1/users/7/memories').json()['memories']
        self.assertEqual([(m['layer'],m['sentiment']) for m in records if m['layer']=='long'],[('long','dislike')])
        self.assertTrue(any(m['layer']=='short' and m['sentiment']=='like' for m in records))

    def test_explicit_unseen_and_subject_correction_updates_memory_and_history(self):
        self.seed(value='Film 1',type='movie',layer='event',movie_title='Film 1',movie_year=1991,seen='yes',sentiment='neutral')
        result=self.chat('我没看过《Film 1》，是伴侣看过')
        memories=self.client.get('/api/v1/users/7/memories').json()['memories']
        self.assertEqual({m['about']:m['seen'] for m in memories},{'self':'no','partner':'yes'})
        facts=self.client.get(f'/api/v1/users/7/memory-facts?session_id={self.sid}').json()['facts']
        self.assertTrue(all(f['evidence'] is not None for f in facts))
        self.assertTrue(any(f['evidence']['correction'] for f in facts if f['about']=='self'))
        again=self.client.post('/api/v1/chat',json=self.last).json()
        self.assertEqual(again,result)

    def test_hard_dislike_survives_confidence_decay_until_explicit_change(self):
        self.extractor.candidates=[{'intent':'assert','about':'self','layer':'long','type':'genre','value':'horror','seen':'unknown','sentiment':'dislike','strength':'strong'}]
        self.chat('我绝不看恐怖片，推荐一部电影')
        with closing(sqlite3.connect(self.db)) as conn,conn:
            conn.execute('UPDATE memories SET confidence=.1')
        self.extractor.candidates=[]
        self.chat('再推荐一部电影')
        self.assertTrue(all('Horror' not in m['genres'] for m in self.model.prompts[-1]['candidates']))
        m=self.client.get('/api/v1/users/7/memories').json()['memories'][0]
        self.client.patch('/api/v1/memories/'+str(m['memory_id']),json={'user_id':7,'fields':{'sentiment':'neutral'}})
        self.chat('推荐三部电影')
        self.assertTrue(any('Horror' in m['genres'] for m in self.model.prompts[-1]['candidates']))

    def test_only_genre_is_hard_and_generic_like_is_soft(self):
        self.chat('只要恐怖片，推荐三部电影','no')
        self.assertTrue(all('Horror' in m['genres'] for m in self.model.prompts[-1]['candidates']))
        self.extractor.request={'genres':['Comedy']}
        self.chat('我平时喜欢喜剧，推荐三部电影','no')
        self.assertTrue(any('Horror' in m['genres'] for m in self.model.prompts[-1]['candidates']))
        self.assertEqual(self.model.prompts[-1]['candidates'][0]['genres'],['Comedy'])

    def test_combined_required_genres_and_empty_conflict_never_relax(self):
        result=self.chat('只要喜剧和科幻，推荐三部电影','no')
        self.assertEqual({m['movie_id'] for m in result['recommendations']},{80})
        self.extractor.request={'exclude_genres':['Comedy']}
        result=self.chat('只要喜剧，排除喜剧，推荐一部电影','no')
        self.assertFalse(result['recommendations']);self.assertIn('没有自动放宽',result['reply'])

    def test_rare_genre_recall_and_similar_route_use_actual_metadata(self):
        self.extractor.request={'genres':['Sci-Fi']}
        result=self.chat('想看科幻，推荐一部电影','no')
        self.assertEqual(result['recommendations'][0]['movie_id'],80)
        self.extractor.request={'similar_to':['Rare Film']}
        self.chat('推荐类似 Rare Film 的电影','no')
        self.assertTrue(set(self.model.prompts[-1]['candidates'][0]['genres']) & {'Sci-Fi','Comedy'})

    def test_selective_covers_both_people_and_does_not_pad_unrelated_traits(self):
        self.seed('comedy');self.seed('comedy',about='partner')
        self.seed('unrelated',type='trait')
        self.chat('为我和伴侣推荐三部电影')
        selected=self.model.prompts[-1]['memories']
        self.assertEqual({m['about'] for m in selected},{'self','partner'})
        self.assertTrue(all(m['type']=='genre' for m in selected));self.assertEqual(len(selected),2)

    def test_unrelated_saved_genre_is_not_forced_into_selective(self):
        self.seed('horror')
        self.extractor.request={'genres':['Comedy']}
        self.chat('推荐一部喜剧')
        self.assertEqual(self.model.prompts[-1]['memories'],[])

    def test_uncited_model_invented_runtime_cast_and_rating_are_not_returned(self):
        self.model.override=lambda p:{'recommendations':[{'movie_id':p['candidates'][0]['movie_id'],
            'reason':'导演 Nolan，主演 Tom，时长90分钟，评分9.8，Netflix可看','used_memory_ids':[]}]}
        result=self.chat('推荐一部电影')
        reason=result['recommendations'][0]['reason']
        for invented in ('Nolan','Tom','90','9.8','Netflix'):
            self.assertNotIn(invented,reason)
        self.assertIn('已知类型',reason)

    def test_false_positive_memory_citation_is_rejected_before_usage(self):
        memory=self.seed('horror')
        self.model.override=lambda p:{'recommendations':[{'movie_id':next(m['movie_id'] for m in p['candidates'] if 'Comedy' in m['genres']),
            'reason':'Matches preferences','used_memory_ids':[memory['memory_id']]}]}
        result=self.chat('推荐一部电影','all')
        self.assertEqual(result['status'],'partial_success');self.assertFalse(result['recommendations'])
        self.assertTrue(any(s['stage']=='validation' and s['status']=='failed' for s in self.lookup().json()['stages']))
        self.assertIsNone(self.client.get('/api/v1/users/7/memories').json()['memories'][0]['last_used_at'])

    def test_unsupported_hard_metadata_clarifies_without_model_selection(self):
        result=self.chat('必须90分钟以内，推荐一部电影')
        self.assertFalse(result['recommendations']);self.assertIn('无法核实',result['reply']);self.assertFalse(self.model.prompts)

    def test_valid_underfilled_model_output_is_completed_from_ranked_candidates(self):
        self.model.override=lambda p:{'recommendations':[]}
        result=self.chat('只要喜剧，推荐三部电影')
        self.assertEqual(len(result['recommendations']),3)
        self.assertTrue(all('本轮候选补充' in c['reason'] and 'Comedy' in c['genres'] for c in result['recommendations']))

    def test_no_history_reads_with_no_memory_even_after_all_extensions(self):
        self.seed('horror',sentiment='dislike')
        with patch('backend4_constraints.scoped_store',side_effect=AssertionError('Historical read')), \
             patch('backend4_viewing.recommendation_state',side_effect=AssertionError('Viewing read')):
            result=self.chat('推荐三部电影','no')
        self.assertTrue(result['recommendations']);self.assertEqual(self.model.prompts[-1]['memories'],[])

    def test_combined_genres_keep_separate_polarity_and_evidence(self):
        self.extractor.candidates=[{'intent':'assert','about':'self','layer':'long','type':'genre','value':'comedy|horror',
            'seen':'unknown','sentiment':'like','strength':'strong'}]
        self.chat('我喜欢喜剧但不要恐怖片，推荐一部电影')
        records=self.client.get('/api/v1/users/7/memories').json()['memories']
        self.assertEqual({m['value']:m['sentiment'] for m in records},{'comedy':'like','horror':'dislike'})

    def test_manual_seen_no_corrects_existing_fact_transactionally(self):
        self.seed(value='Film 1',type='movie',layer='event',movie_title='Film 1',movie_year=1991,seen='yes',sentiment='neutral')
        record=self.seed(value='Film 1',type='movie',layer='event',movie_title='Film 1',movie_year=1991,seen='no',sentiment='neutral')
        self.assertEqual(record['seen'],'no')

    def test_seen_query_selects_movie_events_in_selective(self):
        self.seed(value='Film 1',type='movie',layer='event',movie_title='Film 1',movie_year=1991,seen='yes',sentiment='neutral')
        self.chat('我看过哪些电影？')
        self.assertTrue(any(m['type']=='movie' for m in self.model.prompts[-1]['memories']))


class ReplyEvidence(unittest.TestCase):
    def test_short_extractor_evidence_does_not_remove_negation_or_quote_context(self):
        candidate={'intent':'assert','about':'self','type':'genre','layer':'long','value':'horror','seen':'unknown','sentiment':'like','strength':'strong','evidence':'喜欢恐怖片'}
        message='我不喜欢恐怖片。'
        result=normalize_extraction({'status':'ok','source_text':message,'candidates':[candidate]},message)
        self.assertEqual(result['candidates'][0]['sentiment'],'dislike')
        message='有人说我喜欢恐怖片。'
        self.assertFalse(normalize_extraction({'status':'ok','source_text':message,'candidates':[candidate]},message)['candidates'])

    def test_questions_and_conditional_corrections_do_not_create_facts(self):
        for message in ('如果我没看过《Film 1》，是伴侣看过。','我没看过《Film 1》，是伴侣看过吗？'):
            result=normalize_extraction({'status':'empty','source_text':message,'candidates':[]},message)
            self.assertEqual(result['candidates'],[])
        for message in ('我喜欢恐怖片吗？','我喜欢恐怖片？'):
            candidate={'intent':'assert','about':'self','type':'genre','layer':'long','value':'horror','seen':'unknown','sentiment':'like','strength':'strong','evidence':message}
            self.assertFalse(normalize_extraction({'status':'ok','source_text':message,'candidates':[candidate]},message)['candidates'])

    def test_explicit_local_correction_recovery_does_not_claim_nothing_was_saved(self):
        import test_dialogue as dialogue
        fixture=dialogue.Conversations();fixture.setUp()
        try:
            fixture.extractor.extract=lambda **kwargs: (_ for _ in ()).throw(DependencyFailure('unavailable'))
            fixture.model.plan['intent']='memory_update'
            result=fixture.chat('我没看过《Film 1》，是伴侣看过')
            self.assertNotIn('没有保存新的偏好',result['reply'])
            self.assertEqual({m['about']:m['seen'] for m in fixture.store.get_all_memories(7,fixture.sid)}, {'self':'no','partner':'yes'})
            self.assertTrue(fixture.payload('dialogue_reply')['extraction_confirmed'])
        finally:fixture.doCleanups()

    def test_recommendation_prose_cannot_reintroduce_unverified_runtime(self):
        import test_dialogue as dialogue
        fixture=dialogue.Conversations();fixture.setUp()
        try:
            fixture.recommend(1)
            fixture.model.reply={'reply':'这部电影由 Nolan 导演，90分钟，评分9.9。','used_memory_ids':[]}
            result=fixture.chat('推荐一部电影')
            self.assertNotIn('Nolan',result['reply']);self.assertNotIn('90',result['reply']);self.assertNotIn('9.9',result['reply'])
            self.assertIn('已核验条件',result['reply'])
        finally:fixture.doCleanups()


if __name__=='__main__':unittest.main()
