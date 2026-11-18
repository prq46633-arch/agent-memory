"""Real v3.3 catalog + strict adapter + real chat_turn; no network or real LLM."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import importlib.util
from pathlib import Path
import random
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from storage_memory.db import open_db
from storage_memory.store import MemoryStore
from strategy_recommendation.adapters.movie_adapter import (
    MovieAdapter, MovieConfigurationError, MovieContractError, MovieDependencyError,
    MovieInputError, initialize_movie_adapter,
)
from strategy_recommendation.adapters.storage import StorageAdapter
from strategy_recommendation.chat_turn import chat_turn
from test_chat_turn import FakeExtractor, FakeRecommender


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "data/movie_matching/redial_v33.db"
CATALOG_SHA = "c16ee024d811fc8701aa28276d31f3114a6bf9425ac3eeea47452e94d3c5217d"


class MovieAdapterIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory(prefix="movie_adapter_tests_")
        cls.addClassCleanup(cls.temp.cleanup)
        cls.memory_path = Path(cls.temp.name) / "memory.db"
        spec = importlib.util.spec_from_file_location("movie_v33_integration", ROOT / "movie_matcher.py")
        cls.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.module)
        with patch.object(cls.module, "configure", wraps=cls.module.configure) as configure:
            cls.adapter = initialize_movie_adapter(cls.module, db_path=CATALOG,
                                                   memory_db_path=cls.memory_path)
            configure.assert_called_once_with(str(CATALOG.resolve()))
        cls.addClassCleanup(cls.assert_catalog_unchanged)

    @classmethod
    def assert_catalog_unchanged(cls):
        if hashlib.sha256(CATALOG.read_bytes()).hexdigest() != CATALOG_SHA:
            raise AssertionError("immutable catalog changed")

    def test_delivered_database_identity_schema_and_integrity(self):
        self.assertEqual(CATALOG.stat().st_size, 16240640)
        self.assertEqual(hashlib.sha256(CATALOG.read_bytes()).hexdigest(), CATALOG_SHA)
        conn = sqlite3.connect(CATALOG.as_uri() + "?mode=ro", uri=True)
        try:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM movies").fetchone()[0], 9742)
            self.assertEqual([r[1] for r in conn.execute("PRAGMA table_info(movies)")],
                             ["movie_id", "title", "year", "genres"])
        finally:
            conn.close()

    def test_get_movie_is_whitelist_projection_and_missing_is_none(self):
        movie = self.adapter.get_movie(1)
        self.assertEqual(set(movie), {"movie_id", "title", "year", "genres"})
        self.assertEqual((movie["movie_id"], movie["title"], movie["year"]), (1, "Toy Story", 1995))
        self.assertIsNone(self.adapter.get_movie(999999))

    def test_batch_preserves_order_duplicates_none_and_independent_lists(self):
        ids = [2, 999999, 1, 2]
        before = deepcopy(ids)
        result = self.adapter.get_movies_by_ids(ids)
        self.assertEqual([m["movie_id"] if m else None for m in result], [2, None, 1, 2])
        result[0]["genres"].append("SENTINEL")
        self.assertNotIn("SENTINEL", result[3]["genres"])
        self.assertNotIn("SENTINEL", self.adapter.get_movie(2)["genres"])
        self.assertEqual(ids, before)
        self.assertEqual(self.adapter.get_movies_by_ids([]), [])

    def test_year_closed_interval_and_unknown_year_exclusion(self):
        movies = self.adapter.search_movies(year_from=1995, year_to=1995, limit=20000)
        self.assertTrue(movies)
        self.assertTrue(all(m["year"] == 1995 for m in movies))
        self.assertEqual(self.adapter.search_movies(year_from=2099), [])

    def test_genre_or_and_combination_and_case_space(self):
        movies = self.adapter.search_movies(genres=[" Comedy | Romance ", "WAR"], limit=20000)
        self.assertTrue(movies)
        self.assertTrue(all({"Comedy", "Romance"} <= set(m["genres"]) or "War" in m["genres"] for m in movies))

    def test_any_exclusion_and_no_input_mutation(self):
        genres, excluded = ["Action", "Sci-Fi"], [" HORROR ", "Comedy"]
        before = deepcopy((genres, excluded))
        movies = self.adapter.search_movies(genres=genres, exclude_genres=excluded, limit=20000)
        self.assertTrue(movies)
        self.assertTrue(all(not {"Horror", "Comedy"} & set(m["genres"]) for m in movies))
        self.assertEqual((genres, excluded), before)

    def test_seed_deterministic_and_global_random_unchanged(self):
        state = random.getstate()
        first = self.adapter.search_movies(limit=20, seed=31)
        self.assertEqual(first, self.adapter.search_movies(limit=20, seed=31))
        self.assertEqual(state, random.getstate())

    def test_search_and_detail_genres_defensive_copy(self):
        movies = self.adapter.search_movies(limit=1)
        movies[0]["genres"].clear()
        self.assertTrue(self.adapter.get_movie(movies[0]["movie_id"])["genres"])

    def test_strict_ids_years_limit_seed_and_lists_before_dependency(self):
        operations = [lambda: self.adapter.get_movie(True), lambda: self.adapter.get_movie(0),
            lambda: self.adapter.get_movie("1"), lambda: self.adapter.get_movies_by_ids((1,)),
            lambda: self.adapter.get_movies_by_ids([True]), lambda: self.adapter.match_movie("Dune", True),
            lambda: self.adapter.match_movie(" "), lambda: self.adapter.search_movies(year_from=True),
            lambda: self.adapter.search_movies(year_to="1995"), lambda: self.adapter.search_movies(year_from=1995.0),
            lambda: self.adapter.search_movies(year_from=2000, year_to=1995),
            lambda: self.adapter.search_movies(limit=True), lambda: self.adapter.search_movies(limit=0),
            lambda: self.adapter.search_movies(limit=None), lambda: self.adapter.search_movies(seed=True),
            lambda: self.adapter.search_movies(genres="Comedy"), lambda: self.adapter.search_movies(genres=[1]),
            lambda: self.adapter.search_movies(genres=["A||B"]),
            lambda: self.adapter.search_movies(exclude_genres=["A|B"])]
        with patch.object(self.module, "get_movie") as get, patch.object(self.module, "get_movies_by_ids") as batch, \
                patch.object(self.module, "search_movies") as search, patch.object(self.module, "match_movie") as match:
            for i, operation in enumerate(operations):
                with self.subTest(case=i), self.assertRaises(MovieInputError):
                    operation()
            for dependency in (get, batch, search, match):
                dependency.assert_not_called()

    def test_match_preserves_matched_ambiguous_and_none(self):
        for name, year, state in [("Toy Story", 1995, "matched"), ("Dune", None, "ambiguous"),
                                   ("Alien", 1986, "none")]:
            with self.subTest(state=state):
                raw = self.module.match_movie(name, year)
                result = self.adapter.match_movie(name, year)
                self.assertEqual(set(result), {"match_status", "movie_id", "match_type", "match_score", "candidates"})
                self.assertEqual(result["match_status"], state)
                self.assertEqual(result["movie_id"], raw["movie_id"])
                self.assertEqual(len(result["candidates"]), len(raw["candidates"]))
                self.assertTrue(all(set(m) == {"movie_id", "title", "year", "genres"} for m in result["candidates"]))
        self.assertIsNone(self.adapter.match_movie("Alien", 1986)["movie_id"])
        self.assertTrue(self.adapter.match_movie("Alien", 1986)["candidates"])

    def test_unknown_year_match_keeps_none_without_year_verification_claim(self):
        conn = sqlite3.connect(CATALOG.as_uri() + "?mode=ro", uri=True)
        try:
            titles = [r[0] for r in conn.execute("SELECT title FROM movies WHERE year IS NULL")]
        finally:
            conn.close()
        for title in titles:
            raw = self.module.match_movie(title, 2021)
            if raw["match_status"] == "matched":
                result = self.adapter.match_movie(title, 2021)
                self.assertEqual(result["movie_id"], raw["movie_id"])
                matched = [m for m in result["candidates"] if m["movie_id"] == result["movie_id"]]
                self.assertEqual(matched[0]["year"], None)
                self.assertNotIn("year_verified", result)
                break
        else:
            self.fail("catalog should include a match with an unknown year")

    def test_match_projection_does_not_share_genres_or_candidate_scores(self):
        raw = self.module.match_movie("Dune")
        with patch.object(self.module, "match_movie", return_value=raw):
            result = self.adapter.match_movie("Dune")
        result["candidates"][0]["genres"].append("SENTINEL")
        self.assertNotIn("SENTINEL", raw["candidates"][0]["genres"])
        self.assertNotIn("match_score", result["candidates"][0])

    def test_initialize_same_path_does_not_reconfigure_or_reload(self):
        with patch.object(self.module, "configure") as configure, patch.object(self.module, "get_movies_by_ids") as preload:
            peer = initialize_movie_adapter(self.module, db_path=CATALOG, memory_db_path=self.memory_path)
            configure.assert_not_called()
            preload.assert_not_called()
        self.assertEqual(peer.get_movie(1), self.adapter.get_movie(1))

    def test_different_path_and_memory_database_collision_rejected(self):
        with patch.object(self.module, "configure") as configure:
            with self.assertRaises(MovieConfigurationError):
                initialize_movie_adapter(self.module, db_path=self.memory_path, memory_db_path=CATALOG)
            with self.assertRaises(MovieConfigurationError):
                initialize_movie_adapter(self.module, db_path=CATALOG, memory_db_path=CATALOG)
            with self.assertRaises(MovieConfigurationError):
                initialize_movie_adapter(self.module, db_path="relative.db", memory_db_path=self.memory_path)
            configure.assert_not_called()

    def test_uninitialized_module_and_outside_reconfiguration_rejected(self):
        with self.assertRaises(MovieConfigurationError):
            MovieAdapter(object())
        with patch.object(self.module, "_db_path", str(self.memory_path)):
            with self.assertRaises(MovieConfigurationError):
                self.adapter.search_movies()

    def test_request_queries_never_reconfigure(self):
        with patch.object(self.module, "configure") as configure:
            self.adapter.get_movie(1)
            self.adapter.get_movies_by_ids([1])
            self.adapter.search_movies()
            self.adapter.match_movie("Toy Story", 1995)
            configure.assert_not_called()

    def test_known_loading_errors_are_safe_dependency_failures(self):
        for error in (FileNotFoundError("SECRET"), sqlite3.OperationalError("SECRET"), sqlite3.DatabaseError("SECRET")):
            with self.subTest(error=type(error).__name__), patch.object(self.module, "get_movie", side_effect=error):
                with self.assertRaises(MovieDependencyError) as caught:
                    self.adapter.get_movie(1)
                self.assertEqual(caught.exception.code, "movie_database_unavailable")
                self.assertNotIn("SECRET", str(caught.exception))

    def test_programming_and_unknown_exceptions_propagate(self):
        for error in (TypeError("bug"), RuntimeError("bug"), NotImplementedError("bug"),
                      sqlite3.ProgrammingError("bug"), AssertionError("bug")):
            with self.subTest(error=type(error).__name__), patch.object(self.module, "get_movie", side_effect=error):
                with self.assertRaises(type(error)) as caught:
                    self.adapter.get_movie(1)
                self.assertIs(caught.exception, error)

    def test_bad_provider_results_are_not_repaired(self):
        raw = self.module.get_movie(1)
        for movie in (dict(raw, movie_id=True), dict(raw, year=True), dict(raw, genres=None), dict(raw, movie_id=2)):
            with patch.object(self.module, "get_movie", return_value=movie), self.assertRaises(MovieContractError):
                self.adapter.get_movie(1)
        with patch.object(self.module, "get_movies_by_ids", return_value=[]), self.assertRaises(MovieContractError):
            self.adapter.get_movies_by_ids([1])
        raw = self.module.match_movie("Dune")
        with patch.object(self.module, "match_movie", return_value=dict(raw, movie_id=1)), self.assertRaises(MovieContractError):
            self.adapter.match_movie("Dune")

    def test_warmed_queries_can_run_in_parallel_without_sql_connection_sharing(self):
        expected = self.adapter.search_movies(limit=3, seed=12)
        with ThreadPoolExecutor(max_workers=3) as executor:
            results = list(executor.map(lambda _: self.adapter.search_movies(limit=3, seed=12), range(6)))
        self.assertEqual(results, [expected] * 6)
        results[0][0]["genres"].append("SENTINEL")
        self.assertNotIn("SENTINEL", results[1][0]["genres"])

    def test_real_chat_turn_three_strategies_with_separate_memory_sqlite(self):
        for strategy in ("no", "all", "selective"):
            with self.subTest(strategy=strategy), TemporaryDirectory(prefix="movie_chat_") as tmp:
                path = Path(tmp) / "memory.db"
                adapter = initialize_movie_adapter(self.module, db_path=CATALOG, memory_db_path=path)
                conn = open_db(str(path))
                try:
                    store = MemoryStore(conn, clock=lambda: "2026-10-23T08:00:00Z")
                    sid = store.start_session(7)
                    calls = []
                    extractor, recommender = FakeExtractor(calls), FakeRecommender(calls)
                    extractor.payload["current_request"] = {"constraints": {"year_from": 1995, "year_to": 1995}}
                    store.apply_candidates(7, sid, 1, deepcopy(extractor.payload))
                    mid = store.get_all_memories(7, sid)[0]["memory_id"]
                    candidate = adapter.search_movies(year_from=1995, year_to=1995, limit=3, seed=31)[0]
                    recommender.parsed["recommendations"][0].update(movie_id=candidate["movie_id"],
                        used_memory_ids=[] if strategy == "no" else [mid])
                    with patch.object(adapter, "search_movies", wraps=adapter.search_movies) as search, \
                            patch.object(store, "mark_used", wraps=store.mark_used) as usage:
                        result = chat_turn(user_id=7, session_id=sid, turn_id=2,
                            message=extractor.payload["source_text"], strategy=strategy,
                            storage=StorageAdapter(store), movies=adapter, extractor=extractor,
                            recommender=recommender, candidate_limit=3, candidate_seed=31)
                    self.assertEqual(result["status"], "success")
                    self.assertEqual(result["recommendation_status"], "saved")
                    self.assertEqual(result["recommendation_cards"][0]["title"], candidate["title"])
                    self.assertEqual(result["usage_feedback_status"], "skipped" if strategy == "no" else "confirmed")
                    self.assertEqual(calls, ["extract", "generate"])
                    search.assert_called_once_with(year_from=1995, year_to=1995, limit=3, seed=31)
                    if strategy == "no":
                        usage.assert_not_called()
                    else:
                        usage.assert_called_once_with(7, [mid])
                    self.assertEqual([m["role"] for m in store.get_messages(7, sid)], ["user", "assistant"])
                    self.assertEqual(conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='movies'").fetchone()[0], 0)
                finally:
                    conn.close()


if __name__ == "__main__":
    unittest.main()
