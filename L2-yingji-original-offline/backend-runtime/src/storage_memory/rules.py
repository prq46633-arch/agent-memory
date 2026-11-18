"""记忆规则的纯计算（对应 09《记忆规则说明》R0–R9 和第四部分的打分）。

这个文件里**全是纯函数**：输入是值，输出是值，不读库、不写库、不看时间。

为什么这样写：
记忆模块最容易出错的是规则本身（置信度算错、边界漏了、方向反了），
数据库操作反而比较机械。把易错的部分抽成纯函数，测试不用建库、不用造会话，
几毫秒跑完几十个用例，错了一眼看出是哪条规则。

硬约束：这个文件**不许 import db.py**。一旦开始读库，上面这些好处全没了。
读库、写库、写日志都是 store.py 的事；store 把读到的值交给这里算，再把结果写回去。
"""

from typing import Optional

from .config import MemoryConfig, DEFAULT_CONFIG
from .identity import normalize_value, normalize_title
from .models import (ABOUT_VALUES, LAYER_VALUES, TYPE_VALUES, SEEN_VALUES,
                     SENTIMENT_VALUES, STRENGTH_VALUES)

# 07 第五部分：MovieLens 的类型表（不含 IMAX 和 (no genres listed)）
GENRE_VALUES = (
    "action", "adventure", "animation", "children", "comedy", "crime",
    "documentary", "drama", "fantasy", "film-noir", "horror", "musical",
    "mystery", "romance", "sci-fi", "thriller", "war", "western",
)
INTENT_VALUES = ("assert", "forget")


# ================================================================ R0 过滤
def check_candidate(c: dict, cfg: MemoryConfig = DEFAULT_CONFIG) -> Optional[str]:
    """检查一条候选是否合格。合格返回 None，不合格返回拒收原因（中文）。

    单条不合格只拒收这一条，其他照常处理（08 第四部分）。
    原因要写清楚是哪个字段、什么值，③看到返回值就知道怎么改抽取。
    """
    if not isinstance(c, dict):
        return "候选不是对象"

    intent = c.get("intent", "assert")
    if intent not in INTENT_VALUES:
        return f"intent 取值 {intent!r} 不合法，只能是 assert / forget"

    for field, allowed in (("about", ABOUT_VALUES), ("layer", LAYER_VALUES),
                           ("type", TYPE_VALUES)):
        v = c.get(field, "self" if field == "about" else None)
        if v not in allowed:
            return f"{field} 取值 {v!r} 不合法"

    type_ = c["type"]
    # 先校验类型，再做标准化。标准化会调用字符串的方法，value=123 这类值
    # 会在那里抛异常，而异常会让整包回滚，连同一包里合法的候选也写不进去
    # （④审查时复现）。单条数据错误只应该拒收这一条。
    for field in ("value", "movie_title", "evidence"):
        v = c.get(field)
        if v is not None and not isinstance(v, str):
            return f"{field} 必须是文本，收到 {v!r}"
    year = c.get("movie_year")
    if year is not None and (isinstance(year, bool) or not isinstance(year, int)
                             or not 1870 <= year <= 2100):
        return f"movie_year 必须是 1870 到 2100 之间的整数，收到 {year!r}"
    if type_ == "movie":
        if not c.get("movie_title") or not c["movie_title"].strip():
            return "type=movie 时 movie_title 必填"
    elif not normalize_value(c.get("value") or "", type_):
        return "value 为空"

    if type_ == "genre":
        g = normalize_value(c.get("value") or "", "genre")
        bad = [p for p in g.split("|") if p not in GENRE_VALUES]
        if bad:
            return f"genre 取值 {bad[0]} 不在类型表中"

    # forget 只需要定位到那条记忆，不检查态度类字段，也不看 layer（R1 忘掉时不分层）
    if intent == "forget":
        return None

    # 具体电影必须是事件记忆（06、07 第四部分）。“看过/喜欢过某部片”是已经发生的事实，
    # 记成 long 会被 R8 衰减掉，记成 short 会在会话结束时过期。
    # 这里选择拒收而不是悄悄改成 event：拒收原因会出现在返回值里，
    # ③一眼能看到问题去改提示词；静默纠正的话，这类错误永远发现不了。
    if type_ == "movie" and c["layer"] != "event":
        return f"type=movie 时 layer 应为 event（收到 {c['layer']!r}）：具体电影是事件记忆，不衰减"

    if c.get("seen", "unknown") not in SEEN_VALUES:
        return f"seen 取值 {c.get('seen')!r} 不合法"
    if c.get("sentiment") not in SENTIMENT_VALUES:
        return f"sentiment 取值 {c.get('sentiment')!r} 不合法"
    # strength 缺失不拒收，由 store 按 medium 兜底（见 strength_or_default）。
    # 只有给了但取值不对（比如 "very"）才拒收：那说明③的输出格式有问题，要让她看到。
    if c.get("strength") is not None and c["strength"] not in STRENGTH_VALUES:
        return f"strength 取值 {c.get('strength')!r} 不合法"

    # certainty 在 07 里是选填。没给就不过滤（宁可多收，不因为③漏了字段就丢信息）。
    cert = c.get("certainty")
    if cert is not None:
        if not isinstance(cert, (int, float)) or not 0 <= cert <= 1:
            return f"certainty 取值 {cert!r} 不合法，应为 0 到 1 的小数"
        if cert < cfg.certainty_threshold:
            return f"certainty {cert} 低于阈值 {cfg.certainty_threshold}"
    return None


