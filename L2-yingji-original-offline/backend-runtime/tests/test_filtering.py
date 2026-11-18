"""Pure filtering tests using synthetic movies; no services or databases."""

from copy import deepcopy
import unittest

from strategy_recommendation.filtering import filter_movie_candidates


def movie(movie_id=1, year=2000, genres=None, **extra):
    return {"movie_id": movie_id, "title": "Synthetic", "year": year,
            "genres": ["comedy"] if genres is None else genres, **extra}


class FilteringTests(unittest.TestCase):
    def test_empty_candidates(self):
        self.assertEqual(filter_movie_candidates([], {}), [])

    def test_normal_candidates_kept_with_object_identity(self):
        candidates = [movie(3), movie(1), movie(2)]
        result = filter_movie_candidates(candidates, {})
        self.assertEqual(result, candidates)
        self.assertIsNot(result, candidates)
        for actual, original in zip(result, candidates):
            self.assertIs(actual, original)

    def test_duplicate_id_keeps_first_occurrence(self):
        first = movie(3, extension={"tags": ["first"]})
        candidates = [first, movie(1), movie(3, year=2020), movie(2)]
        result = filter_movie_candidates(candidates, {})
        self.assertEqual([m["movie_id"] for m in result], [3, 1, 2])
        self.assertIs(result[0], first)

    def test_filtered_first_duplicate_is_not_replaced_by_later_duplicate(self):
        candidates = [movie(1, year=1980), movie(1, year=2000), movie(2, year=2000)]
        self.assertEqual(filter_movie_candidates(candidates, {"constraints": {"year_from": 1990}}),
                         [candidates[2]])

    def test_inclusive_year_bounds(self):
        candidates = [movie(i, year=y) for i, y in enumerate([1989, 1990, 1995, 2000, 2001], start=1)]
        result = filter_movie_candidates(candidates, {"constraints": {"year_from": 1990, "year_to": 2000}})
        self.assertEqual([m["year"] for m in result], [1990, 1995, 2000])

    def test_one_sided_and_equal_year_bounds(self):
        candidates = [movie(1, year=1990), movie(2, year=2000)]
        for bounds, expected in [({"year_from": 2000}, [2000]),
                                 ({"year_to": 1990}, [1990]),
                                 ({"year_from": 1990, "year_to": 1990}, [1990])]:
            with self.subTest(bounds=bounds):
                self.assertEqual([m["year"] for m in filter_movie_candidates(candidates, {"constraints": bounds})], expected)

    def test_invalid_year_range(self):
        with self.assertRaises(ValueError):
            filter_movie_candidates([], {"constraints": {"year_from": 2001, "year_to": 2000}})

    def test_exclude_any_genre_case_insensitively(self):
        candidates = [movie(1, genres=["Comedy", "HORROR"]),
                      movie(2, genres=["romance"]), movie(3, genres=["drama"])]
        result = filter_movie_candidates(candidates, {"exclude_genres": ["horror", "ROMANCE"]})
        self.assertEqual(result, [candidates[2]])

    def test_positive_genres_and_other_fields_do_not_filter(self):
        candidates = [movie(1, genres=["drama"])]
        request = {"genres": ["comedy"], "styles": ["light"], "people": ["someone"],
                   "similar_to": ["another film"], "context": ["tonight"],
                   "for_whom": ["partner"], "constraints": {"duration_minutes": 1}}
        self.assertEqual(filter_movie_candidates(candidates, request), candidates)

    def test_seen_extension_does_not_exclude_movie(self):
        candidates = [movie(1, seen="yes", watched_before=True), movie(2, seen="no")]
        self.assertEqual(filter_movie_candidates(candidates, {}), candidates)

    def test_unknown_year_excluded_only_when_bound_exists(self):
        candidates = [movie(1, year=None), movie(2, year=2000)]
        self.assertEqual(filter_movie_candidates(candidates, {}), candidates)
        for bounds in ({"year_from": 1990}, {"year_to": 2010}):
            with self.subTest(bounds=bounds):
                self.assertEqual(filter_movie_candidates(candidates, {"constraints": bounds}), [candidates[1]])

    def test_combination_exclusion_requires_protocol_confirmation(self):
        with self.assertRaisesRegex(ValueError, "protocol confirmation"):
            filter_movie_candidates([], {"exclude_genres": ["comedy|romance"]})

    def test_invalid_top_level_and_request_input_types(self):
        for candidates, request in [(None, {}), ((), {}), ([], None), ([], []),
                                    ([], {"constraints": None}), ([], {"constraints": []}),
                                    ([], {"exclude_genres": "horror"}),
                                    ([], {"exclude_genres": None}), ([], {"exclude_genres": [1]})]:
            with self.subTest(candidates=candidates, request=request), self.assertRaises(TypeError):
                filter_movie_candidates(candidates, request)
        for value in (True, False, 1990.0, "1990"):
            for field in ("year_from", "year_to"):
                with self.subTest(field=field, value=value), self.assertRaises(TypeError):
                    filter_movie_candidates([], {"constraints": {field: value}})

    def test_invalid_candidate_ids_and_fields(self):
        for value in (None, True, False, "1", 1.0):
            with self.subTest(movie_id=value), self.assertRaises(TypeError):
                filter_movie_candidates([movie(value)], {})
        for candidate in (None, [], movie(title=1), movie(year=True),
                          movie(year="2000"), movie(genres="comedy"), movie(genres=[None])):
            with self.subTest(candidate=candidate), self.assertRaises(TypeError):
                filter_movie_candidates([candidate], {})
        with self.assertRaises(ValueError):
            filter_movie_candidates([{"movie_id": 1}], {})
        # Invalid records must not hide behind filtering or duplicate handling.
        with self.assertRaises(TypeError):
            filter_movie_candidates([movie(1), movie(1, year="invalid")], {})

    def test_original_lists_records_and_request_are_not_modified(self):
        candidates = [movie(3, year=None), movie(2, year=2000, extension={"tags": ["keep"]}), movie(2)]
        request = {"constraints": {"year_from": 1990}, "exclude_genres": ["HORROR"]}
        before_candidates, before_request = deepcopy(candidates), deepcopy(request)
        result = filter_movie_candidates(candidates, request)
        self.assertEqual(candidates, before_candidates)
        self.assertEqual(request, before_request)
        self.assertEqual(result, [candidates[1]])
        self.assertIs(result[0], candidates[1])
        self.assertIs(result[0]["extension"], candidates[1]["extension"])

    def test_output_order_is_stable_after_multiple_filters(self):
        candidates = [movie(9), movie(4, genres=["horror"]), movie(2),
                      movie(9), movie(7, year=1980), movie(1)]
        request = {"constraints": {"year_from": 1990}, "exclude_genres": ["horror"]}
        self.assertEqual([m["movie_id"] for m in filter_movie_candidates(candidates, request)], [9, 2, 1])


    def test_zero_and_negative_movie_ids_are_rejected(self):
        for value in (0, -1, -100):
            with self.subTest(movie_id=value), self.assertRaisesRegex(ValueError, "positive"):
                filter_movie_candidates([movie(value)], {})
        self.assertEqual(filter_movie_candidates([movie(1)], {}), [movie(1)])

    def test_none_year_bounds_are_equivalent_to_missing(self):
        candidates = [movie(1, year=None), movie(2, year=1990), movie(3, year=2000)]
        for bounds in ({"year_from": None}, {"year_to": None},
                       {"year_from": None, "year_to": None}):
            with self.subTest(bounds=bounds):
                request = {"constraints": bounds}
                before = deepcopy(request)
                self.assertEqual(filter_movie_candidates(candidates, request), candidates)
                self.assertEqual(request, before)

    def test_none_bound_with_valid_opposite_bound(self):
        candidates = [movie(1, year=None), movie(2, year=1990), movie(3, year=2000)]
        for bounds, expected in [({"year_from": None, "year_to": 1990}, [candidates[1]]),
                                 ({"year_from": 2000, "year_to": None}, [candidates[2]])]:
            with self.subTest(bounds=bounds):
                request = {"constraints": bounds}
                before_candidates, before_request = deepcopy(candidates), deepcopy(request)
                result = filter_movie_candidates(candidates, request)
                self.assertEqual(result, expected)
                self.assertIs(result[0], expected[0])
                self.assertEqual(candidates, before_candidates)
                self.assertEqual(request, before_request)

if __name__ == "__main__":
    unittest.main()