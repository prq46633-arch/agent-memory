"""
movie_matcher.py
电影匹配与查询接口模块
交付形态：纯 Python 函数，由后端包装 FastAPI，不启动独立 HTTP 服务
数据版本：固定 MovieLens 快照（从 redial.db movies 表加载）
movie_id 一律是 MovieLens movieId（全系统约定，①存储、④推荐、⑤前端共用）

修订记录（v2，配合④的 MovieQuery 接口和①的记忆身份规则）：
  1. 同名多部且分不出来时返回 ambiguous，不再自动选一部（如 Dune 1984 / 2021 不给年份）
  2. 修正年份正则：能识别 "Dune (2021)"、"Dune [2021]"
  3. 兼容 MovieLens 原始片名写法 "Lion King, The"；movies 表没有年份列时从片名里取年份
  4. 片名本身带数字（"1917"、"Blade Runner 2049"）时，不把它误当成年份
  5. 数据库路径不再写死：configure() / 环境变量 REDIAL_DB_PATH / 自动查找
  6. 缓存记住加载的是哪个文件，换文件会重新加载
  7. search_movies 用局部 random.Random(seed)，不改全局随机状态
  8. exclude_genres 只接受单独类型，传入 "A|B" 组合会报 ValueError
四个函数的参数和返回格式不变。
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
DB_ENV_VAR = "REDIAL_DB_PATH"   # 环境变量：数据库路径

# 评分阈值
AUTO_CONFIRM_THRESHOLD = 0.90    # >= 此分数且领先明显 -> 自动确认
CANDIDATE_MIN_THRESHOLD = 0.80  # >= 此分数 -> 返回候选但不确认
MIN_BASE_SCORE = 0.50           # 低于此分直接淘汰
SCORE_DIFF_MIN = 0.10           # 第一候选领先第二候选的最小差距（所有 matched 分支都要满足）

# 年份权重
YEAR_BONUS = 0.15               # 年份一致加分
YEAR_PENALTY = -0.20            # 年份冲突扣分（严格匹配：差一年也算冲突）
NO_YEAR_PENALTY = -0.05         # 有 hint 但库中无年份

# 模糊匹配参数
FUZZY_WEIGHT = 0.7              # 模糊基础分权重

# 冠词（用于辅助消歧）
COMMON_ARTICLES = {"the", "a", "an"}

# 年份合法范围（与①存储模块的 movie_year 校验一致）
YEAR_MIN, YEAR_MAX = 1870, 2100

# 年份正则
#   片名末尾的括号/方括号年份："Dune (2021)"、"Dune [2021]"、"Toy Story (1995) "
_BRACKET_YEAR_RE = re.compile(r'\s*[\(\[]\s*(\d{4})\s*[\)\]]\s*$')
#   片名末尾不带括号的四位数字："Dune 2021"（也可能是片名的一部分，如 "Blade Runner 2049"）
_BARE_YEAR_RE = re.compile(r'\s+(\d{4})\s*$')
#   MovieLens 原始写法，冠词后置："lion king, the" -> "the lion king"
_TRAILING_ARTICLE_RE = re.compile(r'^(.*?),\s*(the|a|an)$')


# ==================== 全局底库 ====================
_movie_db = {}          # {movie_id: {"title": str, "year": int|None, "genres": list, "normalized_title": str}}
_loaded_path = None     # 当前缓存对应的数据库文件（绝对路径）；换文件时会重新加载
_db_path = None         # configure() 设置的路径


def configure(db_path: str) -> None:
    """指定 redial.db 路径。下一次调用任何查询函数时按新路径加载。"""
    global _db_path
    _db_path = str(db_path)


def _resolve_db_path() -> str:
    """数据库路径的优先级：configure() > 环境变量 REDIAL_DB_PATH > 自动查找。

    自动查找：从本文件所在目录往上逐级找 redial.db 或 data/redial.db，
    这样仓库克隆到谁的电脑、放在哪个目录都能找到。
    """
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
    """从 redial.db 的 movies 表加载 MovieLens 快照到内存。

    缓存按文件区分：路径和上次一样就直接用缓存；换了文件就清空重新加载，
    不会把旧文件的电影当成新文件的。
    """
    global _movie_db, _loaded_path
    if db_path:
        configure(db_path)   # 与原版兼容：显式加载过的路径，后续调用继续使用
    path = os.path.abspath(_resolve_db_path())
    if _loaded_path == path:
        return
    if not os.path.isfile(path):
        raise FileNotFoundError(f"redial.db 不存在：{path}")

    conn = sqlite3.connect(path)
    try:
        cur = conn.cursor()

        # 探测 movies 表结构
        cur.execute("PRAGMA table_info(movies)")
        cols = [r[1] for r in cur.fetchall()]
        if not cols:
            raise RuntimeError(f"{path} 里没有 movies 表")

        # 动态适配列名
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

        # 没有年份列（或年份为空）时，从 MovieLens 片名 "Toy Story (1995)" 里取年份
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
    """只取片名末尾括号/方括号里的年份："Dune (2021)" -> 2021。"""
    if not text:
        return None
    m = _BRACKET_YEAR_RE.search(text)
    if m and _valid_year(int(m.group(1))):
        return int(m.group(1))
    return None


def _normalize_title(title: str) -> str:
    """标准化：小写，去括号年份，冠词后置还原，去标点，合并空格。

    "Dune (2021)" / "Dune [2021]"        -> "dune"
    "Lion King, The (1994)"              -> "the lion king"
    "The Lion King"                      -> "the lion king"
    开头冠词保留（由 _ignore_article 辅助比较），与原版行为一致。
    """
    if not title:
        return ""
    t = title.lower().strip()
    t = _BRACKET_YEAR_RE.sub('', t)                     # 去末尾括号/方括号年份
    t = _TRAILING_ARTICLE_RE.sub(r'\2 \1', t.strip())   # "lion king, the" -> "the lion king"
    t = re.sub(r'[^\w\s]', ' ', t)                      # 去标点
    t = re.sub(r'\s+', ' ', t).strip()                  # 合并空格
    return t


def _ignore_article(title: str) -> str:
    """忽略冠词（辅助消歧，不用于最终匹配判定）"""
    words = title.split()
    if words and words[0].lower() in COMMON_ARTICLES:
        return " ".join(words[1:]).lower()
    return title.lower()


def _extract_year(text: str) -> Optional[int]:
    """从文本中提取年份：先看括号/方括号，再看末尾不带括号的四位数字。"""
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
    """把用户说的片名拆成（用于比较的片名, 年份）。

    - 给了 year_hint：直接用；片名里的括号年份照常去掉。
    - 片名末尾有括号年份 "Dune (2021)"：取出来当年份。
    - 片名末尾是不带括号的四位数字 "Dune 2021"：
      如果整串本身就是库里的片名（"1917"、"Blade Runner 2049"），按片名处理，不当年份；
      否则去掉数字，把它当年份。
    """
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
    """计算两字符串相似度（0-1）"""
    if not norm_a or not norm_b:
        return 0.0
    if norm_a == norm_b:
        return 1.0
    base = difflib.SequenceMatcher(None, norm_a, norm_b).ratio()
    if norm_a in norm_b or norm_b in norm_a:
        base = max(base, 0.85)
    return base


def _result(movie_id, title, year, genres, match_type, match_status, score) -> Dict:
    return {"movie_id": movie_id, "title": title, "year": year, "genres": genres,
            "match_type": match_type, "match_status": match_status, "match_score": score}


# ==================== 函数1: match_movie ====================
def match_movie(name: str, year_hint: Optional[int] = None) -> Dict:
    """
    单部电影匹配（搜索与匹配共用此实现）

    参数:
        name (str): 原始片名，可以带年份，如 "Dune (2021)"
        year_hint (int, optional): 可选年份提示；给了就以它为准

    返回:
        dict: {
            "movie_id": int|None,     # MovieLens movieId；只有 matched 时非空
            "title": str,
            "year": int|None,
            "genres": list,
            "match_type": str,        # exact/fuzzy/none
            "match_status": str,      # matched/ambiguous/none
            "match_score": float      # 0-1
        }

    判定原则：宁可匹配不上，也不能匹配错。
      - 第一名必须领先第二名至少 SCORE_DIFF_MIN，才会 matched；
        同名多部又分不出来（如 "Dune" 不给年份）一律 ambiguous，movie_id 为空。
      - 年份严格匹配：给了年份但和库里差一年，也按冲突扣分。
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
            # 标准化完全一致
            base_score = 1.0
        elif _ignore_article(db_norm) == _ignore_article(norm_name):
            # 忽略冠词后一致
            base_score = 0.90
        else:
            # 模糊相似
            sim = _compute_similarity(db_norm, norm_name)
            if sim >= 0.85:
                base_score = sim * FUZZY_WEIGHT * 1.2
            elif sim >= 0.70:
                base_score = sim * FUZZY_WEIGHT
            elif sim >= 0.55:
                base_score = sim * FUZZY_WEIGHT * 0.8

        if base_score < MIN_BASE_SCORE:
            continue

        # --- 年份消歧 ---
        db_year = info.get("year")
        year_modifier = 0.0

        if search_year and db_year:
            if search_year == db_year:
                year_modifier = YEAR_BONUS
            else:
                year_modifier = YEAR_PENALTY
        elif search_year and not db_year:
            year_modifier = NO_YEAR_PENALTY

        final_score = min(base_score + year_modifier, 1.0)

        # 特殊：标准化完全一致且年份无冲突 -> 满分（是否确认还要看有没有并列的第二名）
        if db_norm == norm_name and (not search_year or not db_year or search_year == db_year):
            final_score = 1.0

        candidates.append({
            "movie_id": movie_id,
            "title": info["title"],
            "year": db_year,
            "genres": info.get("genres", []),
            "match_score": round(final_score, 4),
            "base_score": base_score
        })

    if not candidates:
        return _result(None, name, search_year, [], "none", "none", 0.0)

    # 排序：分数高的在前；同分按 movie_id，保证结果稳定
    candidates.sort(key=lambda x: (-x["match_score"], x["movie_id"]))
    top1 = candidates[0]
    top2 = candidates[1] if len(candidates) > 1 else None
    score_diff = (top1["match_score"] - top2["match_score"]) if top2 else 1.0
    clear_lead = score_diff >= SCORE_DIFF_MIN

    def matched(match_type):
        return _result(top1["movie_id"], top1["title"], top1["year"], top1["genres"],
                       match_type, "matched", top1["match_score"])

    # --- 状态判定 ---

    # 1. 标准化完全一致、分数高、且明显领先第二名 -> matched
    if top1["base_score"] >= 1.0 and top1["match_score"] >= 0.95 and clear_lead:
        return matched("exact")

    # 2. >= 0.90 且明显优于第二候选 -> matched
    if top1["match_score"] >= AUTO_CONFIRM_THRESHOLD and clear_lead:
        return matched("fuzzy")

    # 3. 分数够高但和第二名分不开（同名多部），或 0.80 ～ 0.90 -> 候选不确认
    if top1["match_score"] >= CANDIDATE_MIN_THRESHOLD:
        match_type = "exact" if top1["base_score"] >= 1.0 else "fuzzy"
        return _result(None, name, search_year, [], match_type, "ambiguous", top1["match_score"])

    # 4. < 0.80 -> 无匹配
    return _result(None, name, search_year, [], "none", "none", top1["match_score"])


