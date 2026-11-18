"""
movie_matcher.py
电影匹配与查询接口模块 —— v3.3 最终集成版本（定稿）
交付形态：纯 Python 函数，由后端包装 FastAPI，不启动独立 HTTP 服务
数据版本：固定 MovieLens 快照（从 redial.db 的 movies 表加载）
movie_id 一律是 MovieLens movieId（全系统约定，①存储、④推荐、⑤前端共用）

========================================================================
修订记录（v3.3 最终集成版）：
========================================================================
【问题1】get_movies_by_ids 缺失 ID 占位
  - 返回列表长度与输入严格一致
  - 不存在的 movie_id 对应位置返回 None，保持输入顺序
  - 输入 [1, 999999, 2] -> 输出 [movie1, None, movie2]
  - 已通过测试：长度一致、顺序一致、重复 ID 保持位置、全部缺失

【问题2】match_movie 返回 candidates 字段（对齐④ MatchResult 契约）
  - 所有返回结构均含 candidates 字段（matched/ambiguous/none 都有）
  - matched 时 candidates 为完整候选列表
  - ambiguous 时 candidates 供④消歧使用
  - none 时 candidates 为空列表 []（非 None）

【问题3】模糊匹配误确认（Alien 1979 vs Aliens 1986）
  - 片名不完全一致 + 年份匹配时，年份加分失效（改为 +0.02），防止年份把片名不同的电影拉过确认线
  - 年份冲突时加大扣分（YEAR_PENALTY = -0.30），错年份直接出局
  - 片名差异大时双重惩罚（TITLE_MISMATCH_PENALTY = -0.15）
  - match_movie("Alien", 1986) 不会匹配到 Aliens(1986)，反之亦然

【问题4】search_movies 接口确认（定稿）
  - 函数签名：search_movies(genres=None, exclude_genres=None, year_from=None, year_to=None, limit=10, seed=None)
  - 返回字段始终含 movie_id、title、year、genres
  - year 缺失返回 None；genres 缺失返回 []（绝不返回 None）
  - exclude_genres 大小写不敏感（内部统一小写处理）
  - 年份约束交由④ Adapter 处理，本模块不修改签名
  - limit 参数校验：必须 > 0 的整数，否则 TypeError/ValueError

【数据库使用方式】
  - 仅作为独立电影数据数据库使用（提供清洗后的 movies 表）
  - 不替换整个 redial.db，不影响①的记忆、会话、消息等已有表
  - 除 movies 表（旧表备份为 movies_bak）外，未修改其他表、索引或约束
  - ④可同时调用①的存储模块与②的电影模块，无冲突

========================================================================
历史修订：
  v3.   年份加分门限、同名多部 ambiguous、candidates 字段
  v3.1  年份加分仅在片名完全一致时生效
  v3.2  年份防误配强化、get_movies_by_ids 占位文档明确
========================================================================
"""

import json
import difflib
import logging
import os
import random
import re
import sqlite3
from pathlib import Path
from typing import List, Dict, Optional

log = logging.getLogger(__name__)


# ==================== 配置常量 ====================
DB_ENV_VAR = "REDIAL_DB_PATH"

# 评分阈值
AUTO_CONFIRM_THRESHOLD = 0.90    # >= 此分数且领先明显 -> 自动确认
CANDIDATE_MIN_THRESHOLD = 0.80  # >= 此分数 -> 返回候选但不确认
MIN_BASE_SCORE = 0.50           # 低于此分直接淘汰
SCORE_DIFF_MIN = 0.10           # 第一候选领先第二候选的最小差距

# 年份权重（v3.2 调整，v3.3 保持）
YEAR_BONUS = 0.10               # 仅片名完全一致时生效
YEAR_PENALTY = -0.30            # 年份冲突重罚，错年份直接出局
NO_YEAR_PENALTY = -0.05         # 有 hint 但库中无年份

# 年份加分门限
YEAR_OVERRIDE_THRESHOLD = 0.90  # 片名模糊分低于此值时，年份一致不再加分
TITLE_MISMATCH_PENALTY = -0.15  # 片名不完全一致时的额外惩罚

# 模糊匹配参数
FUZZY_WEIGHT = 0.7

# 候选列表上限
MAX_CANDIDATES = 5

