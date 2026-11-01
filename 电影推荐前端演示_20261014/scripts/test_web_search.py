"""Search evidence, online-only candidates, saved history, viewing and replay."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

PROJECT = Path(__file__).resolve().parents[1]
BACKEND = PROJECT/'local-real/backend-runtime'
sys.path[:0] = [str(BACKEND/'src'), str(BACKEND), str(PROJECT/'scripts')]
sys.dont_write_bytecode = True

from backend4_web_search import (LiteResults, SearchError, DuckDuckGoSearch, OnlineMovies,
    ONLINE_ID_BASE, normalize_sources, checked_movies, initialize_online_movies, provider_from_config)
from backend4_policy import create_app
from storage_memory.db import open_db
from strategy_recommendation.api.mock_dependencies import DependencyFactories, MockExtractor, MockRecommender
from strategy_recommendation.api.config import AppConfig
from strategy_recommendation.request_coordinator import ExecutionConfig
from fastapi.testclient import TestClient

SOURCE = {'title': 'New Web Film (2025 film) - Wikipedia',
          'url': 'https://en.wikipedia.org/wiki/New_Web_Film',
          'content': 'New Web Film is a 2025 comedy film.'}
MOVIE = {'title': 'New Web Film', 'year': 2025, 'genres': ['comedy'], 'source_id': 0,
         'title_evidence': 'New Web Film', 'year_evidence': 'New Web Film is a 2025 comedy film.',
         'genre_evidence': {'comedy': 'comedy film'}}


class Provider:
    name = 'offline'
    def __init__(self):
        self.calls, self.fail = [], False
    def search(self, query):
        self.calls.append(query)
        if self.fail:
            raise SearchError('web_search_rate_limited')
        return [deepcopy(SOURCE)]


class Model(MockRecommender):
    def __init__(self):
        self.calls, self.movies = [], [deepcopy(MOVIE)]
    def generate(self, *, system_prompt, user_prompt):
        data = json.loads(user_prompt)
        self.calls.append(data)
        if data.get('task') == 'web_search_plan':
            return {'queries': ['2025 comedy film Wikipedia']}
        if data.get('task') == 'web_movie_extract':
            return {'movies': deepcopy(self.movies)}
        return super().generate(system_prompt=system_prompt, user_prompt=user_prompt)


class EvidenceTests(unittest.TestCase):
    def test_lite_html_preserves_snippets_and_unwraps_search_redirect(self):
        p = LiteResults()
        p.feed('''<a class="result-link" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fen.wikipedia.org%2Fwiki%2FTest">Test &amp; film</a>
            <td class="result-snippet">A <b>2025</b> comedy film.</td>''')
        self.assertEqual(p.finish(), [{'url': 'https://en.wikipedia.org/wiki/Test',
            'title': 'Test & film', 'content': 'A 2025 comedy film.'}])

    def test_invalid_urls_and_duplicates_never_enter_model_context(self):
        rows = [SOURCE, SOURCE] + [{**SOURCE, 'url': url} for url in
            ('javascript:alert(1)', 'http://127.0.0.1/a', 'https://user:secret@example.com/a',
             'https://localhost/a', 'https://example.com:9000/a')]
        self.assertEqual(len(normalize_sources([rows])), 1)

    def test_missing_or_invented_evidence_is_rejected(self):
        sources = normalize_sources([[SOURCE]])
        self.assertEqual(len(checked_movies({'movies': [MOVIE]}, sources)), 1)
        for changes in ({'title': 'Imaginary Film'}, {'year': 2026}, {'source_id': True},
                        {'source_id': 9}, {'year_evidence': 'Invented 2025'}, {'title': 'New\nWeb Film'}):
            with self.subTest(changes=changes):
                self.assertEqual(checked_movies({'movies': [{**MOVIE, **changes}]}, sources), [])
        movie = checked_movies({'movies': [{**MOVIE, 'genres': ['horror', {}]}]}, sources)[0]
        self.assertEqual(movie['genres'], [])

    def test_configuration_can_disable_search_without_a_key(self):
        with patch.dict('os.environ', {'MOVIE_WEB_SEARCH': 'off'}):
            self.assertIsNone(provider_from_config())
        with patch.dict('os.environ', {'MOVIE_WEB_SEARCH': 'duckduckgo'}):
            self.assertIsInstance(provider_from_config(), DuckDuckGoSearch)


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        path = self.root/'movies.db'
        conn = sqlite3.connect(path)
        conn.execute('CREATE TABLE movies(movie_id INTEGER PRIMARY KEY,title TEXT,year INTEGER,genres TEXT)')
        conn.executemany('INSERT INTO movies VALUES(?,?,?,?)',
            [(n, f'Local Film {n}', 2000+n, '["Comedy"]') for n in range(1, 8)])
        conn.commit(); conn.close()
        spec = importlib.util.spec_from_file_location('web_http_catalog', BACKEND/'movie_matcher.py')
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        self.provider, self.model = Provider(), Model()
        deps = DependencyFactories('web-offline', MockExtractor, lambda: self.model)
        self.config = AppConfig(self.root/'memory.db', path, ExecutionConfig(6, 7, 3, 10, deps.profile))
        self.app = create_app(self.config, movie_module=module, dependencies=deps, search_provider=self.provider)
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        self.sid = self.client.post('/api/v1/sessions', json={'user_id': 7, 'request_id': 'create'}).json()['session_id']
        self.body = {'user_id': 7, 'session_id': self.sid, 'request_id': 'web-one',
                     'strategy': 'all', 'message': '推荐一部喜剧电影'}

    def chat(self, **changes):
        response = self.client.post('/api/v1/chat', json={**self.body, **changes})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_online_only_film_saved_and_replayed_without_another_search(self):
        first = self.chat()
        self.assertEqual(first['status'], 'success')
        card = first['recommendations'][0]
        self.assertGreater(card['movie_id'], ONLINE_ID_BASE)
        self.assertEqual(card['title'], MOVIE['title'])
        self.assertIn(SOURCE['url'], card['reason'])
        self.assertEqual(self.chat(), first)
        self.assertEqual(len(self.provider.calls), 1)
        history = self.client.get(f'/api/v1/sessions/{self.sid}/messages', params={'user_id': 7}).json()['messages']
        self.assertEqual(history[-1]['recommendations'][0], card)
        self.assertEqual(history[-1]['snapshot_status'], 'complete')
        # A new connection still resolves the public film record and stable ID.
        resolved = self.app.state.runtime.run_sync(lambda r: r.movies.get_movie(card['movie_id']))
        self.assertEqual(resolved['title'], MOVIE['title'])
        self.assertEqual(resolved['web_sources'][0]['url'], SOURCE['url'])
        # Source snippets do not get copied into the selection prompt.
        selection = next(x for x in self.model.calls if 'candidates' in x)
        self.assertNotIn('content', json.dumps(selection['candidates']))

    def test_prior_picks_stay_excluded_even_when_search_repeats_them(self):
        first = self.chat()
        second = self.chat(request_id='web-two', message='推荐一部其他喜剧电影')
        self.assertNotEqual(first['recommendations'][0]['movie_id'], second['recommendations'][0]['movie_id'])
        count = self.app.state.runtime.run_sync(lambda r: r.store.conn.execute('SELECT COUNT(*) FROM app_online_movies').fetchone()[0])
        self.assertEqual(count, 1)

    def test_failure_is_explicit_and_http_failure_projection_stays_valid(self):
        self.provider.fail = True
        result = self.chat()
        self.assertEqual(result['status'], 'partial_success')
        self.assertIn('在线搜索暂时不可用', result['reply'])
        self.assertTrue(all(m['movie_id'] < ONLINE_ID_BASE for m in result['recommendations']))
        self.assertIn({'step': 'movie_query', 'code': 'dependency_error'}, result['failed_steps'])

    def test_no_memory_keeps_online_recall_but_does_not_cite_saved_memory(self):
        result = self.chat(strategy='no')
        self.assertGreater(result['recommendations'][0]['movie_id'], ONLINE_ID_BASE)
        self.assertEqual(result['used_memory_ids'], [])

    def test_year_constraint_filters_web_candidate_and_fabrication_is_not_registered(self):
        self.model.movies[0]['year'] = 2026
        result = self.chat(message='推荐一部2000年到2010年的喜剧电影')
        self.assertTrue(all(2000 <= m['year'] <= 2010 for m in result['recommendations']))
        self.assertIn('未取得可核验', result['reply'])
        count = self.app.state.runtime.run_sync(lambda r: r.store.conn.execute('SELECT COUNT(*) FROM app_online_movies').fetchone()[0])
        self.assertEqual(count, 0)


if __name__ == '__main__':
    unittest.main()