# ==================== 函数2: get_movie ====================
def get_movie(movie_id: int) -> Optional[Dict]:
    """
    单部电影详情查询（仅 ML 原生字段）

    参数:
        movie_id (int)

    返回:
        dict | None: {"movie_id": int, "title": str, "year": int|None, "genres": list}
                     不存在返回 None
    """
    _load_movie_db()

    if movie_id not in _movie_db:
        return None

    info = _movie_db[movie_id]
    return {
        "movie_id": movie_id,
        "title": info["title"],
        "year": info.get("year"),
        "genres": info.get("genres", [])
    }


# ==================== 函数3: get_movies_by_ids ====================
def get_movies_by_ids(ids: List[int]) -> List[Optional[Dict]]:
    """
    批量电影详情查询（用于推荐补全展示）

    参数:
        ids (list of int)

    返回:
        list: 顺序与输入一致，缺失ID对应项为 None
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
    电影候选查询

    参数:
        genres (list, optional): 包含类型。多个类型之间 OR；组合类型用 '|' 分隔，组合内部 AND
                                 例：["Comedy", "Action|Adventure"] = 喜剧，或 既动作又冒险
        exclude_genres (list, optional): 排除类型，命中任意一个即排除。
                                 只接受单独类型，不接受 '|' 组合（与④的硬过滤一致）；
                                 组合排除条件请先拆成单独类型再传入。
        year_from (int, optional): 起始年份（闭区间）；年份缺失的电影不通过
        year_to (int, optional): 结束年份（闭区间）；年份缺失的电影不通过
        limit (int): 返回数量上限
        seed (int, optional): 随机种子。同一个 seed 结果完全相同，用于三策略对比实验；
                              使用局部随机数生成器，不影响全局 random 状态。
                              不给 seed 时按 movie_id 升序返回。

    返回:
        list: 候选电影列表，含基础字段

    异常:
        ValueError: exclude_genres 里出现 '|' 组合
    """
    if exclude_genres:
        bad = [g for g in exclude_genres if "|" in g]
        if bad:
            raise ValueError(f"exclude_genres 只接受单独类型，请拆开后再传入：{bad}")

    _load_movie_db()

    filtered = []

    for movie_id, info in _movie_db.items():
        db_year = info.get("year")

        # 年份过滤（闭区间）
        if year_from is not None:
            if db_year is None or db_year < year_from:
                continue
        if year_to is not None:
            if db_year is None or db_year > year_to:
                continue

        # 类型过滤
        g_set = set(info.get("genres", []))

        # 包含 genres（OR 逻辑；组合内 AND）
        if genres:
            genre_hit = False
            for g in genres:
                if "|" in g:
                    combo = g.split("|")
                    if all(c in g_set for c in combo):
                        genre_hit = True
                        break
                else:
                    if g in g_set:
                        genre_hit = True
                        break
            if not genre_hit:
                continue

        # 排除 genres（命中任意一个即排除）
        if exclude_genres and any(eg in g_set for eg in exclude_genres):
            continue

        filtered.append({
            "movie_id": movie_id,
            "title": info["title"],
            "year": db_year,
            "genres": info.get("genres", [])
        })

    # 先按 movie_id 排好，保证同一个 seed 在任何机器上打乱结果都一样
    filtered.sort(key=lambda x: x["movie_id"])
    if seed is not None:
        random.Random(seed).shuffle(filtered)

    return filtered[:limit]