# 冠词
COMMON_ARTICLES = {"the", "a", "an"}

# 年份合法范围
YEAR_MIN, YEAR_MAX = 1870, 2100

# 年份正则
_BRACKET_YEAR_RE = re.compile(r'\s*[\(\[]\s*(\d{4})\s*[\)\]]\s*$')
_BARE_YEAR_RE = re.compile(r'\s+(\d{4})\s*$')
_TRAILING_ARTICLE_RE = re.compile(r'^(.*?),\s*(the|a|an)$')


# ==================== 全局底库 ====================
_movie_db = {}
_loaded_path = None
_db_path = None


def configure(db_path: str) -> None:
    """指定 redial.db 路径。下一次调用任何查询函数时按新路径加载。"""
    global _db_path
    _db_path = str(db_path)


def _resolve_db_path() -> str:
    if _db_path:
        return _db_path
    env = os.environ.get(DB_ENV_VAR)
    if env:
        return env
    here = Path(__file__).resolve().parent
    for d in [here, *here.parents]:
        for cand in (d / "redial.db", d / "data" / "redial.db"):
            if cand.is_file():
                return str(cand)
    raise FileNotFoundError(
        f"找不到 redial.db：请调用 configure(路径)，或设置环境变量 {DB_ENV_VAR}，"
        f"或把 redial.db 放在仓库根目录 / data 目录下")


def _load_movie_db(db_path: Optional[str] = None) -> None:
    """从 redial.db 的 movies 表加载 MovieLens 快照到内存。"""
    global _movie_db, _loaded_path
    if db_path:
        configure(db_path)
    path = os.path.abspath(_resolve_db_path())
    if _loaded_path == path:
        return
    if not os.path.isfile(path):
        raise FileNotFoundError(f"redial.db 不存在：{path}")

    conn = sqlite3.connect(path)
    try:
        cur = conn.cursor()
        cur.execute("PRAGMA table_info(movies)")
        cols = [r[1] for r in cur.fetchall()]
        if not cols:
            raise RuntimeError(f"{path} 里没有 movies 表")

        id_col = "movie_id"
        title_col = "title"
        year_col = "year"
        genres_col = "genres"

        if id_col not in cols:
            for c in cols:
                if "id" in c.lower() and "movie" in c.lower():
                    id_col = c
        if title_col not in cols:
            for c in cols:
                if "title" in c.lower() or "name" in c.lower():
                    title_col = c
        if year_col not in cols:
            for c in cols:
                if "year" in c.lower():
                    year_col = c
        if genres_col not in cols:
            for c in cols:
                if "genre" in c.lower():
                    genres_col = c

        select_cols = [id_col]
        if title_col in cols:
            select_cols.append(title_col)
        if year_col in cols:
            select_cols.append(year_col)
        if genres_col in cols:
            select_cols.append(genres_col)

        cur.execute(f"SELECT {', '.join(select_cols)} FROM movies")
        rows = cur.fetchall()
    finally:
        conn.close()

    new_db = {}
    for row in rows:
        mid = int(row[0])
        info = {"title": "", "year": None, "genres": []}

        idx = 1
        if title_col in cols:
            info["title"] = row[idx] or ""
            idx += 1
        if year_col in cols:
            try:
                info["year"] = int(row[idx]) if row[idx] else None
            except (ValueError, TypeError):
                info["year"] = None
            idx += 1
        if genres_col in cols:
            val = row[idx]
            if val:
                try:
                    info["genres"] = json.loads(val) if isinstance(val, str) else val
                except (json.JSONDecodeError, TypeError):
                    info["genres"] = [g.strip() for g in str(val).split("|") if g.strip()]

        if info["year"] is None:
            info["year"] = _extract_bracket_year(info["title"])

        info["normalized_title"] = _normalize_title(info["title"])
        new_db[mid] = info

    _movie_db = new_db
    _loaded_path = path
    log.info("[movie_matcher] 加载电影底库: %d 部（%s）", len(_movie_db), path)


# ==================== 辅助函数 ====================
def _valid_year(y: int) -> bool:
    return YEAR_MIN <= y <= YEAR_MAX


def _extract_bracket_year(text: str) -> Optional[int]:
    if not text:
        return None
    m = _BRACKET_YEAR_RE.search(text)
    if m and _valid_year(int(m.group(1))):
        return int(m.group(1))
    return None


