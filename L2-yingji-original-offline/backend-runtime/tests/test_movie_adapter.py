"""Contract-only MovieQuery Fake: canned responses, no movie algorithms."""

import inspect
import unittest
from typing import get_type_hints

from strategy_recommendation.adapters.movies import MatchResult, Movie, MovieQuery


class FakeMovieQuery:
    """Record arguments and return supplied fixtures; not member 2's algorithm."""

    def __init__(self):
        self.movie: Movie = {"movie_id": 101, "title": "Synthetic Film", "year": None,
                             "genres": ["comedy", "drama"]}
        self.calls = []
        self.match_result: MatchResult = {
            "match_status": "none", "movie_id": None, "match_type": None,
            "match_score": None, "candidates": [],
        }
        self.single_result = self.movie
        self.batch_result = []
        self.search_result = [self.movie]

    def match_movie(self, name: str, year_hint: int | None = None) -> MatchResult:
        self.calls.append(("match", name, year_hint))
        return self.match_result

    def get_movie(self, movie_id: int) -> Movie | None:
        self.calls.append(("get", movie_id))
        return self.single_result

    def get_movies_by_ids(self, ids: list[int]) -> list[Movie | None]:
        self.calls.append(("batch", ids))
        return self.batch_result

    def search_movies(
        self, genres: list[str] | None = None, exclude_genres: list[str] | None = None,
        year_from: int | None = None, year_to: int | None = None,
        limit: int = 10, seed: int | None = None,
    ) -> list[Movie]:
        self.calls.append(("search", genres, exclude_genres, year_from, year_to, limit, seed))
        return self.search_result


class MovieContractTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeMovieQuery()

    def assert_movie_fields(self, movie):
        self.assertEqual(set(movie), {"movie_id", "title", "year", "genres"})
        self.assertIs(type(movie["movie_id"]), int)
        self.assertIsInstance(movie["title"], str)
        self.assertTrue(movie["year"] is None or type(movie["year"]) is int)
        self.assertIsInstance(movie["genres"], list)
        self.assertTrue(all(isinstance(g, str) for g in movie["genres"]))

    def test_all_four_signatures_match_fake_and_declared_returns(self):
        expected = {
            "match_movie": MatchResult, "get_movie": Movie | None,
            "get_movies_by_ids": list[Movie | None], "search_movies": list[Movie],
        }
        query: MovieQuery = self.fake
        self.assertIs(query, self.fake)
        for name, return_type in expected.items():
            with self.subTest(method=name):
                self.assertEqual(inspect.signature(getattr(MovieQuery, name)),
                                 inspect.signature(getattr(FakeMovieQuery, name)))
                self.assertEqual(get_type_hints(getattr(MovieQuery, name))["return"], return_type)

    def test_movie_fields_and_nullable_year(self):
        result = self.fake.get_movie(101)
        self.assert_movie_fields(result)
        self.assertIsNone(result["year"])
        self.assertEqual(self.fake.calls, [("get", 101)])
        hints = get_type_hints(Movie)
        self.assertEqual(hints, {"movie_id": int, "title": str,
                                 "year": int | None, "genres": list[str]})

    def test_single_missing_movie_returns_none(self):
        self.fake.single_result = None
        self.assertIsNone(self.fake.get_movie(999))
        self.assertEqual(self.fake.calls, [("get", 999)])

    def test_batch_preserves_order_missing_and_duplicate_positions(self):
        other: Movie = {"movie_id": 202, "title": "Another Synthetic Film",
                        "year": 2001, "genres": []}
        ids = [202, 999, 101, 202]
        self.fake.batch_result = [other, None, self.fake.movie, other]
        result = self.fake.get_movies_by_ids(ids)
        self.assertEqual([m["movie_id"] if m is not None else None for m in result],
                         [202, None, 101, 202])
        self.assertEqual(len(result), len(ids))
        self.assertIs(result[0], result[3])
        self.assertIs(self.fake.calls[0][1], ids)
        self.assertEqual(ids, [202, 999, 101, 202])
        for movie in result:
            if movie is not None:
                self.assert_movie_fields(movie)

    def test_match_states_do_not_fabricate_determined_id(self):
        for status in ("matched", "ambiguous", "none"):
            with self.subTest(status=status):
                self.fake.match_result = {
                    "match_status": status,
                    "movie_id": 101 if status == "matched" else None,
                    "match_type": "fixture" if status != "none" else None,
                    "match_score": 0.8 if status != "none" else None,
                    "candidates": [self.fake.movie] if status != "none" else [],
                }
                result = self.fake.match_movie("Synthetic Film", year_hint=2001)
                self.assertEqual(set(result), {"match_status", "movie_id", "match_type",
                                               "match_score", "candidates"})
                self.assertEqual(result["match_status"], status)
                if status == "matched":
                    self.assertEqual(result["movie_id"], 101)
                else:
                    self.assertIsNone(result["movie_id"])
                self.assertTrue(result["match_type"] is None or isinstance(result["match_type"], str))
                self.assertTrue(result["match_score"] is None or isinstance(result["match_score"], float))
                self.assertIsInstance(result["candidates"], list)
                for movie in result["candidates"]:
                    self.assert_movie_fields(movie)
                self.assertEqual(self.fake.calls[-1], ("match", "Synthetic Film", 2001))
        self.fake.match_movie("Unknown")
        self.assertEqual(self.fake.calls[-1], ("match", "Unknown", None))

    def test_search_preserves_all_parameters_and_defaults(self):
        self.assertIs(self.fake.search_movies(), self.fake.search_result)
        self.assertEqual(self.fake.calls[-1], ("search", None, None, None, None, 10, None))
        genres, excluded = ["comedy"], ["horror"]
        result = self.fake.search_movies(genres=genres, exclude_genres=excluded,
                                        year_from=1990, year_to=2000, limit=3, seed=42)
        self.assertEqual(self.fake.calls[-1], ("search", genres, excluded, 1990, 2000, 3, 42))
        self.assertIs(self.fake.calls[-1][1], genres)
        self.assertIs(self.fake.calls[-1][2], excluded)
        self.assertEqual(genres, ["comedy"])
        self.assertEqual(excluded, ["horror"])
        for movie in result:
            self.assert_movie_fields(movie)

    def test_batch_and_search_can_return_empty_lists(self):
        self.assertEqual(self.fake.get_movies_by_ids([]), [])
        self.fake.search_result = []
        self.assertEqual(self.fake.search_movies(), [])


if __name__ == "__main__":
    unittest.main()