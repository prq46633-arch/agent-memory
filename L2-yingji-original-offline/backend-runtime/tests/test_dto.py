"""Offline DTO tests; recommendations originate from the real validator."""

from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from strategy_recommendation.dto import (
    DTOConsistencyError, collect_used_memory_ids, project_recommendation_cards,
)
from strategy_recommendation.validation import validate_recommendations


class DTOTests(unittest.TestCase):
    def setUp(self):
        self.movies = [
            {"movie_id": 1, "title": "电影一", "year": None, "genres": [], "private": "omit"},
            {"movie_id": 2, "title": "电影二", "year": 2000, "genres": ["Comedy"]},
        ]
        self.raw = {"recommendations": [
            {"movie_id": 2, "reason": "符合需求", "used_memory_ids": [8, 3]},
            {"movie_id": 1, "reason": "另一选择", "used_memory_ids": [3, 9]},
        ]}
        self.recommendations = validate_recommendations(
            self.raw, strategy="all", candidates=self.movies,
            memories=[{"memory_id": mid} for mid in (3, 8, 9, 99)])

    def test_multi_movie_join_uses_ids_and_preserves_recommendation_order(self):
        cards = project_recommendation_cards(self.recommendations, self.movies)
        self.assertEqual([c["movie_id"] for c in cards], [2, 1])
        self.assertEqual([c["title"] for c in cards], ["电影二", "电影一"])
        self.assertEqual(cards[0]["reason"], "符合需求")
        self.assertEqual(cards[0]["used_memory_ids"], [8, 3])

    def test_null_year_and_empty_genres_remain_unchanged(self):
        card = project_recommendation_cards(self.recommendations, self.movies)[1]
        self.assertIsNone(card["year"])
        self.assertEqual(card["genres"], [])

    def test_empty_recommendations(self):
        self.assertEqual(project_recommendation_cards([], self.movies), [])
        self.assertEqual(collect_used_memory_ids([]), [])

    def test_missing_movie_is_explicit_consistency_error(self):
        with self.assertRaises(DTOConsistencyError) as raised:
            project_recommendation_cards(self.recommendations, self.movies[:1])
        self.assertEqual(raised.exception.code, "movie_not_in_candidates")

    def test_duplicate_candidates_are_rejected_even_if_identical(self):
        for duplicate in (deepcopy(self.movies[0]), dict(self.movies[0], title="conflict")):
            with self.subTest(duplicate=duplicate), self.assertRaises(DTOConsistencyError) as raised:
                project_recommendation_cards(self.recommendations, self.movies + [duplicate])
            self.assertEqual(raised.exception.code, "duplicate_candidate_id")

    def test_candidate_ids_must_be_positive_integers_not_bool(self):
        for value in (True, False, 0, -1, "1", 1.0):
            with self.subTest(value=value), self.assertRaises(DTOConsistencyError):
                project_recommendation_cards([], [dict(self.movies[0], movie_id=value)])

    def test_missing_required_movie_fields_are_not_fabricated(self):
        for key in ("movie_id", "title", "year", "genres"):
            movie = deepcopy(self.movies[0]); del movie[key]
            with self.subTest(key=key), self.assertRaises(DTOConsistencyError):
                project_recommendation_cards([], [movie])

    def test_invalid_movie_field_types_are_rejected(self):
        for fields in ({"title": None}, {"year": True}, {"year": "2000"},
                       {"year": 2000.0}, {"genres": None}, {"genres": "Comedy"}, {"genres": [1]}):
            with self.subTest(fields=fields), self.assertRaises(DTOConsistencyError):
                project_recommendation_cards([], [dict(self.movies[0], **fields)])

    def test_reference_union_preserves_first_occurrence_and_excludes_unreferenced(self):
        self.assertEqual(collect_used_memory_ids(self.recommendations), [8, 3, 9])
        self.assertNotIn(99, collect_used_memory_ids(self.recommendations))

    def test_no_references_returns_empty(self):
        recs = validate_recommendations(
            {"recommendations": [{"movie_id": 1, "reason": "当前需求", "used_memory_ids": []}]},
            strategy="no", candidates=self.movies, memories=[])
        self.assertEqual(collect_used_memory_ids(recs), [])

    def test_inputs_unchanged_and_output_lists_do_not_alias_inputs(self):
        before = deepcopy((self.recommendations, self.movies))
        cards = project_recommendation_cards(self.recommendations, self.movies)
        ids = collect_used_memory_ids(self.recommendations)
        self.assertEqual((self.recommendations, self.movies), before)
        cards[0]["genres"].append("changed")
        cards[0]["used_memory_ids"].append(999)
        ids.append(999)
        self.assertEqual((self.recommendations, self.movies), before)

    def test_raw_llm_envelope_is_not_accepted(self):
        for operation in (lambda: project_recommendation_cards(self.raw, self.movies),
                          lambda: collect_used_memory_ids(self.raw)):
            with self.assertRaises(DTOConsistencyError):
                operation()

    def test_unprojected_extra_recommendation_fields_are_rejected(self):
        recs = [dict(self.recommendations[0], secret="raw extension")]
        with self.assertRaises(DTOConsistencyError):
            project_recommendation_cards(recs, self.movies)

    def test_invalid_recommendation_shapes_are_rejected(self):
        bad = [None, {}, dict(self.recommendations[0], movie_id=True),
               dict(self.recommendations[0], reason=" "),
               dict(self.recommendations[0], used_memory_ids=[True]),
               dict(self.recommendations[0], used_memory_ids=[3, 3])]
        for rec in bad:
            with self.subTest(rec=rec), self.assertRaises(DTOConsistencyError):
                collect_used_memory_ids([rec])
        with self.assertRaises(DTOConsistencyError):
            project_recommendation_cards([self.recommendations[0]] * 2, self.movies)
        with self.assertRaises(DTOConsistencyError):
            project_recommendation_cards([], None)

    def test_public_fields_only_and_json_serializable(self):
        cards = project_recommendation_cards(self.recommendations, self.movies)
        for card in cards:
            self.assertEqual(set(card), {"movie_id", "title", "year", "genres", "reason", "used_memory_ids"})
        self.assertEqual(json.loads(json.dumps(cards, ensure_ascii=False, allow_nan=False)), cards)

    def test_projection_has_no_database_network_or_model_io(self):
        with patch("sqlite3.connect", side_effect=AssertionError("database access")), \
             patch("socket.socket", side_effect=AssertionError("network access")), \
             patch("strategy_recommendation.chat_turn.chat_turn", side_effect=AssertionError("orchestration")):
            self.assertEqual(len(project_recommendation_cards(self.recommendations, self.movies)), 2)
            self.assertEqual(collect_used_memory_ids(self.recommendations), [8, 3, 9])


if __name__ == "__main__":
    unittest.main()