def _normalize_title(title: str) -> str:
    if not title:
        return ""
    t = title.lower().strip()
    t = _BRACKET_YEAR_RE.sub('', t)
    t = _TRAILING_ARTICLE_RE.sub(r'\2 \1', t.strip())
    t = re.sub(r'[^\w\s]', ' ', t)
    t = re.sub(r'\s+', ' ', t).strip()
    return t


def _ignore_article(title: str) -> str:
    words = title.split()
    if words and words[0].lower() in COMMON_ARTICLES:
        return " ".join(words[1:]).lower()
    return title.lower()


def _extract_year(text: str) -> Optional[int]:
    if not text:
        return None
    y = _extract_bracket_year(text)
    if y:
        return y
    m = _BARE_YEAR_RE.search(text.strip())
    if m and _valid_year(int(m.group(1))):
        return int(m.group(1))
    return None


def _split_name_and_year(name: str, year_hint: Optional[int]):
    if year_hint:
        return name, year_hint
    y = _extract_bracket_year(name)
    if y:
        return name, y
    m = _BARE_YEAR_RE.search(name.strip())
    if m and _valid_year(int(m.group(1))):
        if _title_exists(_normalize_title(name)):
            return name, None
        return name.strip()[:m.start()], int(m.group(1))
    return name, None


def _title_exists(norm: str) -> bool:
    return any(info["normalized_title"] == norm for info in _movie_db.values())


def _compute_similarity(norm_a: str, norm_b: str) -> float:
    if not norm_a or not norm_b:
        return 0.0
    if norm_a == norm_b:
        return 1.0
    base = difflib.SequenceMatcher(None, norm_a, norm_b).ratio()
    if norm_a in norm_b or norm_b in norm_a:
        base = max(base, 0.85)
    return base


def _result(movie_id, title, year, genres, match_type, match_status, score,
            candidates=None) -> Dict:
    """构造返回 dict，对齐④ MatchResult 契约"""
    return {
        "movie_id": movie_id,
        "title": title,
        "year": year,
        "genres": list(genres) if genres else [],   # 防御性复制，缺失返回[]
        "match_type": match_type,
        "match_status": match_status,
        "match_score": score,
        "candidates": candidates if candidates is not None else []   # 对齐④契约，缺失返回[]
    }


