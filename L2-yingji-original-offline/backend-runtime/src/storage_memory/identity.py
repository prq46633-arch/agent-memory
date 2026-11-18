"""“同一条记忆”的判断，以及 value 的标准化。

这是整个模块的地基：新增还是强化、要不要反转、能不能升级，
每条写入规则都先问一句“库里有没有同一条”。

身份规则（06 第三部分第 6 条）：
- 非电影类：user_id + about + layer + type + value，且 status = active
- 电影类：  user_id + about + layer + movie_id，且 status = active
            没能关联到 movie_id 时，退回用标准化后的片名（value）

注意 sentiment **不参与**身份判断。正因为如此，同一内容的“喜欢”和“不喜欢”
才会被认成同一条，反转规则（09 R4）才有可能触发。
如果把 sentiment 算进身份，库里会同时存着“喜欢科幻”和“讨厌科幻”两条有效记忆，
一起塞进提示词，自相矛盾。
"""

import re
from typing import Optional

# ---------------------------------------------------------------- 同义词
# value 标准化用。"Sci-Fi"、"science fiction"、"科幻" 都要变成 "sci-fi"，
# 否则同一个偏好会被当成三条不同的记忆，强化规则永远不触发。
# 以后词条会变多，到时候挪进单独的文件（06 第四部分已写明）。
SYNONYMS = {
    "science fiction": "sci-fi",
    "scifi": "sci-fi",
    "sci fi": "sci-fi",
    "科幻": "sci-fi",
    "romantic": "romance",
    "rom com": "comedy|romance",
    "romcom": "comedy|romance",
    "romantic comedy": "comedy|romance",
    "action comedy": "action|comedy",
    "horror comedy": "comedy|horror",
    # 07 第五部分的口语映射（依据 ReDial 用户发言出现次数）。
    # 本来是③的活，这里再兜一道底：③漏映射了，也不至于被白名单拒收。
    "funny": "comedy",
    "scary": "horror",
    "animated": "animation",
    "cartoon": "animation",
    "喜剧": "comedy",
    "恐怖": "horror",
    "动作": "action",
    "爱情": "romance",
    "动画": "animation",
    "纪录片": "documentary",
}

# 片名标准化时去掉的开头冠词。只去开头，不去中间：
# "The Lion King" → "lion king"，但 "Dumb and Dumber" 里的 and 不动。
LEADING_ARTICLES = ("the ", "a ", "an ")

# 片名里的年份，如 "The Lion King (1994)"
YEAR_IN_TITLE = re.compile(r"\s*\((\d{4})\)\s*$")


def normalize_value(value: str, type_: str) -> str:
    """把 value 统一成库里存的写法。

    通用处理：去首尾空格、转小写、把连续空格压成一个。
    genre 额外查同义词表；组合类型（comedy|romance）按字母排序去重，
    这样 "romance|comedy" 和 "comedy|romance" 会被认成同一条。
    """
    if value is None:
        return ""
    v = re.sub(r"\s+", " ", value.strip().lower())
    if not v:
        return ""
    if type_ == "genre":
        v = SYNONYMS.get(v, v)
        if "|" in v:
            parts = sorted({p.strip() for p in v.split("|") if p.strip()})
            v = "|".join(parts)
    elif type_ == "movie":
        v = normalize_title(v)
    return v


def normalize_title(title: str) -> str:
    """片名标准化，只用来做匹配，**不覆盖原始片名**。

    "The Lion King (1994)" → "lion king"

    标准化后的片名只是辅助匹配，不等于电影的唯一身份：
    数据里有 434 个标题对应多个不同的电影编号，所以同名不同年份的两部片，
    标准化结果是一样的。真正区分靠 movie_id，其次靠 movie_year。
    因此原始片名要另外保存在 movie_title 字段里。
    """
    t = re.sub(r"\s+", " ", (title or "").strip().lower())
    t = YEAR_IN_TITLE.sub("", t)          # 去掉结尾的 (1994)
    for art in LEADING_ARTICLES:          # 只去开头的冠词
        if t.startswith(art):
            t = t[len(art):]
            break
    return t.strip()


def extract_year_from_title(title: str) -> Optional[int]:
    """从 "The Lion King (1994)" 里取出 1994，没有就返回 None。"""
    m = YEAR_IN_TITLE.search(title or "")
    return int(m.group(1)) if m else None


def identity_key(user_id: int, about: str, layer: str, type_: str,
                 value: str, movie_id: Optional[int] = None,
                 movie_year: Optional[int] = None) -> tuple:
    """算出这条记忆的身份。两条记忆的身份相同，就是“同一条”。

    返回一个元组，方便直接比较或当字典的键。
    电影类用 movie_id；没有 movie_id 时用“标准化片名 + 年份”。

    年份必须算进去：只看片名的话，Dune（1984）和 Dune（2021）会被合并成一条
    （④审查时复现）。数据里有 434 个片名对应多部电影，这不是个别情况。
    年份为空时记为 0，和数据库唯一索引里的 COALESCE(movie_year, 0) 一致。
    “说了年份”和“没说年份”的同名电影怎么对上，见 store._find_unmatched_movie。
    """
    v = normalize_value(value, type_)
    if type_ == "movie":
        if movie_id is not None:
            return ("movie_id", user_id, about, layer, movie_id)
        return ("movie_title", user_id, about, layer, v, movie_year or 0)
    return ("plain", user_id, about, layer, type_, v)


def find_active_sql(user_id: int, about: str, layer: str, type_: str,
                    value: str, movie_id: Optional[int] = None,
                    movie_year: Optional[int] = None) -> tuple:
    """生成“按身份查这条有效记忆”的 SQL 条件和参数，可以直接拼进 WHERE。

    用法：
        where, params = find_active_sql(...)
        conn.execute(f"SELECT * FROM memories WHERE {where}", params)

    分支必须和 identity_key 完全一致，否则会出现“Python 认为不是同一条、
    数据库的唯一索引认为是”这种对不上的情况。两个函数放在同一个文件里，
    就是为了改的时候不会只改一半。
    """
    v = normalize_value(value, type_)
    if type_ == "movie" and movie_id is not None:
        return ("user_id = ? AND about = ? AND layer = ? AND type = 'movie' "
                "AND movie_id = ? AND status = 'active'",
                (user_id, about, layer, movie_id))
    if type_ == "movie":
        return ("user_id = ? AND about = ? AND layer = ? AND type = 'movie' "
                "AND movie_id IS NULL AND value = ? AND COALESCE(movie_year, 0) = ? "
                "AND status = 'active'",
                (user_id, about, layer, v, movie_year or 0))
    return ("user_id = ? AND about = ? AND layer = ? AND type = ? "
            "AND value = ? AND status = 'active'",
            (user_id, about, layer, type_, v))
