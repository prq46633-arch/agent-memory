"""Manual/import routes against real SQLite, with no external model calls."""
from contextlib import closing
from copy import deepcopy
import importlib.util
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

PROJECT=Path(__file__).resolve().parents[1]
BACKEND=PROJECT/'local-real/backend-runtime'
sys.path[:0]=[str(BACKEND/'src'),str(BACKEND),str(PROJECT/'scripts')]
from fastapi.testclient import TestClient
from backend4_policy import create_app
from strategy_recommendation.api.config import AppConfig
from strategy_recommendation.api.mock_dependencies import MOCK_DEPENDENCIES,MockExtractor,MockRecommender
from strategy_recommendation.request_coordinator import ExecutionConfig
from strategy_recommendation.user_guard import acquire_user_guard


class MemoryInputTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name);self.db=root/'memories.db';movie=root/'movies.db'
        with closing(sqlite3.connect(movie)) as c,c:
            c.execute('CREATE TABLE movies(movie_id INTEGER PRIMARY KEY,title TEXT,year INTEGER,genres TEXT)')
            c.execute('INSERT INTO movies VALUES (1,\'Toy Story\',1995,\'["Animation"]\')')
        spec=importlib.util.spec_from_file_location('manual_catalog_'+uuid.uuid4().hex,BACKEND/'movie_matcher.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        self.config=AppConfig(self.db,movie,ExecutionConfig(5,7,3,10,MOCK_DEPENDENCIES.profile),cors_origins=('http://127.0.0.1:8765',))
        self.module=module;self.app=create_app(self.config,movie_module=module,dependencies=MOCK_DEPENDENCIES)
        self.client=TestClient(self.app);self.client.__enter__();self.addCleanup(self.client.__exit__,None,None,None)

    def body(self,**changes):
        return {'request_id':uuid.uuid4().hex,'session_id':None,'source_text':'用户明确手动填写的偏好',
                'candidates':[{'about':'self','layer':'long','type':'genre','value':'sci-fi','sentiment':'like','strength':'strong'}],**changes}

    def save(self,body=None,uid=7):
        return self.client.post(f'/api/v1/users/{uid}/memories',json=body or self.body())

    def rows(self,table):
        with closing(sqlite3.connect(self.db)) as c:
            return c.execute(f'SELECT * FROM {table} ORDER BY rowid').fetchall()

    def session(self,uid=7):
        return self.client.post('/api/v1/sessions',json={'user_id':uid,'request_id':uuid.uuid4().hex}).json()['session_id']

    def test_standalone_manual_write_replay_and_source_do_not_create_chat_or_session(self):
        body=self.body();before={t:self.rows(t) for t in ('sessions','messages','processed_turns','turn_requests')}
        one=self.save(body);self.assertEqual(one.status_code,200,one.text)
        m=one.json()['memories'][0];self.assertEqual((m['about'],m['confidence'],m['source_text'],m['session_id']),('self',.8,body['source_text'],None))
        self.assertEqual(self.save(body).json(),one.json());self.assertEqual(len(self.rows('memories')),1)
        self.assertEqual(len(self.rows('memory_log')),1)
        for t,rows in before.items():self.assertEqual(self.rows(t),rows)
        changed=self.save({**body,'source_text':'changed'})
        self.assertEqual((changed.status_code,changed.json()['code']),(409,'memory_input_conflict'))
        self.assertEqual(self.client.get('/api/v1/users/8/memories').status_code,404)

    def test_existing_fact_reinforces_and_changed_attitude_updates(self):
        self.save();two=self.save();self.assertEqual(two.status_code,200,two.text)
        self.assertAlmostEqual(two.json()['memories'][0]['confidence'],.86)
        b=self.body();b['candidates'][0]['sentiment']='dislike'
        third=self.save(b);self.assertEqual(third.status_code,200,third.text)
        self.assertEqual(third.json()['memories'][0]['sentiment'],'dislike');self.assertEqual(len(self.rows('memories')),1)

    def test_short_term_scope_ownership_and_session_end_expiry(self):
        b=self.body();b['candidates'][0]['layer']='short'
        self.assertEqual(self.save(b).status_code,400);self.assertEqual(self.rows('memories'),[])
        b['session_id']=self.session(8);self.assertEqual(self.save(b).status_code,404)
        b['session_id']=self.session();r=self.save(b);self.assertEqual(r.status_code,200,r.text)
        self.client.post(f'/api/v1/sessions/{b["session_id"]}/end',json={'user_id':7})
        m=self.client.get('/api/v1/users/7/memories?status=all').json()['memories'][0]
        self.assertEqual(m['status'],'expired');self.assertEqual(self.save(b).json(),r.json())
        b['request_id']=uuid.uuid4().hex;self.assertEqual(self.save(b).status_code,400)

    def test_movie_event_resolution_and_whole_batch_rejection(self):
        c={'about':'partner','layer':'event','type':'movie','value':'Toy Story','movie_title':'Toy Story','movie_year':1995,'seen':'yes','sentiment':'like'}
        r=self.save(self.body(candidates=[c]));self.assertEqual(r.status_code,200,r.text)
        m=r.json()['memories'][0];self.assertEqual((m['about'],m['layer'],m['movie_id'],m['seen']),('partner','event',1,'yes'))
        before=self.rows('memories');bad=self.body(candidates=[self.body()['candidates'][0],{**c,'layer':'long'}])
        self.assertEqual(self.save(bad).status_code,400);self.assertEqual(self.rows('memories'),before)
        for invalid in ({'certainty':True},{'movie_year':True},{'intent':'forget'},{'movie_id':99}):
            self.assertEqual(self.save(self.body(candidates=[{**c,**invalid}])).status_code,400)

    def test_guard_and_cors(self):
        with acquire_user_guard(7):self.assertEqual(self.save().status_code,409)
        self.assertEqual(self.rows('memories'),[])
        r=self.client.options('/api/v1/users/7/memories',headers={'Origin':'http://127.0.0.1:8765','Access-Control-Request-Method':'POST','Access-Control-Request-Headers':'Content-Type'})
        self.assertEqual(r.status_code,200)

    def test_mock_preview_is_explicitly_unavailable_without_creating_user(self):
        r=self.client.post('/api/v1/users/7/memories/preview',json={'text':'I like comedy.'})
        self.assertEqual((r.status_code,r.json()['code']),(503,'memory_preview_unavailable'))
        self.assertEqual(self.rows('users'),[])

    def test_preview_is_write_free_and_only_explicitly_selected_candidates_are_saved(self):
        calls=[];settings=object()
        def extract(**kwargs):
            calls.append(kwargs)
            return {'status':'ok','source_text':kwargs['current_message'],'candidates':[
                {'intent':'assert','about':'self','layer':'long','type':'genre','value':'comedy','sentiment':'like','strength':'strong','seen':'unknown','evidence':'I like comedy'},
                {'intent':'assert','about':'partner','layer':'long','type':'genre','value':'romance','sentiment':'like','strength':'medium','seen':'unknown','evidence':'my partner likes romance'}]}
        real=SimpleNamespace(mode='real',config=SimpleNamespace(extractor=settings),extractor=MockExtractor,recommender=MockRecommender,
                             load_extractor=lambda s:SimpleNamespace(settings=s,call=extract))
        before={t:self.rows(t) for t in ('users','memories','memory_log','messages','turn_requests','processed_turns','sessions')}
        with patch.object(self.app.state.runtime,'dependencies',real):
            r=self.client.post('/api/v1/users/7/memories/preview',json={'text':'I like comedy; my partner likes romance.'})
        self.assertEqual(r.status_code,200,r.text);self.assertEqual(len(r.json()['candidates']),2)
        self.assertIsNone(calls[0]['session_id']);self.assertIsNone(calls[0]['recent_dialogue'])
        for t,rows in before.items():self.assertEqual(self.rows(t),rows)
        saved=self.save(self.body(source_text=r.json()['source_text'],candidates=[r.json()['candidates'][1]]))
        self.assertEqual(saved.status_code,200,saved.text);self.assertEqual(saved.json()['memories'][0]['about'],'partner')
        self.assertEqual(len(self.rows('memories')),1)

    def test_preview_failure_never_writes(self):
        settings=object();real=SimpleNamespace(mode='real',config=SimpleNamespace(extractor=settings),extractor=MockExtractor,recommender=MockRecommender,
            load_extractor=lambda s:SimpleNamespace(settings=s,call=lambda **kw:{'status':'error','source_text':kw['current_message'],'candidates':[]}))
        with patch.object(self.app.state.runtime,'dependencies',real):
            r=self.client.post('/api/v1/users/7/memories/preview',json={'text':'Example'})
        self.assertEqual(r.status_code,502);self.assertEqual(self.rows('users'),[]);self.assertEqual(self.rows('memories'),[])


if __name__=='__main__':unittest.main()
