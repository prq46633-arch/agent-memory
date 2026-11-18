"""
test_movie_matcher_v33.py
movie_matcher v3.3 最终集成版回归测试

覆盖问题：
  问题1: get_movies_by_ids 缺失 ID None 占位（顺序一致、长度一致）
  问题2: match_movie 返回 candidates 字段（对齐④契约）
  问题3: match_movie 年份防误配（Alien 1979 vs Aliens 1986）
  问题4: search_movies 签名定稿、字段完整性、exclude_genres 大小写不敏感

运行:
    python -m pytest test_movie_matcher_v33.py -v
    或
    python test_movie_matcher_v33.py
"""

import os
import sys
import pathlib
import tempfile
import sqlite3

import pytest

# movie_matcher.py 在仓库根目录（④按 Python 模块直接 import，位置不能动），
# 本测试放在 tests/movie_matching/ 下，所以要往上退两级找到仓库根目录。
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
import movie_matcher as mm


@pytest.fixture(scope="module")
def setup_db():
    """构造临时测试库，含经典测试数据"""
    fd, db_path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("CREATE TABLE movies (movie_id INTEGER PRIMARY KEY, title TEXT, year INTEGER, genres TEXT)")
    cur.executemany("INSERT INTO movies VALUES (?, ?, ?, ?)", [
        (1, "Toy Story (1995)", 1995, '["Adventure", "Animation", "Children", "Comedy", "Fantasy"]'),
        (2, "Jumanji (1995)", 1995, '["Adventure", "Children", "Fantasy"]'),
        (6, "Alien (1979)", 1979, '["Action", "Horror", "Sci-Fi"]'),
        (7, "Aliens (1986)", 1986, '["Action", "Horror", "Sci-Fi"]'),
        (8, "Dune (1984)", 1984, '["Action", "Adventure", "Sci-Fi"]'),
        (9, "Dune (2021)", 2021, '["Action", "Adventure", "Sci-Fi"]'),
        (10, "1917 (2019)", 2019, '["Drama", "War"]'),
        (11, "Blade Runner 2049 (2017)", 2017, '["Drama", "Sci-Fi"]'),
        (12, "The Shining (1980)", 1980, '["Horror"]'),
    ])
    conn.commit()
    conn.close()

    mm.configure(db_path)
    mm._movie_db = {}
    mm._loaded_path = None

    yield db_path

    os.unlink(db_path)


# ==================== 问题3: 年份防误配 ====================

class TestYearAntiMismatch:
    """match_movie 年份防误配测试（Alien 1979 vs Aliens 1986）"""

    def test_alien_1986_should_not_match_aliens(self, setup_db):
        """问题3核心: Alien + 1986 不应匹配到 Aliens(1986)"""
        r = mm.match_movie("Alien", 1986)
        assert r.get("movie_id") != 7, f"错误年份不应让 Alien 匹配到 Aliens, 实际 id={r.get('movie_id')}"

    def test_aliens_1979_should_not_match_alien(self, setup_db):
        """反向: Aliens + 1979 不应匹配到 Alien(1979)"""
        r = mm.match_movie("Aliens", 1979)
        assert r.get("movie_id") != 6, f"错误年份不应让 Aliens 匹配到 Alien, 实际 id={r.get('movie_id')}"

    def test_alien_1979_matched(self, setup_db):
        """正确年份应正常匹配"""
        r = mm.match_movie("Alien", 1979)
        assert r.get("movie_id") == 6
        assert r["match_status"] == "matched"

    def test_aliens_1986_matched(self, setup_db):
        r = mm.match_movie("Aliens", 1986)
        assert r.get("movie_id") == 7
        assert r["match_status"] == "matched"

    def test_dune_no_year_ambiguous(self, setup_db):
        """同名多部不给年份 -> ambiguous + candidates"""
        r = mm.match_movie("Dune")
        assert r["match_status"] == "ambiguous"
        assert len(r["candidates"]) >= 2
        years = [c["year"] for c in r["candidates"]]
        assert 1984 in years
        assert 2021 in years

    def test_dune_2021_matched(self, setup_db):
        r = mm.match_movie("Dune", 2021)
        assert r.get("movie_id") == 9

    def test_dune_1984_matched(self, setup_db):
        r = mm.match_movie("Dune", 1984)
        assert r.get("movie_id") == 8

    def test_title_with_number_1917(self, setup_db):
        """片名本身带数字不应误当年份"""
        r = mm.match_movie("1917", 2019)
        assert r.get("movie_id") == 10

    def test_trailing_article(self, setup_db):
        """MovieLens 原始写法应能匹配"""
        r = mm.match_movie("Toy Story", 1995)
        assert r.get("movie_id") == 1


# ==================== 问题2: candidates 字段 ====================

