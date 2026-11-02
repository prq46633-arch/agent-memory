"""Real HTTP/SQLite viewing lifecycle, replay, isolation and strategy boundary."""
import importlib.util
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
import uuid

PROJECT=Path(__file__).resolve().parents[1]
BACKEND=PROJECT/'local-real/backend-runtime'
sys.path[:0]=[str(BACKEND/'src'),str(BACKEND),str(PROJECT/'scripts')]
from fastapi.testclient import TestClient
from backend4_policy import create_app
from strategy_recommendation.api.config import AppConfig
from strategy_recommendation.api.mock_dependencies import MOCK_DEPENDENCIES
from strategy_recommendation.request_coordinator import ExecutionConfig


class ViewingTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        root=Path(temp.name);self.db=root/'memory.db';movies=root/'movies.db'
        with closing(sqlite3.connect(movies)) as c,c:
            c.execute('CREATE TABLE movies(movie_id INTEGER PRIMARY KEY,title TEXT,year INTEGER,genres TEXT)')
            c.executemany('INSERT INTO movies VALUES(?,?,?,?)',[(i,f'Film {i}',2000+i,'["Comedy"]') for i in range(1,12)])
        spec=importlib.util.spec_from_file_location('viewing_catalog_'+uuid.uuid4().hex,BACKEND/'movie_matcher.py')
        self.module=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.module)
        self.config=AppConfig(self.db,movies,ExecutionConfig(10,7,3,10,MOCK_DEPENDENCIES.profile),cors_origins=('http://127.0.0.1:8765',))
        self.client=self.client_for()
        self.seq=0

    def client_for(self):
        c=TestClient(create_app(self.config,movie_module=self.module,dependencies=MOCK_DEPENDENCIES));c.__enter__()
        self.addCleanup(c.__exit__,None,None,None);return c

    def detail(self,mid=1,uid=7,client=None):
        r=(client or self.client).get(f'/api/v1/users/{uid}/viewing/movies/{mid}')
        self.assertEqual(r.status_code,200,r.text);return r.json()

    def action(self,action,mid=1,uid=7,**extra):
        body={'request_id':uuid.uuid4().hex,'movie_id':mid,'action':action,'version':self.detail(mid,uid)['version'],**extra}
        r=self.client.post(f'/api/v1/users/{uid}/viewing/actions',json=body)
        self.assertEqual(r.status_code,200,r.text);return r.json()

    def test_wanted_watched_opinion_and_restart_are_independent(self):
        self.action('want');self.assertTrue(self.detail()['wanted']);self.assertEqual(self.detail()['watch_count'],0)
        self.action('watched',watched_on=None)
        m=self.detail();self.assertEqual((m['wanted'],m['watch_count'],m['sentiment']),(False,1,'neutral'))
        self.assertIsNone(m['viewings'][0]['watched_on'])
        self.action('rate',sentiment='like');self.action('want')
        self.assertEqual(self.detail(client=self.client_for())['sentiment'],'like')
        self.assertTrue(self.detail()['wanted']);self.assertEqual(self.detail()['watch_count'],1)
        self.assertEqual(self.detail(uid=8)['watch_count'],0)

    def test_exact_replay_conflict_and_stale_writes(self):
        body={'request_id':'one','movie_id':1,'action':'watched','version':0}
        url='/api/v1/users/7/viewing/actions'
        first=self.client.post(url,json=body);self.assertEqual(first.status_code,200,first.text)
        self.assertEqual(self.client.post(url,json=body).json(),first.json())
        self.assertEqual(self.detail()['watch_count'],1)
        self.assertEqual(self.client.post(url,json={**body,'action':'want'}).status_code,409)
        self.assertEqual(self.client.post(url,json={**body,'request_id':'two'}).status_code,409)

    def test_rewatch_date_correction_and_undo_preserve_events(self):
        self.action('watched',watched_on='2020-01-01');second=self.action('rewatch',watched_on='2021-01-02')
        self.assertEqual(self.detail()['watch_count'],2)
        event=self.detail()['viewings'][0]['event_id']
        self.action('date',event_id=event,watched_on='2021-01-03')
        removed=self.action('void',event_id=event)
        self.assertEqual(self.detail()['watch_count'],1)
        self.action('undo',target_request_id=removed['request_id'])
        self.assertEqual(self.detail()['watch_count'],2)
        self.assertEqual(self.detail()['viewings'][0]['watched_on'],'2021-01-03')
        url='/api/v1/users/7/viewing/actions'
        r=self.client.post(url,json={'request_id':'undo-old','movie_id':1,'action':'undo','version':self.detail()['version'],'target_request_id':second['request_id']})
        self.assertEqual(r.status_code,409)

    def test_undo_watched_restores_wanted_and_never_deletes_memory_or_chat(self):
        self.action('want');result=self.action('watched')
        self.action('undo',target_request_id=result['request_id'])
        self.assertTrue(self.detail()['wanted']);self.assertEqual(self.detail()['watch_count'],0)
        with closing(sqlite3.connect(self.db)) as c:
            self.assertEqual(c.execute('SELECT count(*) FROM app_viewings').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT count(*) FROM messages').fetchone()[0],0)
            self.assertEqual(c.execute('SELECT count(*) FROM memories').fetchone()[0],0)

    def test_invalid_dates_films_unknown_fields_and_foreign_event_do_not_write(self):
        self.action('watched',uid=8)
        foreign=self.detail(uid=8)['viewings'][0]['event_id']
        url='/api/v1/users/7/viewing/actions'
        base={'request_id':'bad','movie_id':1,'action':'watched','version':0}
        for fields in ({'watched_on':'2099-01-01'},{'watched_on':'2020-02-30'},{'movie_id':True},{'movie_id':999},{'action':'unknown'},{'user_id':8},{'version':True}):
            r=self.client.post(url,json={**base,**fields});self.assertIn(r.status_code,(400,404),r.text)
        r=self.client.post(url,json={**base,'action':'void','event_id':foreign});self.assertEqual(r.status_code,404)
        self.assertEqual(self.detail()['version'],0)

    def test_catalog_search_filters_pagination_and_escaped_wildcards(self):
        r=self.client.get('/api/v1/viewing/catalog?q=Film%201&limit=2').json()
        self.assertEqual(r['total'],3);self.assertEqual(len(r['movies']),2)
        self.assertEqual(self.client.get('/api/v1/viewing/catalog?q=%25').json()['total'],0)
        self.action('want',mid=1);self.action('watched',mid=2);self.action('rate',mid=3,sentiment='dislike')
        for f,expected in [('wanted',1),('watched',2),('rated',3)]:
            r=self.client.get('/api/v1/users/7/viewing',params={'filter':f}).json()
            self.assertEqual([x['movie_id'] for x in r['items']],[expected])
            self.assertEqual(r['counts'],{'wanted':1,'watched':1,'rated':1})
        self.assertEqual(self.client.get('/api/v1/users/8/viewing').json()['total'],0)

    def test_import_only_self_resolved_once_and_manual_state_wins(self):
        self.action('want',mid=1)
        with closing(sqlite3.connect(self.db)) as c,c:
            for about,mid,value in [('self',1,'Film 1'),('partner',2,'Film 2'),('self',3,'Film 3'),('self',None,'Unresolved')]:
                c.execute("INSERT INTO memories(user_id,about,layer,type,value,movie_id,movie_title,seen,sentiment,confidence) VALUES(?,?,'event','movie',?,?,?,'yes','like',1)",(7,about,value,mid,value))
        r=self.client.post('/api/v1/users/7/viewing/import',json={'confirm':True});self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json(),{'imported':1,'unresolved':1})
        self.assertEqual(self.detail(1)['watch_count'],0);self.assertEqual(self.detail(2)['watch_count'],0)
        self.assertEqual(self.detail(3)['watch_count'],1)
        self.client.post('/api/v1/users/7/viewing/import',json={'confirm':True})
        self.assertEqual(self.detail(3)['watch_count'],1)

    def test_recommendation_filters_watched_and_disliked_but_no_keeps_baseline(self):
        self.action('watched',mid=1);self.action('rate',mid=2,sentiment='dislike')
        sid=self.client.post('/api/v1/sessions',json={'user_id':7,'request_id':'session'}).json()['session_id']
        for strategy in ('all','selective'):
            result=self.client.post('/api/v1/chat',json={'user_id':7,'session_id':sid,'request_id':strategy,'strategy':strategy,'message':'Recommend 3 films'})
            self.assertEqual(result.status_code,200,result.text)
            self.assertFalse({1,2}&{m['movie_id'] for m in result.json()['recommendations']})
        from unittest.mock import patch
        with patch('backend4_viewing.recommendation_exclusions',side_effect=AssertionError('No must not read viewing history')):
            result=self.client.post('/api/v1/chat',json={'user_id':7,'session_id':sid,'request_id':'no','strategy':'no','message':'Recommend 3 films'})
            self.assertEqual(result.status_code,200,result.text)


if __name__=='__main__':unittest.main()
