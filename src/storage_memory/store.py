"""存储与记忆模块的对外接口（08《接口说明》）。

这一层只做调度：从库里读出来 → 交给 identity / rules 算 → 写回库 + 写日志
→ 用 models 转成 08 规定的格式返回。它自己不做规则计算。

用法（④的 Storage Adapter 这样接）：
    from storage_memory.db import open_db
    from storage_memory.store import MemoryStore

    store = MemoryStore(open_db("memory.db"))
    sid = store.start_session(user_id=7)
    ...
    store.end_session(7, sid)

为什么做成一个类，而不是一堆函数：每个接口都要用到同一个数据库连接、同一份配置、
同一个取时间的函数。放在对象里，08 的函数签名就能保持原样（不用每个都多一个 conn 参数），
测试时也能换掉配置和时钟。
"""

from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

import json

from . import rules
from .config import MemoryConfig, DEFAULT_CONFIG
from .db import transaction, utc_now
from .identity import normalize_value, normalize_title, extract_year_from_title, find_active_sql
from .models import (Memory, Log, Message, dumps, diff, STATUS_VALUES, LAYER_VALUES,
                     ABOUT_VALUES, SEEN_VALUES, SENTIMENT_VALUES, OP_VALUES, ROLE_VALUES)


class MemoryStoreError(Exception):
    """存储模块抛出的错误，带错误码（08 第七部分第一节的错误码表）。

    08 里写的名字是 MemoryError，但 Python 自带一个同名的内置异常（内存不足），
    重名会让 except MemoryError 意外接住内存错误，所以改名为 MemoryStoreError。
    错误码不变，HTTP 层照样按 code 转状态码。
    """

    def __init__(self, code: str, message: str):
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message