class TestCandidatesField:
    """match_movie 返回 candidates 字段测试（对齐④契约）"""

    def test_matched_has_candidates(self, setup_db):
        r = mm.match_movie("Toy Story", 1995)
        assert "candidates" in r
        assert isinstance(r["candidates"], list)

    def test_ambiguous_has_candidates(self, setup_db):
        r = mm.match_movie("Dune")
        assert "candidates" in r
        assert isinstance(r["candidates"], list)
        assert len(r["candidates"]) >= 2
        for c in r["candidates"]:
            assert "movie_id" in c
            assert "title" in c
            assert "year" in c
            assert "genres" in c
            assert "match_score" in c

    def test_none_status_candidates_is_empty_list(self, setup_db):
        """无匹配时 candidates 应为空列表而非 None"""
        r = mm.match_movie("ThisMovieDoesNotExistXYZ", None)
        assert "candidates" in r
        assert isinstance(r["candidates"], list)
        assert r["candidates"] == []

    def test_candidates_genres_is_list(self, setup_db):
        """candidates 中 genres 必须是 list 而非 None"""
        r = mm.match_movie("Dune")
        for c in r["candidates"]:
            assert isinstance(c["genres"], list)


# ==================== 问题1: get_movies_by_ids 缺失占位 ====================

class TestGetMoviesByIdsPlaceholder:
    """get_movies_by_ids 缺失 ID 以 None 占位，保持顺序与长度"""

    def test_missing_id_returns_none(self, setup_db):
        """核心: [1, 999999, 999998] -> [movie1, None, None]"""
        res = mm.get_movies_by_ids([1, 999999, 999998])
        assert len(res) == 3, f"返回长度必须为3，实际{len(res)}"
        assert res[0] is not None and res[0]["movie_id"] == 1
        assert res[1] is None, "不存在的 999999 应为 None"
        assert res[2] is None, "不存在的 999998 应为 None"

    def test_length_matches_input(self, setup_db):
        """返回列表长度与输入严格一致"""
        ids = [1, 999999, 6, 888888, 7]
        res = mm.get_movies_by_ids(ids)
        assert len(res) == len(ids)

    def test_empty_input(self, setup_db):
        res = mm.get_movies_by_ids([])
        assert res == []

    def test_duplicate_ids_preserve_positions(self, setup_db):
        """重复 ID 保持每个位置对应"""
        res = mm.get_movies_by_ids([1, 1, 999999])
        assert len(res) == 3
        assert res[0]["movie_id"] == 1
        assert res[1]["movie_id"] == 1
        assert res[2] is None

    def test_order_preserved(self, setup_db):
        """顺序必须与输入一致"""
        ids = [7, 1, 8]
        res = mm.get_movies_by_ids(ids)
        assert res[0]["movie_id"] == 7
        assert res[1]["movie_id"] == 1
        assert res[2]["movie_id"] == 8

    def test_all_missing(self, setup_db):
        """全部不存在"""
        res = mm.get_movies_by_ids([999, 888, 777])
        assert len(res) == 3
        assert all(r is None for r in res)

    def test_genres_defensive_copy(self, setup_db):
        """返回的 genres 是独立列表，外部修改不影响缓存"""
        m = mm.get_movie(1)
        if m:
            m["genres"].append("__test__")
            m2 = mm.get_movie(1)
            assert "__test__" not in m2["genres"]


# ==================== 问题4: search_movies ====================

class TestSearchMovies:
    """search_movies 接口测试（v3.3 签名定稿）"""

    def test_limit_validation(self, setup_db):
        for bad in (-1, 0, True, "10"):
            with pytest.raises((ValueError, TypeError)):
                mm.search_movies(limit=bad)

    def test_reverse_year_range(self, setup_db):
        with pytest.raises(ValueError):
            mm.search_movies(year_from=2010, year_to=2000)

    def test_exclude_genres_combo_rejected(self, setup_db):
        with pytest.raises(ValueError):
            mm.search_movies(exclude_genres=["A|B"])

    def test_exclude_genres_case_insensitive(self, setup_db):
        """exclude_genres 大小写不敏感"""
        r_lower = mm.search_movies(genres=["Horror"], limit=20)
        r_upper = mm.search_movies(genres=["HORROR"], limit=20)
        assert len(r_lower) == len(r_upper), "大小写不应影响结果数量"

        # 排除 horror 类，大小写混合也应生效
        r_exclude = mm.search_movies(genres=["Action"], exclude_genres=["HORROR"], limit=20)
        for item in r_exclude:
            assert "Horror" not in item["genres"], f"Horror 应被排除: {item['title']}"

    def test_return_fields_complete(self, setup_db):
        """返回字段始终含 movie_id、title、year、genres"""
        results = mm.search_movies(genres=["Comedy"], limit=3)
        for item in results:
            assert "movie_id" in item
            assert "title" in item
            assert "year" in item
            assert "genres" in item
            assert isinstance(item["genres"], list), "genres 必须是 list"

    def test_returned_genres_is_list_not_none(self, setup_db):
        """genres 缺失返回 [] 而非 None"""
        results = mm.search_movies(genres=["Comedy"], limit=5)
        for item in results:
            assert item["genres"] is not None
            assert isinstance(item["genres"], list)

    def test_get_movie_nonexistent(self, setup_db):
        assert mm.get_movie(999999) is None

    def test_seed_reproducible(self, setup_db):
        """seed 保证结果可复现"""
        r1 = mm.search_movies(genres=["Sci-Fi"], limit=5, seed=42)
        r2 = mm.search_movies(genres=["Sci-Fi"], limit=5, seed=42)
        assert [x["movie_id"] for x in r1] == [x["movie_id"] for x in r2]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))