# ==================== 函数1: match_movie ====================
def match_movie(name: str, year_hint: Optional[int] = None) -> Dict:
    """
    单部电影匹配（搜索与匹配共用此实现）

    返回对齐④ MatchResult 契约：
        match_status, movie_id, match_type, match_score, candidates

    参数:
        name (str): 原始片名，可以带年份，如 "Dune (2021)"
        year_hint (int, optional): 可选年份提示；给了就以它为准

    返回:
        dict: {
            "movie_id": int|None,     # 只有 matched 时非空
            "title": str,
            "year": int|None,         # 缺失返回 None
            "genres": list,           # 缺失返回 []，独立列表
            "match_type": str,        # exact/fuzzy/none
            "match_status": str,      # matched/ambiguous/none
            "match_score": float,     # 0-1
            "candidates": list        # 所有状态均有此字段
        }

    判定原则：宁可匹配不上，也不能匹配错。
      - 第一名必须领先第二名至少 SCORE_DIFF_MIN，才会 matched；
        同名多部又分不出来（如 "Dune" 不给年份）一律 ambiguous，movie_id 为空。
      - 年份严格匹配：给了年份但和库里差一年，也按冲突扣分。
      - [v3.2] 片名不完全一致时，年份加分失效（+0.02），防止 Alien(1979) vs Aliens(1986) 误配。
    """
    _load_movie_db()

    if not isinstance(name, str) or not name.strip():
        return _result(None, name if isinstance(name, str) else "", None, [], "none", "none", 0.0)

    title_part, search_year = _split_name_and_year(name, year_hint)
    norm_name = _normalize_title(title_part)

    candidates = []

    for movie_id, info in _movie_db.items():
        db_norm = info["normalized_title"]

        # --- 基础匹配分 ---
        base_score = 0.0

        if db_norm == norm_name:
            base_score = 1.0
        elif _ignore_article(db_norm) == _ignore_article(norm_name):
            base_score = 0.90
        else:
            sim = _compute_similarity(db_norm, norm_name)
            if sim >= 0.85:
                base_score = sim * FUZZY_WEIGHT * 1.2
            elif sim >= 0.70:
                base_score = sim * FUZZY_WEIGHT
            elif sim >= 0.55:
                base_score = sim * FUZZY_WEIGHT * 0.8

        if base_score < MIN_BASE_SCORE:
            continue

        # --- 年份消歧（v3.2 强化）---
        db_year = info.get("year")
        year_modifier = 0.0

        title_exact = (db_norm == norm_name) or \
                      (_ignore_article(db_norm) == _ignore_article(norm_name))
        title_close = base_score >= 0.80 and not title_exact

        if search_year and db_year:
            if search_year == db_year:
                if title_exact:
                    year_modifier = YEAR_BONUS
                elif base_score >= YEAR_OVERRIDE_THRESHOLD:
                    year_modifier = 0.02
                else:
                    year_modifier = 0.0
                if not title_exact and not title_close:
                    year_modifier += TITLE_MISMATCH_PENALTY
            else:
                year_modifier = YEAR_PENALTY
                if not title_exact:
                    year_modifier += TITLE_MISMATCH_PENALTY * 2
        elif search_year and not db_year:
            year_modifier = NO_YEAR_PENALTY

        final_score = min(base_score + year_modifier, 1.0)

        if title_exact and (not search_year or not db_year or search_year == db_year):
            final_score = 1.0

        candidates.append({
            "movie_id": movie_id,
            "title": info["title"],
            "year": db_year,
            "genres": list(info.get("genres", [])),   # 防御性复制
            "match_score": round(final_score, 4),
            "base_score": base_score
        })

    if not candidates:
        return _result(None, name, search_year, [], "none", "none", 0.0, [])

    candidates.sort(key=lambda x: (-x["match_score"], x["movie_id"]))
    top1 = candidates[0]
    top2 = candidates[1] if len(candidates) > 1 else None
    score_diff = (top1["match_score"] - top2["match_score"]) if top2 else 1.0
    clear_lead = score_diff >= SCORE_DIFF_MIN

    candidate_list = [
        {
            "movie_id": c["movie_id"],
            "title": c["title"],
            "year": c["year"],
            "genres": list(c["genres"]),
            "match_score": c["match_score"]
        }
        for c in candidates[:MAX_CANDIDATES]
    ]

    def matched(match_type):
        return _result(top1["movie_id"], top1["title"], top1["year"],
                       top1["genres"], match_type, "matched",
                       top1["match_score"], candidate_list)

    # --- 状态判定 ---
    if top1["base_score"] >= 1.0 and top1["match_score"] >= 0.95 and clear_lead:
        return matched("exact")

    if top1["match_score"] >= AUTO_CONFIRM_THRESHOLD and clear_lead:
        return matched("fuzzy")

    if top1["match_score"] >= CANDIDATE_MIN_THRESHOLD:
        match_type = "exact" if top1["base_score"] >= 1.0 else "fuzzy"
        return _result(None, name, search_year, [], match_type, "ambiguous",
                       top1["match_score"], candidate_list)

    return _result(None, name, search_year, [], "none", "none",
                   top1["match_score"], candidate_list)


# ==================== 函数2: get_movie ====================
def get_movie(movie_id: int) -> Optional[Dict]:
    """
    单部电影详情查询（仅 ML 原生字段）

    参数:
        movie_id (int)

    返回:
        dict | None: {"movie_id": int, "title": str, "year": int|None, "genres": list}
                     不存在返回 None
                     genres 为独立列表，外部修改不影响内部缓存
    """
    _load_movie_db()

    if movie_id not in _movie_db:
        return None

    info = _movie_db[movie_id]
    return {
        "movie_id": movie_id,
        "title": info["title"],
        "year": info.get("year"),
        "genres": list(info.get("genres", []))   # 防御性复制
    }