# ================================================================ R2 初始置信度
DEFAULT_STRENGTH = "medium"


def strength_or_default(c: dict) -> tuple:
    """取候选的 strength；缺失时按 medium 处理。返回 (strength, 是否缺失)。

    为什么缺失时兜底，而不是像电影 layer 填错那样拒收：看错误的代价。
    - strength 缺失只影响初始置信度（差 0.2 左右），用户之后再提一次，强化规则会修正；
      拒收的话整条记忆就丢了，比如“我想看 Dune”这条，丢了推荐就会漏掉它。
    - 电影 layer 填错的后果会一直留着（被衰减掉或过期），所以要拦住。
    代价小的错误宁可放行并提示，代价大的错误要拦住。
    缺失会写进返回的变化原因里，③能看到，也能统计漏了多少。
    """
    s = c.get("strength")
    return (DEFAULT_STRENGTH, True) if s is None else (s, False)


def initial_confidence(strength: str, cfg: MemoryConfig = DEFAULT_CONFIG) -> float:
    """用词强度 → 初始置信度：weak 0.4 / medium 0.6 / strong 0.8。"""
    return cfg.initial_confidence[strength]


# ================================================================ R2/R3/R4 态度
def sentiment_action(existing: Optional[str], new: str) -> str:
    """决定态度这一维怎么处理（09 第二部分第 3 步）。

    - 库里没有同一条 → "add"（R2 新增）
    - 态度相同       → "reinforce"（R3 强化）
    - 态度不同       → "change"（R4 态度改变：反转、want 变成看过后的评价，都走这里）
    """
    if existing is None:
        return "add"
    if existing == new:
        return "reinforce"
    return "change"


def reinforce(conf: float, cfg: MemoryConfig = DEFAULT_CONFIG) -> float:
    """R3 强化：conf ← conf + (1 − conf) × α。

    增幅递减，永远不会超过 1。0.6 → 0.72 → 0.804 → 0.8628 → 0.904。
    不用“每次加固定值”，是因为固定值很快会顶到 1，再强化就没有信息了。
    """
    return conf + (1 - conf) * cfg.reinforce_alpha


# ================================================================ R5 seen
_SEEN_ORDER = {"unknown": 0, "no": 1, "yes": 2}


def next_seen(old: str, new: str) -> str:
    """R5：seen 只进不退。unknown → no → yes。

    unknown 不是和 no、yes 并列的状态，它表示“还没有这个信息”。
    往前是获得信息，往回是丢失信息，所以只接受往前走。
    用户说错了要退回，走 R1（删除）或前端手动修改，不走这里。
    """
    return new if _SEEN_ORDER[new] > _SEEN_ORDER[old] else old


# ================================================================ R6 升级
def should_promote(distinct_sessions: int, cfg: MemoryConfig = DEFAULT_CONFIG) -> bool:
    """R6：同一内容作为短期需求，在几次不同会话中出现过（含本次）。"""
    return distinct_sessions >= cfg.promote_after_sessions


# ================================================================ R8 衰减
def should_decay(layer: str, used_this_session: bool,
                 cfg: MemoryConfig = DEFAULT_CONFIG) -> bool:
    """R8：只有“本次没用到的长期记忆”才衰减。

    事件记忆不衰减（看过某部电影是事实，不会变淡）；
    短期记忆在 R7 已经过期；本次用到了的说明它还有用。
    about ≠ self 的记忆同样衰减，不开特例（09 已定）。
    """
    return cfg.decay_enabled and layer == "long" and not used_this_session


