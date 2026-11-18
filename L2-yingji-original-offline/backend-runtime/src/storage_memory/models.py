"""数据的形状：记忆对象、日志条目，以及和数据库行、JSON 字典之间的转换。

只管“长什么样”和“怎么转”，不含任何判断和计算。

为什么要有这一层：08 规定了返回给④和前端的字段、类型和时间格式
（movie_id 必须是整数或 null，时间必须是 2026-10-15T08:30:00Z）。
如果每个接口各自拼字典，迟早有一个漏字段或格式不一致，而④那边会直接报错。
集中在这里转换，格式只有一处可能出错。
"""

import json
from dataclasses import dataclass, asdict
from typing import Any, Optional

# ---------------------------------------------------------------- 取值表
# 和 schema.sql 的 CHECK 约束、06/07 文档保持一致。
# 放在这里是为了让 Python 层能在写库前就拦住非法值，给出看得懂的错误，
# 而不是等数据库抛一句 "CHECK constraint failed"。
ABOUT_VALUES = ("self", "partner", "child", "friend", "family", "other")
LAYER_VALUES = ("short", "long", "event")
TYPE_VALUES = ("genre", "style", "actor", "director", "movie",
               "context", "constraint", "trait")
SEEN_VALUES = ("yes", "no", "unknown")
SENTIMENT_VALUES = ("like", "dislike", "want", "neutral")
STATUS_VALUES = ("active", "expired", "forgotten", "deleted")
OP_VALUES = ("add", "reinforce", "update", "promote",
             "decay", "expire", "forget", "delete")
ROLE_VALUES = ("user", "assistant")
# ③给的用词强度（07 第三部分），用来换算初始置信度
STRENGTH_VALUES = ("weak", "medium", "strong")


@dataclass
class Memory:
    """一条记忆。字段顺序和 06 第三部分的五组对应。"""
    # 身份
    memory_id: Optional[int] = None      # 新建时还没有，写库后才有
    user_id: int = 0
    about: str = "self"
    # 内容
    layer: str = "short"
    type: str = "genre"
    value: str = ""
    movie_id: Optional[int] = None
    movie_title: Optional[str] = None
    movie_year: Optional[int] = None
    seen: str = "unknown"
    sentiment: str = "like"
    # 强度与状态
    confidence: float = 0.0
    status: str = "active"
    # 溯源
    source_text: Optional[str] = None
    session_id: Optional[int] = None
    # 时间
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    last_used_at: Optional[str] = None

    @classmethod
    def from_row(cls, row) -> "Memory":
        """数据库的一行 → Memory 对象。"""
        return cls(**{k: row[k] for k in row.keys() if k in cls.__annotations__})

    def to_dict(self) -> dict:
        """Memory 对象 → 给④和前端的字典（08 第二部分的格式）。

        注意：字段一个不少，缺的用 null，不要因为“非电影记忆没有 movie_id”
        就把这个键去掉。固定字段集合，调用方才能放心地直接取值。
        """
        return asdict(self)


@dataclass
class Log:
    """一条变化记录。

    库里 before/after 存的是**整条记忆的快照**（便于审计），
    接口返回时由 store 层算出差异再给前端（08 第七部分）。
    """
    log_id: Optional[int] = None
    memory_id: int = 0
    session_id: Optional[int] = None
    op: str = "add"
    before: Optional[dict] = None
    after: Optional[dict] = None
    reason: Optional[str] = None
    created_at: Optional[str] = None

    @classmethod
    def from_row(cls, row) -> "Log":
        return cls(
            log_id=row["log_id"],
            memory_id=row["memory_id"],
            session_id=row["session_id"],
            op=row["op"],
            before=_loads(row["before_json"]),
            after=_loads(row["after_json"]),
            reason=row["reason"],
            created_at=row["created_at"],
        )

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Message:
    """一条聊天消息（08 第四（补）部分）。"""
    message_id: Optional[int] = None
    session_id: int = 0
    turn_id: int = 0
    role: str = "user"
    text: str = ""
    meta: Optional[dict] = None   # 结构由④定，存储模块只原样存取，不解析
    created_at: Optional[str] = None

    @classmethod
    def from_row(cls, row) -> "Message":
        return cls(
            message_id=row["message_id"],
            session_id=row["session_id"],
            turn_id=row["turn_id"],
            role=row["role"],
            text=row["text"],
            meta=_loads(row["meta"]),
            created_at=row["created_at"],
        )

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------- JSON 工具
def _loads(text: Optional[str]) -> Optional[Any]:
    """数据库里的 JSON 文本 → Python 对象。空值返回 None，不抛异常。"""
    if text is None or text == "":
        return None
    return json.loads(text)


def dumps(obj: Optional[Any]) -> Optional[str]:
    """Python 对象 → 存进数据库的 JSON 文本。

    ensure_ascii=False：中文直接存中文，不要存成 \\u4e2d\\u6587。
    不然打开数据库看日志时完全读不懂。
    """
    if obj is None:
        return None
    return json.dumps(obj, ensure_ascii=False)


# ---------------------------------------------------------------- 差异
# 哪些字段的变化值得展示给前端。memory_id 这类不会变的不用比。
DIFF_FIELDS = ("layer", "type", "value", "movie_id", "movie_title", "movie_year",
               "seen", "sentiment", "confidence", "status", "about")


def diff(before: Optional[dict], after: Optional[dict]) -> tuple:
    """比较两个快照，只返回变化了的字段（08 第七部分）。

    新增时 before 为 None，此时返回 (None, 关键字段)，前端照样能显示。

    为什么库里存全量快照、返回时才算差异：
    - 存全量：以后想看“那一刻这条记忆完整是什么样”，随时能还原，审计需要。
    - 返回差异：前端要的是“这次变了什么”，给它全量它还得自己比，容易比错。
    两个需求不一样，所以分开满足，而不是二选一。
    """
    if before is None:
        key = {k: after[k] for k in ("value", "sentiment", "confidence")
               if after and k in after}
        return None, key
    if after is None:
        return before, None
    b, a = {}, {}
    for f in DIFF_FIELDS:
        if f in before and f in after and before[f] != after[f]:
            b[f] = before[f]
            a[f] = after[f]
    return b, a