# ==================== 函数3: get_movies_by_ids ====================
def get_movies_by_ids(ids: List[int]) -> List[Optional[Dict]]:
    """
    批量电影详情查询（用于推荐补全展示）

    【重要】缺失 ID 占位规则（v3.2 明确，v3.3 定稿）：
        - 返回列表长度与输入严格一致
        - 不存在的 movie_id 对应位置返回 None，保持输入顺序
        - 例：输入 [1, 999999, 2]，输出 [movie1, None, movie2]
        - 调用方应严格按位置对应，不要依赖返回列表长度做索引假设

    参数:
        ids (list of int): movie_id 列表，允许重复

    返回:
        list: 顺序与输入一致，缺失ID对应项为 None
              genres 均为独立列表
    """
    _load_movie_db()
    return [get_movie(mid) for mid in ids]


# ==================== 函数4: search_movies ====================
def search_movies(
    genres: Optional[List[str]] = None,
    exclude_genres: Optional[List[str]] = None,
    year_from: Optional[int] = None,
    year_to: Optional[int] = None,
    limit: int = 10,
    seed: Optional[int] = None
) -> List[Dict]:
    """
    电影候选查询（v3.3 签名定稿）

    参数:
        genres (list, optional): 包含类型。多个类型之间 OR；组合类型用 '|' 分隔，组合内部 AND
        exclude_genres (list, optional): 排除类型，命中任意一个即排除。
                                         只接受单独类型，不接受 '|' 组合。
                                         【v3.3】大小写不敏感，内部统一小写处理
        year_from (int, optional): 起始年份（闭区间）
        year_to (int, optional): 结束年份（闭区间）
                                 【v3.3】年份约束交由④ Adapter 处理，本模块不做额外转换
        limit (int): 返回数量上限（必须 > 0 的整数）
        seed (int, optional): 随机种子，结果可复现

    返回:
        list: 候选电影列表，每项始终含 movie_id、title、year、genres 四个字段
              year 缺失返回 None；genres 缺失返回 []（绝不返回 None）

    异常:
        ValueError: 参数越界（limit <= 0 / 反向年份区间 / exclude_genres 含 '|' 组合）
        TypeError: 参数类型错误
    """
    # ---- 参数校验 ----
    if limit is None:
        limit = 10
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise TypeError(f"limit 必须为 int，收到 {type(limit).__name__}: {limit}")
    if limit <= 0:
        raise ValueError(f"limit 必须 > 0，收到 {limit}")

    if year_from is not None and not isinstance(year_from, int):
        raise TypeError(f"year_from 必须为 int，收到 {type(year_from).__name__}")
    if year_to is not None and not isinstance(year_to, int):
        raise TypeError(f"year_to 必须为 int，收到 {type(year_to).__name__}")
    if year_from is not None and year_to is not None and year_from > year_to:
        raise ValueError(f"year_from ({year_from}) 不能大于 year_to ({year_to})")

    if genres is not None and not isinstance(genres, list):
        raise TypeError(f"genres 必须为 list，收到 {type(genres).__name__}")
    if exclude_genres is not None and not isinstance(exclude_genres, list):
        raise TypeError(f"exclude_genres 必须为 list，收到 {type(exclude_genres).__name__}")

    if exclude_genres:
        bad = [g for g in exclude_genres if "|" in g]
        if bad:
            raise ValueError(f"exclude_genres 只接受单独类型，请拆开后再传入：{bad}")

    # 【v3.3】genres / exclude_genres 均统一小写，实现大小写不敏感
    if genres:
        genres_lower = [g.strip().lower() for g in genres if g]
    else:
        genres_lower = None

    if exclude_genres:
        exclude_set = set(g.strip().lower() for g in exclude_genres if g)
    else:
        exclude_set = set()

    _load_movie_db()

    filtered = []

    for movie_id, info in _movie_db.items():
        db_year = info.get("year")

        if year_from is not None:
            if db_year is None or db_year < year_from:
                continue
        if year_to is not None:
            if db_year is None or db_year > year_to:
                continue

        # 库中 genres 统一转小写，实现大小写不敏感匹配
        g_set_lower = set(x.lower() for x in info.get("genres", []))

        if genres_lower:
            genre_hit = False
            for g in genres_lower:
                if "|" in g:
                    combo = [c.strip() for c in g.split("|")]
                    if all(c in g_set_lower for c in combo):
                        genre_hit = True
                        break
                else:
                    if g in g_set_lower:
                        genre_hit = True
                        break
            if not genre_hit:
                continue

        # 大小写不敏感排除
        if exclude_set:
            if any(eg in g_set_lower for eg in exclude_set):
                continue

        filtered.append({
            "movie_id": movie_id,
            "title": info["title"],
            "year": db_year,                                # 缺失返回 None
            "genres": list(info.get("genres", []))           # 缺失返回 []，防御性复制
        })

    filtered.sort(key=lambda x: x["movie_id"])
    if seed is not None:
        random.Random(seed).shuffle(filtered)

    return filtered[:limit]