def _parse(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _fmt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class MemoryStore:
    def __init__(self, conn, config: MemoryConfig = DEFAULT_CONFIG,
                 clock: Callable[[], str] = utc_now,
                 movie_matcher: Optional[Callable[[str, Optional[int]], Optional[int]]] = None):
        self.conn = conn
        self.cfg = config
        # 取时间统一走这里。测试时传一个假时钟，就能模拟“30 分钟以后”。
        self.clock = clock
        # 片名 → movie_id 的匹配函数，由电影库那边提供（08 约定 5）。
        # 签名：matcher(片名原文, 年份或 None) → movie_id 或 None。
        # 第一版没有就传 None，movie_id 一律留空，靠标准化片名区分。
        # 留这个口子，是为了以后电影库就绪时只改一行构造代码，不改写入逻辑。
        self.movie_matcher = movie_matcher

    # ============================================================ 内部工具
    def _get_session(self, session_id: int):
        row = self.conn.execute(
            "SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
        if row is None:
            raise MemoryStoreError("session_not_found", f"会话 {session_id} 不存在")
        return row

    def _snapshot(self, memory_id: int) -> dict:
        """这条记忆此刻的完整样子，用于写日志的 before / after。"""
        row = self.conn.execute(
            "SELECT * FROM memories WHERE memory_id = ?", (memory_id,)).fetchone()
        return Memory.from_row(row).to_dict()

    def _log(self, memory_id: int, session_id: Optional[int], op: str,
             before: Optional[dict], after: Optional[dict], reason: str) -> dict:
        """写一条日志（库里存全量快照），返回给调用方的变化（只含差异）。"""
        now = self.clock()
        self.conn.execute(
            "INSERT INTO memory_log(memory_id, session_id, op, before_json, after_json,"
            " reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (memory_id, session_id, op, dumps(before), dumps(after), reason, now))
        b, a = diff(before, after)
        return {"memory_id": memory_id, "op": op, "reason": reason,
                "before": b, "after": a}

    def _update_memory(self, memory_id: int, session_id: Optional[int], op: str,
                       reason: str, **fields) -> dict:
        """改一条记忆的若干字段，并写日志。所有“改记忆”都走这一个入口，
        这样不会出现“改了记忆却忘了写日志”的情况。"""
        before = self._snapshot(memory_id)
        fields["updated_at"] = self.clock()
        cols = ", ".join(f"{k} = ?" for k in fields)
        self.conn.execute(f"UPDATE memories SET {cols} WHERE memory_id = ?",
                          (*fields.values(), memory_id))
        return self._log(memory_id, session_id, op, before,
                         self._snapshot(memory_id), reason)

    def _touch_session(self, session_id: int) -> None:
        """更新会话的最后活动时间。写入候选、写入消息时调用。"""
        self.conn.execute("UPDATE sessions SET last_active_at = ? WHERE session_id = ?",
                          (self.clock(), session_id))

    # ============================================================ 会话
    def start_session(self, user_id: int) -> int:
        """开始一次会话，返回 session_id（08 第三部分）。

        - 用户不存在时自动创建（08 第十部分第 3 条）。
        - 顺带结束这个用户**超时没结束**的旧会话：超过 session_timeout_minutes
          没有活动的，补一次 end_session，结束时间记为它的最后活动时间。
          这样不需要后台定时器——记忆是按用户存的，只有这个用户回来时才需要整理，
          延迟到这时做，结果是一样的。
        """
        with transaction(self.conn):
            self.conn.execute("INSERT OR IGNORE INTO users(user_id, created_at) VALUES (?, ?)",
                              (user_id, self.clock()))
            cutoff = _fmt(_parse(self.clock())
                          - timedelta(minutes=self.cfg.session_timeout_minutes))
            stale = self.conn.execute(
                "SELECT session_id, last_active_at FROM sessions"
                " WHERE user_id = ? AND ended_at IS NULL AND last_active_at < ?",
                (user_id, cutoff)).fetchall()
            for s in stale:
                self._end_session_locked(s["session_id"], ended_at=s["last_active_at"])

            now = self.clock()
            cur = self.conn.execute(
                "INSERT INTO sessions(user_id, started_at, last_active_at) VALUES (?, ?, ?)",
                (user_id, now, now))
            return cur.lastrowid

    def end_session(self, user_id: int, session_id: int) -> list:
        """结束会话，做会话结束时的记忆整理，返回这一步产生的变化（08 第三部分）。

        幂等：已经结束过的会话再调用，直接返回空列表，不报错、不重复整理。
        因为“结束对话”按钮、“新建对话”、超时补结束可能先后触发多次。
        会话不存在、或不属于这个 user_id，报 session_not_found（④要求，2026-10-22）。
        归属检查和整理在同一个事务里，中间不会被别的请求插进来。
        """
        with transaction(self.conn):
            self._own_session(user_id, session_id)
            return self._end_session_locked(session_id, ended_at=None)

    def _end_session_locked(self, session_id: int, ended_at: Optional[str]) -> list:
        """end_session 的实际工作，调用方负责事务。

        顺序（09 第三部分）：R7 短期过期 → R8 长期衰减 → R9 遗忘 → 记录结束时间。
        每一步都只处理 status = active 的记忆：
        已经过期、遗忘、删除的不碰，避免重复执行，也不覆盖用户手动删除的结果。
        """
        sess = self._get_session(session_id)
        if sess["ended_at"] is not None:
            return []
        user_id, started = sess["user_id"], sess["started_at"]
        changes = []

        # ---- R7 本次会话的短期记忆过期
        for r in self.conn.execute(
                "SELECT memory_id FROM memories WHERE session_id = ? AND layer = 'short'"
                " AND status = 'active'", (session_id,)).fetchall():
            changes.append(self._update_memory(
                r["memory_id"], session_id, "expire", "会话结束，短期记忆过期",
                status="expired"))

        # ---- R8 本次没用到的长期记忆衰减；R9 低于阈值的遗忘
        # “本次用到”的判断：本次会话里被 mark_used 过（last_used_at 不早于会话开始），
        # 或者本次会话里被提到、因而被新增/强化/修改过（updated_at 不早于会话开始）。
        # 后一条是 09 没写明的补充：否则用户刚说“我喜欢科幻”，会话一结束这条就先被衰减一次。
        rows = self.conn.execute(
            "SELECT memory_id, layer, confidence, last_used_at, updated_at FROM memories"
            " WHERE user_id = ? AND layer = 'long' AND status = 'active'",
            (user_id,)).fetchall()
        for r in rows:
            used = ((r["last_used_at"] is not None and r["last_used_at"] >= started)
                    or r["updated_at"] >= started)
            if not rules.should_decay(r["layer"], used, self.cfg):
                continue
            new_conf = rules.decay(r["confidence"], self.cfg)
            changes.append(self._update_memory(
                r["memory_id"], session_id, "decay",
                f"本次会话没有用到，置信度乘以 {self.cfg.decay_gamma}",
                confidence=new_conf))
            if rules.should_forget(new_conf, self.cfg):
                changes.append(self._update_memory(
                    r["memory_id"], session_id, "forget",
                    f"置信度低于遗忘阈值 {self.cfg.forget_threshold}",
                    status="forgotten"))

        self.conn.execute("UPDATE sessions SET ended_at = ? WHERE session_id = ?",
                          (ended_at or self.clock(), session_id))
        return changes

    # ============================================================ 写入
    def apply_candidates(self, user_id: int, session_id: int, turn_id: int,
                         payload: dict) -> dict:
        """把③抽取出的候选记忆写入记忆库（08 第四部分，规则见 09 第二部分）。

        返回 {"duplicate": bool, "changes": [...]}。

        整个调用在一个事务里：中途出现数据库错误，本次所有修改全部撤回；
        单条候选不合格只拒收这一条（op = rejected），其他照常处理。
        前者是系统错误，后者是数据错误，处理方式不同。
        """
        if not isinstance(turn_id, int) or isinstance(turn_id, bool) or turn_id < 1:
            raise MemoryStoreError("invalid_value", f"turn_id 必须是正整数，收到 {turn_id!r}")
        self._check_payload(payload)

        with transaction(self.conn):
            sess = self._get_session(session_id)
            if sess["user_id"] != user_id:
                # 不说“这个会话属于别人”，按不存在处理，避免泄露别人的会话
                raise MemoryStoreError("session_not_found", f"会话 {session_id} 不存在")
            if sess["ended_at"] is not None:
                raise MemoryStoreError(
                    "session_ended", f"会话 {session_id} 已经结束，不能再写入")

            # ---- 重复请求（08 第四部分“重复请求”）
            source = payload["source_text"]
            done = self.conn.execute(
                "SELECT source_text, result FROM processed_turns"
                " WHERE session_id = ? AND turn_id = ?", (session_id, turn_id)).fetchone()
            if done is not None:
                if (done["source_text"] or "") != source:
                    raise MemoryStoreError(
                        "turn_conflict",
                        f"会话 {session_id} 的第 {turn_id} 轮已经对应另一句用户原话，编号冲突")
                result = json.loads(done["result"])
                result["duplicate"] = True
                return result

            # ---- 正常处理
            changes = []
            if payload["status"] == "ok":
                for i, c in enumerate(payload["candidates"]):
                    changes.extend(self._apply_one(user_id, session_id, i, c, source))

            result = {"duplicate": False, "changes": changes}
            self.conn.execute(
                "INSERT INTO processed_turns(session_id, turn_id, source_text, result,"
                " created_at) VALUES (?, ?, ?, ?, ?)",
                (session_id, turn_id, source, dumps(result), self.clock()))
            self._touch_session(session_id)
            return result

    @staticmethod
    def _check_payload(payload) -> None:
        """整包格式不对就整包拒绝，什么都不写（08 第四部分“出错”）。"""
        if not isinstance(payload, dict):
            raise MemoryStoreError("invalid_value", "payload 必须是对象")
        if payload.get("status") not in ("ok", "empty", "error"):
            raise MemoryStoreError("invalid_value",
                                   f"status 取值 {payload.get('status')!r} 不合法")
        if not isinstance(payload.get("candidates"), list):
            raise MemoryStoreError("invalid_value", "缺少 candidates 列表")
        # source_text 是 07 协议的必填项。它不只是存档用：同一个 turn_id 再来一次时，
        # 靠它区分“超时重试”（原话相同）和“编号冲突”（原话不同）。
        # 缺了就当成空字符串的话，两条不同的消息都会是空，冲突会被当成重试悄悄放过
        # （④审查时复现）。current_request 不在这里检查，它允许缺失或为 null。
        src = payload.get("source_text")
        if not isinstance(src, str) or not src.strip():
            raise MemoryStoreError("invalid_value", "source_text 必填，且必须是非空文本")

    def _apply_one(self, user_id, session_id, index, c, source) -> list:
        """处理一条候选，返回它产生的变化（可能是 0 条、1 条或多条）。"""
        # ---- R0 过滤
        reason = rules.check_candidate(c, self.cfg)
        if reason:
            return [{"memory_id": None, "op": "rejected", "reason": reason,
                     "before": None, "after": None, "candidate_index": index}]

        about = c.get("about", "self")
        layer, type_ = c["layer"], c["type"]
        title = c.get("movie_title")
        if type_ == "movie":
            value = normalize_title(title)
            year = c.get("movie_year") or extract_year_from_title(title)
            movie_id = self.movie_matcher(title, year) if self.movie_matcher else None
        else:
            value = normalize_value(c["value"], type_)
            year, movie_id = None, None

        # ---- R1 用户要求忘掉
        if c.get("intent") == "forget":
            return self._forget(user_id, session_id, about, type_, value, movie_id, year)

        # ---- 找“同一条”
        if type_ == "movie" and movie_id is None:
            row = self._find_unmatched_movie(user_id, about, layer, value, year)
        else:
            where, params = find_active_sql(user_id, about, layer, type_, value, movie_id)
            row = self.conn.execute(f"SELECT * FROM memories WHERE {where}", params).fetchone()
        action = rules.sentiment_action(row["sentiment"] if row else None, c["sentiment"])
        new_seen = c.get("seen", "unknown")
        strength, missing = rules.strength_or_default(c)
        note = f"（strength 缺失，按 {strength} 处理）" if missing else ""

        if action == "add":
            changes = [self._insert_memory(
                user_id=user_id, about=about, layer=layer, type=type_, value=value,
                movie_id=movie_id, movie_title=title, movie_year=year,
                seen=new_seen, sentiment=c["sentiment"],
                confidence=rules.initial_confidence(strength, self.cfg),
                source_text=source, session_id=session_id, reason="新记忆" + note)]
            if layer == "short":
                changes.extend(self._maybe_promote(changes[0]["memory_id"], user_id,
                                                   session_id, about, type_, value,
                                                   c["sentiment"]))
            return changes

        seen = rules.next_seen(row["seen"], new_seen)
        extra = {}
        if year and not row["movie_year"]:
            extra["movie_year"] = year
        if seen != row["seen"]:
            extra["seen"] = seen

        if action == "reinforce":
            reason = "同一偏好再次出现"
            if "seen" in extra:
                reason += f"；看过状态更新为 {seen}"
            return [self._update_memory(
                row["memory_id"], session_id, "reinforce", reason,
                confidence=rules.reinforce(row["confidence"], self.cfg), **extra)]

        # action == "change"：R4 态度改变，置信度重置（证据不能跨方向转移）
        old, new = row["sentiment"], c["sentiment"]
        if {old, new} == {"like", "dislike"}:
            reason = f"偏好反转：{old} → {new}"
        else:
            reason = f"态度改变：{old} → {new}"
        return [self._update_memory(
            row["memory_id"], session_id, "update", reason + note,
            sentiment=new, confidence=rules.initial_confidence(strength, self.cfg),
            source_text=source, **extra)]

    def _find_unmatched_movie(self, user_id, about, layer, title_norm, year):
        """没匹配到电影编号时，按“片名 + 年份”找同一部电影。

        用户经常只说片名不说年份，所以“说了年份”和“没说年份”要能对上：
        - 这次说了年份：先找片名和年份都一样的；没有的话，找同名但当时没说年份的
          那条，认为是同一部，写入时把年份补上。
        - 这次没说年份：同名的只有一条，就是它；有好几条（比如 Dune 1984 和
          Dune 2021 都记过），说明分不清是哪部，就找同样没说年份的那条，
          还没有就新建一条，不强行合并到任何一部上。
        宁可偶尔多出一条，也不把两部不同的电影合并成一条。
        """
        base = ("SELECT * FROM memories WHERE user_id = ? AND about = ? AND layer = ?"
                " AND type = 'movie' AND movie_id IS NULL AND value = ? AND status = 'active'")
        args = (user_id, about, layer, title_norm)
        if year:
            row = self.conn.execute(base + " AND movie_year = ?", (*args, year)).fetchone()
            if row is None:
                row = self.conn.execute(base + " AND movie_year IS NULL", args).fetchone()
            return row
        rows = self.conn.execute(base, args).fetchall()
        if len(rows) == 1:
            return rows[0]
        return next((r for r in rows if r["movie_year"] is None), None)

    def _insert_memory(self, reason: str = "新记忆", **fields) -> dict:
        """R2 新增一条记忆并写 add 日志。"""
        now = self.clock()
        fields.update(status="active", created_at=now, updated_at=now)
        cols = ", ".join(fields)
        qs = ", ".join("?" * len(fields))
        cur = self.conn.execute(f"INSERT INTO memories({cols}) VALUES ({qs})",
                                tuple(fields.values()))
        mid = cur.lastrowid
        return self._log(mid, fields["session_id"], "add", None,
                         self._snapshot(mid), reason)

    def _forget(self, user_id, session_id, about, type_, value, movie_id, year=None) -> list:
        """R1：用户说“别再记了”，把这项内容的有效记忆软删除。

        不看 layer：用户说“别再记我喜欢恐怖片”，意思是哪一层都别记，
        而③给的 layer 不一定和库里那条一致。找不到就什么都不做，不报错。
        """
        if type_ == "movie" and movie_id is not None:
            cond, params = "type = 'movie' AND movie_id = ?", (movie_id,)
        elif type_ == "movie" and year:
            cond, params = ("type = 'movie' AND movie_id IS NULL AND value = ? AND movie_year = ?",
                            (value, year))
        elif type_ == "movie":
            # 没说年份：同名的都删，用户说“别记 Dune 了”就是这部片名都别记
            cond, params = "type = 'movie' AND movie_id IS NULL AND value = ?", (value,)
        else:
            cond, params = "type = ? AND value = ?", (type_, value)
        rows = self.conn.execute(
            f"SELECT memory_id FROM memories WHERE user_id = ? AND about = ?"
            f" AND status = 'active' AND {cond}", (user_id, about, *params)).fetchall()
        return [self._update_memory(r["memory_id"], session_id, "delete",
                                    "用户要求忘掉", status="deleted") for r in rows]

    def _maybe_promote(self, memory_id, user_id, session_id, about, type_, value,
                       sentiment) -> list:
        """R6：同一短期需求在足够多次不同会话中出现过，就升级为长期。

        统计范围包括已经过期的短期记录（它们只是会话结束被清掉，记录还在）。
        要求态度相同：“今晚想看喜剧”和“今晚不想看喜剧”不算同一个需求。
        如果库里已有同样内容的有效长期记忆，不升级这条短期记忆，改为强化那条长期的。
        """
        prior = self.conn.execute(
            "SELECT COUNT(DISTINCT session_id) FROM memories"
            " WHERE user_id = ? AND about = ? AND layer = 'short' AND type = ?"
            " AND value = ? AND sentiment = ? AND session_id != ?",
            (user_id, about, type_, value, sentiment, session_id)).fetchone()[0]
        if not rules.should_promote(prior + 1, self.cfg):
            return []

        where, params = find_active_sql(user_id, about, "long", type_, value)
        long_row = self.conn.execute(
            f"SELECT * FROM memories WHERE {where}", params).fetchone()
        if long_row is not None:
            if long_row["sentiment"] != sentiment:
                return []   # 长期记忆态度不同，交给以后的长期表述去改，这里不动
            return [self._update_memory(
                long_row["memory_id"], session_id, "reinforce",
                f"短期需求在 {prior + 1} 次会话中出现，强化已有的长期记忆",
                confidence=rules.reinforce(long_row["confidence"], self.cfg))]
        return [self._update_memory(
            memory_id, session_id, "promote",
            f"短期需求在 {prior + 1} 次不同会话中出现，升级为长期", layer="long")]

    # ============================================================ 检索（只读）
    # 检索类接口一律只读，不会顺带更新 last_used_at（08 约定 2）。
    # “查到但没用上”的记忆如果也算用过，衰减规则就失效了。
    # 只有 mark_used 会更新它。读和写分成两个接口，叫“命令与查询分离”。

    def _check_user(self, user_id: int) -> None:
        if self.conn.execute("SELECT 1 FROM users WHERE user_id = ?",
                             (user_id,)).fetchone() is None:
            raise MemoryStoreError("user_not_found", f"用户 {user_id} 不存在")

    def _usable_rows(self, user_id: int, session_id: int) -> list:
        """检索的范围：有效的长期记忆和事件记忆，加上本次会话的短期记忆。

        别的会话留下的短期记忆不算：它们属于那次对话的临时需求。
        """
        self._check_user(user_id)
        sess = self._get_session(session_id)
        if sess["user_id"] != user_id:
            raise MemoryStoreError("session_not_found", f"会话 {session_id} 不存在")
        return self.conn.execute(
            "SELECT * FROM memories WHERE user_id = ? AND status = 'active'"
            " AND (layer IN ('long', 'event') OR (layer = 'short' AND session_id = ?))"
            " ORDER BY confidence DESC, updated_at DESC, memory_id",
            (user_id, session_id)).fetchall()

    def get_all_memories(self, user_id: int, session_id: int) -> list:
        """All Memory 策略：取出全部可用记忆（08 第五部分）。按置信度从高到低。"""
        return [Memory.from_row(r).to_dict() for r in self._usable_rows(user_id, session_id)]

    def get_relevant_memories(self, user_id: int, session_id: int,
                              current_request: Optional[dict] = None,
                              k: Optional[int] = None) -> list:
        """Selective Memory 策略：取出和本轮需求最相关的 k 条（08 第五部分，09 第四部分）。

        每条在 Memory 格式上多两个字段：score、match_reason。
        """
        # current_request 缺失或 null 视为 {}；不是对象就是协议错误，不静默转换
        if current_request is None:
            current_request = {}
        elif not isinstance(current_request, dict):
            raise MemoryStoreError("invalid_value", "current_request 必须是对象或 null")
        k = self.cfg.default_k if k is None else k
        if not isinstance(k, int) or isinstance(k, bool) or k < 1:
            raise MemoryStoreError("invalid_value", f"k 必须是正整数，收到 {k!r}")

        rows = self._usable_rows(user_id, session_id)
        # 这个用户每次会话的开始时间，用来算“隔了几次会话”（新近度）
        starts = [r[0] for r in self.conn.execute(
            "SELECT started_at FROM sessions WHERE user_id = ?", (user_id,))]

        scored = []
        for r in rows:
            m = Memory.from_row(r).to_dict()
            rel = rules.relevance(m, current_request)
            since = m["last_used_at"] or m["created_at"]
            gap = sum(1 for s in starts if s > since)
            sc = rules.score(rel, m["confidence"], rules.recency(gap), self.cfg)
            pri = rules.is_priority(m, rel, session_id)
            m["score"] = round(sc, 4)
            m["match_reason"] = self._reason(m, rel, session_id)
            scored.append({"priority": pri, "score": sc, "memory": m})

        return [x["memory"] for x in rules.select_top_k(scored, k)]

    _TYPE_LABEL = {"genre": "类型", "style": "风格", "actor": "演员", "director": "导演",
                   "movie": "电影", "context": "情境", "constraint": "约束条件"}

    def _reason(self, m: dict, rel: int, session_id: int) -> str:
        """为什么选中这条，给④和前端看（08 第五部分 match_reason）。"""
        if m["layer"] == "short" and m["session_id"] == session_id:
            return "本次会话的短期需求"
        label = self._TYPE_LABEL.get(m["type"], m["type"])
        shown = m["movie_title"] or m["value"]
        if rel and m["sentiment"] == "dislike":
            return f"相关的负面偏好：{label} {shown}"
        if rel:
            return f"{label}匹配 {shown}"
        return "按置信度和最近使用排序补位"

    def get_seen_movies(self, user_id: int) -> list:
        """用户看过的电影，供④过滤（08 第五部分）。

        每项固定两个字段：movie_id（整数或 null）和 title（始终有值）。
        同一部电影只出现一次（比如自己和女朋友都看过），优先取用户自己那条的片名写法。
        """
        self._check_user(user_id)
        out, seen_keys = [], set()
        for r in self.conn.execute(
                "SELECT movie_id, movie_title, movie_year, value FROM memories"
                " WHERE user_id = ? AND type = 'movie' AND seen = 'yes' AND status = 'active'"
                " ORDER BY (about = 'self') DESC, updated_at DESC, memory_id", (user_id,)):
            key = (("id", r["movie_id"]) if r["movie_id"] is not None
                   else ("title", r["value"], r["movie_year"]))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            out.append({"movie_id": r["movie_id"], "title": r["movie_title"] or r["value"]})
        return out

    # ============================================================ 使用反馈
    def mark_used(self, user_id: int, memory_ids: list) -> None:
        """④告诉存储模块：这几条记忆在本轮推荐里实际用上了（08 第六部分）。

        只更新 last_used_at，不写日志。
        有一个编号不存在或不属于这个用户，就整批报错、一个都不更新：
        这通常说明④传错了，部分成功反而会掩盖问题。
        """
        if not memory_ids:
            return
        with transaction(self.conn):
            ids = list(dict.fromkeys(memory_ids))     # 去重，保持顺序
            qs = ", ".join("?" * len(ids))
            found = {r[0] for r in self.conn.execute(
                f"SELECT memory_id FROM memories WHERE user_id = ? AND memory_id IN ({qs})",
                (user_id, *ids))}
            missing = [i for i in ids if i not in found]
            if missing:
                raise MemoryStoreError(
                    "memory_not_found", f"记忆 {missing} 不存在或不属于用户 {user_id}")
            self.conn.execute(
                f"UPDATE memories SET last_used_at = ? WHERE memory_id IN ({qs})",
                (self.clock(), *ids))

    # ============================================================ 管理与展示（前端）
    # 08 第七部分。这 5 个接口给前端用，都带 user_id：归属校验放在函数内部，
    # 记忆或会话不属于这个用户时，一律按“不存在”报错，不单独报“无权限”，
    # 避免泄露“别人有这条记忆”。注意这只能防误操作，不是安全认证（没有登录）。

    def _own_memory(self, user_id: int, memory_id: int):
        row = self.conn.execute(
            "SELECT * FROM memories WHERE memory_id = ? AND user_id = ?",
            (memory_id, user_id)).fetchone()
        if row is None:
            raise MemoryStoreError("memory_not_found", f"记忆 {memory_id} 不存在")
        return row

    def _own_session(self, user_id: int, session_id: int):
        sess = self._get_session(session_id)
        if sess["user_id"] != user_id:
            raise MemoryStoreError("session_not_found", f"会话 {session_id} 不存在")
        return sess

    @staticmethod
    def _log_out(row) -> dict:
        """库里的一条日志 → 给前端的格式：before / after 只含变化的字段。"""
        log = Log.from_row(row)
        log.before, log.after = diff(log.before, log.after)
        return log.to_dict()

    def list_memories(self, user_id: int, status: str = "active",
                      layer: Optional[str] = None, about: Optional[str] = None) -> list:
        """记忆面板：按条件列出记忆。默认只列有效的。

        排序：置信度从高到低，相同时最近修改的在前（08 提议，待⑤确认）。
        没有符合条件的返回空列表，不是错误。
        """
        self._check_user(user_id)
        if status != "all" and status not in STATUS_VALUES:
            raise MemoryStoreError("invalid_value", f"status 取值 {status!r} 不合法")
        if layer is not None and layer not in LAYER_VALUES:
            raise MemoryStoreError("invalid_value", f"layer 取值 {layer!r} 不合法")
        if about is not None and about not in ABOUT_VALUES:
            raise MemoryStoreError("invalid_value", f"about 取值 {about!r} 不合法")
        q, params = "SELECT * FROM memories WHERE user_id = ?", [user_id]
        for col, val in (("status", None if status == "all" else status),
                         ("layer", layer), ("about", about)):
            if val is not None:
                q += f" AND {col} = ?"
                params.append(val)
        q += " ORDER BY confidence DESC, updated_at DESC, memory_id"
        return [Memory.from_row(r).to_dict() for r in self.conn.execute(q, params)]

    def get_memory_history(self, user_id: int, memory_id: int,
                           ops: Optional[list] = None) -> list:
        """一条记忆从创建到现在的全部变化，按时间从早到晚。

        已删除、已遗忘的记忆也能查。ops 用来只看某几种操作，比如过滤掉 decay
        （每次会话结束没用上的长期记忆都会衰减一次，条目可能很多）。
        """
        self._own_memory(user_id, memory_id)
        q, params = "SELECT * FROM memory_log WHERE memory_id = ?", [memory_id]
        if ops:
            bad = [o for o in ops if o not in OP_VALUES]
            if bad:
                raise MemoryStoreError("invalid_value", f"ops 里有不存在的操作 {bad}")
            q += f" AND op IN ({', '.join('?' * len(ops))})"
            params += list(ops)
        q += " ORDER BY log_id"
        return [self._log_out(r) for r in self.conn.execute(q, params)]

    def get_session_changes(self, user_id: int, session_id: int) -> list:
        """某次会话里发生的全部变化，用于刷新页面后重新展示。

        包含会话中的新增、强化、反转、升级，也包含会话结束时的过期、衰减、遗忘。
        被拒收的候选不在这里：它们没有记忆编号，写不进日志，
        只出现在 apply_candidates 当次的返回值里。
        """
        self._own_session(user_id, session_id)
        return [self._log_out(r) for r in self.conn.execute(
            "SELECT * FROM memory_log WHERE session_id = ? ORDER BY log_id", (session_id,))]

    _EDITABLE = {"sentiment": SENTIMENT_VALUES, "seen": SEEN_VALUES,
                 "layer": LAYER_VALUES, "confidence": None}

    def edit_memory(self, user_id: int, memory_id: int, fields: dict,
                    reason: str = "用户手动修改") -> dict:
        """用户在记忆面板上手动修改一条记忆（08 第七部分第五节）。

        返回 {"memory": 修改后的记忆, "change": 这次的日志条目}。
        手动修改可以让 seen 倒退（比如用户纠正“其实没看过”），这正是 R5 说的
        “需要退回的事由用户明确表达”。
        改了之后值和原来一样，就不写日志，change 为 null。
        """
        if not isinstance(fields, dict) or not fields:
            raise MemoryStoreError("invalid_value", "fields 必须是非空对象")
        for k, v in fields.items():
            if k not in self._EDITABLE:
                raise MemoryStoreError("invalid_field", f"字段 {k!r} 不允许修改")
            allowed = self._EDITABLE[k]
            if allowed is None:      # confidence
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1:
                    raise MemoryStoreError("invalid_value", f"confidence 必须是 0 到 1 的小数，收到 {v!r}")
            elif v not in allowed:
                raise MemoryStoreError("invalid_value", f"{k} 取值 {v!r} 不合法")

        with transaction(self.conn):
            row = self._own_memory(user_id, memory_id)
            if row["status"] != "active":
                raise MemoryStoreError("not_active",
                                       f"记忆 {memory_id} 的状态是 {row['status']}，不能修改")
            if "layer" in fields and row["type"] == "movie" and fields["layer"] != "event":
                raise MemoryStoreError("invalid_value", "具体电影只能是事件记忆（event）")
            changed = {k: v for k, v in fields.items() if row[k] != v}
            if not changed:
                return {"memory": Memory.from_row(row).to_dict(), "change": None}
            if "layer" in changed:
                where, params = find_active_sql(user_id, row["about"], changed["layer"],
                                                row["type"], row["value"], row["movie_id"])
                if self.conn.execute(f"SELECT 1 FROM memories WHERE {where}",
                                     params).fetchone():
                    raise MemoryStoreError(
                        "duplicate_memory",
                        f"改成 {changed['layer']} 后会和已有的一条有效记忆重复，不会自动合并")
            self._update_memory(memory_id, None, "update", reason, **changed)
            return {"memory": self._snapshot(memory_id), "change": self._last_log(memory_id)}

    def delete_memory(self, user_id: int, memory_id: int,
                      reason: str = "用户手动删除") -> dict:
        """用户在记忆面板上删除一条记忆。软删除：状态改为 deleted，数据和历史都还在。

        本来就是 deleted 的，直接返回当前状态，change 为 null，不重复写日志
        （前端重复点击也不会报错）。
        """
        with transaction(self.conn):
            row = self._own_memory(user_id, memory_id)
            if row["status"] == "deleted":
                return {"memory": Memory.from_row(row).to_dict(), "change": None}
            self._update_memory(memory_id, None, "delete", reason, status="deleted")
            return {"memory": self._snapshot(memory_id), "change": self._last_log(memory_id)}

    def _last_log(self, memory_id: int) -> dict:
        row = self.conn.execute(
            "SELECT * FROM memory_log WHERE memory_id = ? ORDER BY log_id DESC LIMIT 1",
            (memory_id,)).fetchone()
        return self._log_out(row)

    # ============================================================ 消息记录
    # 08 第四（补）部分。聊天记录和记忆是两回事：记忆是提炼出的结果，
    # 消息是原始对话，不衰减、不遗忘，删除记忆也不会删除消息。

    def append_message(self, user_id: int, session_id: int, turn_id: int, role: str,
                       text: str, meta: Optional[dict] = None) -> dict:
        """保存一条聊天消息。④在 /chat 里每轮调用：用户消息一次，助手消息一次。

        返回 {"message": ..., "duplicate": bool}。
        同一个 (session_id, turn_id, role) 再写一次：正文相同就返回已有的
        （duplicate=true，meta 以第一次为准）；正文不同说明编号冲突，报 turn_conflict。
        meta 的结构由④定，这里只原样存取，不解析。

        归属检查、会话状态检查和写入在同一个事务里（④要求，2026-10-22）：
        不先单独查一次再写，避免两步之间出现时间窗口。
        会话不存在或不属于这个 user_id → session_not_found；已结束 → session_ended。
        """
        if not isinstance(turn_id, int) or isinstance(turn_id, bool) or turn_id < 1:
            raise MemoryStoreError("invalid_value", f"turn_id 必须是正整数，收到 {turn_id!r}")
        if role not in ROLE_VALUES:
            raise MemoryStoreError("invalid_value", f"role 取值 {role!r} 不合法")
        if not isinstance(text, str):
            raise MemoryStoreError("invalid_value", "text 必须是字符串")
        if meta is not None:
            if not isinstance(meta, dict):
                raise MemoryStoreError("invalid_value", "meta 必须是对象或 null")
            try:
                meta_json = dumps(meta)
            except (TypeError, ValueError):
                raise MemoryStoreError("invalid_value", "meta 不能转成 JSON")
        else:
            meta_json = None

        with transaction(self.conn):
            sess = self._own_session(user_id, session_id)
            if sess["ended_at"] is not None:
                raise MemoryStoreError("session_ended",
                                       f"会话 {session_id} 已经结束，不能再写入")
            old = self.conn.execute(
                "SELECT * FROM messages WHERE session_id = ? AND turn_id = ? AND role = ?",
                (session_id, turn_id, role)).fetchone()
            if old is not None:
                if old["text"] != text:
                    raise MemoryStoreError(
                        "turn_conflict",
                        f"会话 {session_id} 第 {turn_id} 轮的 {role} 消息已经存在且内容不同")
                return {"message": Message.from_row(old).to_dict(), "duplicate": True}
            cur = self.conn.execute(
                "INSERT INTO messages(session_id, turn_id, role, text, meta, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (session_id, turn_id, role, text, meta_json, self.clock()))
            self._touch_session(session_id)
            row = self.conn.execute("SELECT * FROM messages WHERE message_id = ?",
                                    (cur.lastrowid,)).fetchone()
            return {"message": Message.from_row(row).to_dict(), "duplicate": False}

    def get_messages(self, user_id: int, session_id: int,
                     last_n: Optional[int] = None) -> list:
        """按会话取出聊天记录。④用来取 recent_history，⑤用来刷新后恢复对话。

        last_n 是最近几**轮**，不是几条消息。顺序：按轮次，同一轮里用户在前、助手在后。
        """
        self._own_session(user_id, session_id)
        if last_n is not None and (not isinstance(last_n, int) or isinstance(last_n, bool)
                                   or last_n < 1):
            raise MemoryStoreError("invalid_value", f"last_n 必须是正整数，收到 {last_n!r}")
        q, params = "SELECT * FROM messages WHERE session_id = ?", [session_id]
        if last_n is not None:
            q += (" AND turn_id IN (SELECT DISTINCT turn_id FROM messages WHERE session_id = ?"
                  " ORDER BY turn_id DESC LIMIT ?)")
            params += [session_id, last_n]
        q += " ORDER BY turn_id, CASE role WHEN 'user' THEN 0 ELSE 1 END, message_id"
        return [Message.from_row(r).to_dict() for r in self.conn.execute(q, params)]