# ==================== 模块导出声明 ====================
__all__ = ["match_movie", "get_movie", "get_movies_by_ids", "search_movies", "configure"]


# ==================== 自测 ====================
if __name__ == "__main__":
    print("=" * 60)
    print("movie_matcher 自测（需要能找到 redial.db）")
    print("=" * 60)

    print("\n--- 测试 match_movie ---")
    test_cases = [
        ("Toy Story", 1995),
        ("The Lion King", 1994),
        ("Final Fantasy: The Spirits Within", 2001),
        ("Avatar", None),
        ("这不是电影啊随便打的", None),
    ]
    for name, year in test_cases:
        r = match_movie(name, year_hint=year)
        print(f"  {name!r:45s} -> status={r['match_status']:10s} "
              f"score={r['match_score']:.2f} id={r['movie_id']}")

    print("\n--- 测试 get_movie ---")
    m = get_movie(1)
    print(f"  movie_id=1 -> {m['title']} ({m['year']}) genres={m['genres']}" if m else "  movie_id=1 -> None")

    print("\n--- 测试 get_movies_by_ids ---")
    for i, m in enumerate(get_movies_by_ids([1, 2, 999999])):
        print(f"  [{i}] {m['title'] if m else None}")

    print("\n--- 测试 search_movies ---")
    for m in search_movies(genres=["Comedy"], year_from=1995, year_to=2005, limit=5):
        print(f"    {m['movie_id']}: {m['title']} ({m['year']})")

    print("\n--- 测试 search_movies 组合类型 (Action|Adventure) ---")
    for m in search_movies(genres=["Action|Adventure"], limit=3, seed=42):
        print(f"    {m['movie_id']}: {m['title']} genres={m['genres']}")

    print("\n" + "=" * 60)
    print("自测完成")
    print("=" * 60)