def decay(conf: float, cfg: MemoryConfig = DEFAULT_CONFIG) -> float:
    """R8：conf ← conf × γ。"""
    return conf * cfg.decay_gamma


# ================================================================ R9 遗忘
def should_forget(conf: float, cfg: MemoryConfig = DEFAULT_CONFIG) -> bool:
    """R9：遗忘开关打开，且置信度低于阈值。默认开关是关的。"""
    return cfg.forget_enabled and conf < cfg.forget_threshold


# ================================================================ 检索打分
def recency(sessions_since_used: Optional[int]) -> float:
    """新近度 = 1 ÷ (1 + 隔了几次会话)。

    用会话数，不用天数：ReDial 里没有绝对时间戳。
    本次会话刚用过 → 1.0；1 次之前 → 0.5；3 次之前 → 0.25；9 次之前 → 0.1。
    从没被用过时，调用方传“自创建以来隔了几次会话”。
    """
    n = max(0, sessions_since_used or 0)
    return 1 / (1 + n)


def _norm_list(values, type_: str) -> set:
    return {normalize_value(v, type_) for v in (values or []) if v}


def relevance(memory: dict, request: Optional[dict]) -> int:
    """相关性：记忆和本轮需求字面对得上就是 1，否则 0（09 第四部分，第一版）。

    已知局限：只认字面。“女朋友喜欢 Adam Sandler”和“想看喜剧”其实相关，
    但 request.people 里没写他，这里算 0。要靠电影库的类型反查，第一版不做。
    """
    if not request:
        return 0
    # for_whom 没给就当作只为自己找（08 第五部分）
    for_whom = set(request.get("for_whom") or ["self"])
    if memory.get("about", "self") not in for_whom:
        return 0

    t, v = memory.get("type"), memory.get("value", "")
    if t == "genre":
        mine = set(v.split("|"))
        wanted = set()
        for g in _norm_list(request.get("genres"), "genre") | \
                 _norm_list(request.get("exclude_genres"), "genre"):
            wanted |= set(g.split("|"))
        return int(bool(mine & wanted))
    if t == "style":
        return int(v in _norm_list(request.get("styles"), "style"))
    if t in ("actor", "director"):
        return int(v in _norm_list(request.get("people"), t))
    if t == "movie":
        titles = {normalize_title(x) for x in (request.get("similar_to") or [])}
        return int(normalize_title(memory.get("movie_title") or v) in titles)
    if t == "context":
        return int(v in _norm_list(request.get("context"), "context"))
    if t == "constraint":
        # constraint 的 value 格式还没定，先按“本轮有约束条件就算相关”处理
        return int(bool(request.get("constraints")))
    return 0  # trait 没有对应的需求字段


def score(rel: float, conf: float, rec: float,
          cfg: MemoryConfig = DEFAULT_CONFIG) -> float:
    """score = 0.5 × 相关性 + 0.3 × 置信度 + 0.2 × 新近度（权重是初值）。"""
    return cfg.w_relevance * rel + cfg.w_confidence * conf + cfg.w_recency * rec


def is_priority(memory: dict, rel: int, current_session_id: Optional[int]) -> bool:
    """是否进第一层（优先入选）。

    1. 本次会话的短期记忆：用户刚说的话，比几个月前说的重要得多。
    2. 和本轮需求相关的负面偏好：漏掉“讨厌恐怖片”推出一部恐怖片，
       比少推一部喜欢的片糟糕得多，错误代价不对称。
    current_request 为空时 rel 全是 0，第 2 类自然不存在（09 已定）。
    """
    if memory.get("layer") == "short" and memory.get("session_id") == current_session_id:
        return True
    return memory.get("sentiment") == "dislike" and rel == 1


def select_top_k(scored: list, k: int) -> list:
    """按“先第一层、再第二层；每层内部按分数从高到低”排序，取前 k 条。

    scored 里每项是 {"priority": bool, "score": float, ...}。
    k 是严格上限（已和④确认），第一层本身超过 k 时也照样截断。
    """
    ordered = sorted(scored, key=lambda x: (not x["priority"], -x["score"]))
    return ordered[:k]