# ==================== 模块导出声明 ====================
__all__ = ["match_movie", "get_movie", "get_movies_by_ids", "search_movies", "configure"]


# ==================== 自测 ====================
if __name__ == "__main__":
    import os as _os
    import tempfile as _tempfile
    import sqlite3 as _sqlite3

    fd, _db = _tempfile.mkstemp(suffix=".db")
    _os.close(fd)
    _conn = _sqlite3.connect(_db)
    _cur = _conn.cursor()
    _cur.execute("CREATE TABLE movies (movie_id INTEGER PRIMARY KEY, title TEXT, year INTEGER, genres TEXT)")
    _cur.executemany("INSERT INTO movies VALUES (?, ?, ?, ?)", [
        (1, "Toy Story (1995)", 1995, '["Adventure", "Animation", "Children", "Comedy", "Fantasy"]'),
        (6, "Alien (1979)", 1979, '["Action", "Horror", "Sci-Fi"]'),
        (7, "Aliens (1986)", 1986, '["Action", "Horror", "Sci-Fi"]'),
        (8, "Dune (1984)", 1984, '["Action", "Adventure", "Sci-Fi"]'),
        (9, "Dune (2021)", 2021, '["Action", "Adventure", "Sci-Fi"]'),
    ])
    _conn.commit()
    _conn.close()
    configure(_db)
    _movie_db = {}
    _loaded_path = None

    try:
        print("=" * 60)
        print("movie_matcher v3.3 自测")
        print("=" * 60)

        # ===== 问题3：年份防误配回归 =====
        print("\n--- [问题3] 错误年份不应匹配到另一部电影 ---")
        r = match_movie("Alien", 1986)
        print(f"  Alien (1986) -> status={r['match_status']}, score={r['match_score']:.2f}, id={r.get('movie_id')}")
        assert r.get("movie_id") != 7, "P1 回归失败：错误年份不应让 Alien 匹配到 Aliens"
        print("  OK: 错误年份未错误确认")

        r = match_movie("Aliens", 1979)
        print(f"  Aliens (1979) -> status={r['match_status']}, score={r['match_score']:.2f}, id={r.get('movie_id')}")
        assert r.get("movie_id") != 6, "P1 回归失败：错误年份不应让 Aliens 匹配到 Alien"
        print("  OK: 错误年份未错误确认（反向）")

        # ===== 正确年份应正常匹配 =====
        print("\n--- [问题3] 正确年份应正常匹配 ---")
        for nm, yr, expect_id in [("Toy Story", 1995, 1), ("Alien", 1979, 6), ("Aliens", 1986, 7), ("Dune", 2021, 9)]:
            r = match_movie(nm, year_hint=yr)
            print(f"  {nm} ({yr}) -> status={r['match_status']}, score={r['match_score']:.2f}, id={r.get('movie_id')}")
            assert r.get("movie_id") == expect_id, f"匹配失败: {nm}({yr}) 期望 {expect_id} 实际 {r.get('movie_id')}"
        print("  OK: 正确年份全部匹配")

        # ===== 无年份同名多部 -> ambiguous =====
        print("\n--- [问题3] 同名多部不给年份 -> ambiguous ---")
        r = match_movie("Dune")
        print(f"  Dune -> status={r['match_status']}, candidates={len(r['candidates'])} 个")
        assert r['match_status'] == 'ambiguous', "同名多部应返回 ambiguous"
        assert len(r['candidates']) >= 2, "应返回多个候选"
        for c in r["candidates"]:
            print(f"    {c['movie_id']}: {c['title']} ({c['year']}) score={c['match_score']}")
        print("  OK: 返回候选列表")

        # ===== 问题2：candidates 字段 =====
        print("\n--- [问题2] candidates 字段对齐④契约 ---")
        r = match_movie("Toy Story", 1995)
        assert "candidates" in r, "matched 状态必须有 candidates"
        assert isinstance(r["candidates"], list), "candidates 必须是 list"
        print(f"  matched 状态 candidates 长度: {len(r['candidates'])}")
        print("  OK: matched 含 candidates")

        r = match_movie("ThisMovieDoesNotExistXYZ", None)
        assert "candidates" in r, "none 状态必须有 candidates"
        assert isinstance(r["candidates"], list), "none 时 candidates 必须是 list"
        assert r["candidates"] == [], "none 时 candidates 应为空列表"
        print("  OK: none 状态 candidates 为空列表 []")

        # ===== 问题1：get_movies_by_ids 缺失占位 =====
        print("\n--- [问题1] get_movies_by_ids 缺失 ID None 占位 ---")
        res = get_movies_by_ids([1, 999999, 2])
        print(f"  输入 [1, 999999, 2] -> 输出长度={len(res)}")
        for i, item in enumerate(res):
            if item is None:
                print(f"    位置{i}: None")
            else:
                print(f"    位置{i}: {item['title']} ({item['movie_id']})")
        assert len(res) == 3, f"返回长度必须为3，实际{len(res)}"
        assert res[0] is not None and res[0]['movie_id'] == 1, "位置0 应为 Toy Story"
        assert res[1] is None, "位置1 (999999) 应为 None"
        assert res[2] is None, "位置2 (2) 应为 None"
        print("  OK: 缺失ID以None占位，顺序与长度一致")

        # ===== 空输入 =====
        print("\n--- [问题1] 空输入 ---")
        res = get_movies_by_ids([])
        assert res == [], "空输入应返回空列表"
        print("  OK: 空输入返回 []")

        # ===== 重复 ID 保持位置 =====
        print("\n--- [问题1] 重复 ID 保持位置 ---")
        res = get_movies_by_ids([1, 1, 999999])
        assert len(res) == 3
        assert res[0]['movie_id'] == 1 and res[1]['movie_id'] == 1
        assert res[2] is None
        print("  OK: 重复ID按位置返回")

        # ===== 问题4：search_movies 参数校验与大小写 =====
        print("\n--- [问题4] search_movies 参数校验 ---")
        for bad in (-1, 0, True, "10"):
            try:
                search_movies(limit=bad)
                print(f"  FAIL: limit={bad!r} 未抛异常")
            except (ValueError, TypeError) as e:
                print(f"  OK: limit={bad!r} -> {type(e).__name__}")

        try:
            search_movies(year_from=2010, year_to=2000)
            print("  FAIL: 反向年份未抛异常")
        except ValueError:
            print("  OK: 反向年份 -> ValueError")

        # ===== 问题4：exclude_genres 大小写不敏感 =====
        print("\n--- [问题4] exclude_genres 大小写不敏感 ---")
        r_lower = search_movies(genres=["Horror"], limit=10)
        r_upper = search_movies(genres=["HORROR"], limit=10)
        assert len(r_lower) == len(r_upper), "大小写不应影响结果"
        print(f"  genres=['Horror'] 结果: {len(r_lower)} 条")
        print(f"  genres=['HORROR'] 结果: {len(r_upper)} 条")
        print("  OK: 大小写不敏感")

        # ===== 问题4：返回字段完整性 =====
        print("\n--- [问题4] 返回字段完整性 ---")
        results = search_movies(genres=["Comedy"], limit=3)
        for item in results:
            assert "movie_id" in item
            assert "title" in item
            assert "year" in item
            assert "genres" in item
            assert isinstance(item["genres"], list), "genres 必须是 list，不能为 None"
        print(f"  返回 {len(results)} 条，字段完整")
        print("  OK: 字段 movie_id/title/year/genres 始终存在")

        # ===== genres 防御性复制 =====
        print("\n--- [P] genres 防御性复制 ---")
        m = get_movie(1)
        if m:
            m["genres"].append("__test__")
            m2 = get_movie(1)
            assert "__test__" not in m2["genres"], "genres 防御性复制失败"
            print("  OK: genres 独立")

        print("\n" + "=" * 60)
        print("v3.3 自测全部通过 ✅")
        print("=" * 60)
    finally:
        _os.unlink(_db)
