"""存储与记忆模块 · 第 4 步的测试：start_session / end_session。用假时钟模拟时间流逝。"""
import sys
import pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "src"))  # 仓库根目录下的 src，放在哪里都能跑
from datetime import datetime, timedelta, timezone
from storage_memory.config import MemoryConfig
from storage_memory.db import open_db
from storage_memory.store import MemoryStore, MemoryStoreError

ok = fail = 0
def check(label, cond):
    global ok, fail
    if cond: ok += 1; print("  ok  ", label)
    else:    fail += 1; print("  FAIL", label)
close = lambda a, b: abs(a - b) < 1e-6

class Clock:
    """假时钟：想让时间走多久就走多久。"""
    def __init__(self): self.t = datetime(2026, 10, 15, 8, 0, 0, tzinfo=timezone.utc)
    def __call__(self): return self.t.strftime("%Y-%m-%dT%H:%M:%SZ")
    def advance(self, minutes): self.t += timedelta(minutes=minutes)

def setup(cfg=MemoryConfig()):
    clock = Clock()
    return MemoryStore(open_db(), cfg, clock), clock

def add_mem(store, **kw):
    """测试用：直接往库里插一条记忆（第 5 步写完 apply_candidates 后就不用这样了）。"""
    base = dict(user_id=7, about="self", layer="long", type="genre", value="sci-fi",
                seen="unknown", sentiment="like", confidence=0.8, status="active",
                session_id=None, created_at="2026-10-01T00:00:00Z",
                updated_at="2026-10-01T00:00:00Z", last_used_at=None)
    base.update(kw)
    cols = ",".join(base); qs = ",".join("?" * len(base))
    cur = store.conn.execute(f"INSERT INTO memories({cols}) VALUES ({qs})", list(base.values()))
    store.conn.commit()
    return cur.lastrowid

def mem(store, mid):
    return store.conn.execute("SELECT * FROM memories WHERE memory_id=?", (mid,)).fetchone()

def logs(store, mid=None):
    q = "SELECT op FROM memory_log" + (" WHERE memory_id=?" if mid else "")
    return [r["op"] for r in store.conn.execute(q, (mid,) if mid else ())]

print("start_session")
s, clock = setup()
sid = s.start_session(7)
check("返回会话编号", sid == 1)
check("用户不存在时自动创建", s.conn.execute("SELECT count(*) FROM users WHERE user_id=7").fetchone()[0] == 1)
sid2 = s.start_session(8)
check("不同用户各自的会话", sid2 == 2)
row = s.conn.execute("SELECT * FROM sessions WHERE session_id=1").fetchone()
check("记录了开始时间和最后活动时间", row["started_at"] == "2026-10-15T08:00:00Z" and row["last_active_at"] == row["started_at"])
check("还没结束", row["ended_at"] is None)

print("end_session：R7 短期记忆过期")
s, clock = setup()
sid = s.start_session(7)
short_this  = add_mem(s, layer="short", value="comedy", session_id=sid)
s2 = s.conn.execute("INSERT INTO sessions(user_id, started_at, last_active_at) VALUES (7,'2026-10-14T00:00:00Z','2026-10-14T00:00:00Z')").lastrowid
short_other = add_mem(s, layer="short", value="horror", session_id=s2)
short_del   = add_mem(s, layer="short", value="drama", session_id=sid, status="deleted")
event       = add_mem(s, layer="event", type="movie", value="inception", seen="yes", confidence=0.6)
clock.advance(10)
changes = s.end_session(7, sid)
check("本次会话的短期记忆过期", mem(s, short_this)["status"] == "expired")
check("别的会话的短期记忆不动", mem(s, short_other)["status"] == "active")
check("用户手动删除的不会被改成过期", mem(s, short_del)["status"] == "deleted")
check("事件记忆不衰减", close(mem(s, event)["confidence"], 0.6))
check("写了 expire 日志", logs(s, short_this) == ["expire"])

print("end_session：R8 衰减")
s, clock = setup()
sid = s.start_session(7)
unused   = add_mem(s, value="sci-fi", confidence=0.8)
used     = add_mem(s, value="drama", confidence=0.8)
mention  = add_mem(s, value="comedy", confidence=0.8)
partner  = add_mem(s, value="romance", about="partner", confidence=0.8)
s.conn.execute("INSERT OR IGNORE INTO users(user_id) VALUES (8)")
other_u  = add_mem(s, user_id=8, value="action", confidence=0.8)
clock.advance(5)
s.conn.execute("UPDATE memories SET last_used_at=? WHERE memory_id=?", (clock(), used))
s.conn.execute("UPDATE memories SET updated_at=? WHERE memory_id=?", (clock(), mention))
s.conn.commit()
clock.advance(5)
changes = s.end_session(7, sid)
check("没用到的长期记忆 0.8 → 0.68", close(mem(s, unused)["confidence"], 0.68))
check("本次用到了（mark_used）的不衰减", close(mem(s, used)["confidence"], 0.8))
check("本次被提到过的不衰减", close(mem(s, mention)["confidence"], 0.8))
check("partner 的记忆同样衰减", close(mem(s, partner)["confidence"], 0.68))
check("别的用户的记忆不动", close(mem(s, other_u)["confidence"], 0.8))
check("写了 decay 日志", logs(s, unused) == ["decay"])
dec = [c for c in changes if c["memory_id"] == unused][0]
check("返回的是差异", dec["op"] == "decay" and dec["before"] == {"confidence": 0.8} and close(dec["after"]["confidence"], 0.68))
check("默认不遗忘", mem(s, unused)["status"] == "active")

print("end_session：R9 遗忘（打开开关）")
s, clock = setup(MemoryConfig(forget_enabled=True))
sid = s.start_session(7)
low  = add_mem(s, value="sci-fi", confidence=0.22)     # 0.22 × 0.85 = 0.187 < 0.2
high = add_mem(s, value="drama",  confidence=0.25)     # 0.25 × 0.85 = 0.2125
clock.advance(1)
s.end_session(7, sid)
check("衰减后低于 0.2 → forgotten", mem(s, low)["status"] == "forgotten")
check("日志顺序 decay 再 forget", logs(s, low) == ["decay", "forget"])
check("衰减后 0.2125 不遗忘", mem(s, high)["status"] == "active")

print("end_session：衰减开关")
s, clock = setup(MemoryConfig(decay_enabled=False))
sid = s.start_session(7); m = add_mem(s, confidence=0.8); clock.advance(1)
s.end_session(7, sid)
check("关掉衰减就不衰减", close(mem(s, m)["confidence"], 0.8))

print("end_session：幂等和出错")
s, clock = setup()
sid = s.start_session(7); add_mem(s, confidence=0.8); clock.advance(1)
first = s.end_session(7, sid)
n_logs = len(logs(s))
second = s.end_session(7, sid)
check("第二次调用返回空列表", second == [] and len(first) > 0)
check("第二次调用不重复写日志", len(logs(s)) == n_logs)
check("记录了结束时间", s.conn.execute("SELECT ended_at FROM sessions WHERE session_id=?", (sid,)).fetchone()[0] == "2026-10-15T08:01:00Z")
try:
    s.end_session(7, 999); check("不存在的会话应该报错", False)
except MemoryStoreError as e:
    check("不存在的会话报 session_not_found", e.code == "session_not_found")
check("错误类没有和 Python 内置的 MemoryError 重名", MemoryStoreError is not MemoryError)

print("end_session：归属校验（④要求，2026-10-22）")
def code_of(f):
    try: f(); return None
    except MemoryStoreError as e: return e.code
s, clock = setup()
sid = s.start_session(7); m = add_mem(s, confidence=0.8); s.start_session(8); clock.advance(1)
check("别人的会话 → session_not_found", code_of(lambda: s.end_session(8, sid)) == "session_not_found")
check("越权调用没有结束会话", s.conn.execute("SELECT ended_at FROM sessions WHERE session_id=?", (sid,)).fetchone()[0] is None)
check("越权调用没有衰减记忆、没写日志", close(mem(s, m)["confidence"], 0.8) and logs(s) == [])
s.end_session(7, sid)
check("本人结束成功", s.conn.execute("SELECT ended_at FROM sessions WHERE session_id=?", (sid,)).fetchone()[0] is not None)
check("别人的已结束会话也报 session_not_found（不能借幂等探测会话是否存在）",
      code_of(lambda: s.end_session(8, sid)) == "session_not_found")
check("本人重复结束仍然幂等，返回空列表", s.end_session(7, sid) == [])

print("超时补结束")
s, clock = setup()
old = s.start_session(7)
st = add_mem(s, layer="short", value="comedy", session_id=old)
clock.advance(10)
new = s.start_session(7)
check("10 分钟后开新会话：旧会话不被结束", s.conn.execute("SELECT ended_at FROM sessions WHERE session_id=?", (old,)).fetchone()[0] is None)
s.end_session(7, new)
clock.advance(31)
newer = s.start_session(7)
row = s.conn.execute("SELECT ended_at, last_active_at FROM sessions WHERE session_id=?", (old,)).fetchone()
check("31 分钟没活动：旧会话被补结束", row["ended_at"] is not None)
check("结束时间记为最后活动时间，不是现在", row["ended_at"] == row["last_active_at"] == "2026-10-15T08:00:00Z")
check("旧会话的短期记忆也过期了", mem(s, st)["status"] == "expired")
s2, clock2 = setup()
a = s2.start_session(7); b = s2.start_session(8); clock2.advance(60)
s2.start_session(7)
check("只补结束同一用户的", s2.conn.execute("SELECT ended_at FROM sessions WHERE session_id=?", (b,)).fetchone()[0] is None)

print("出错时整笔撤回")
s, clock = setup()
sid = s.start_session(7)
m1 = add_mem(s, value="sci-fi", confidence=0.8)
m2 = add_mem(s, value="drama", confidence=0.8)
orig = s._update_memory
calls = {"n": 0}
def boom(*a, **k):
    calls["n"] += 1
    if calls["n"] == 2: raise RuntimeError("模拟中途出错")
    return orig(*a, **k)
s._update_memory = boom
try: s.end_session(7, sid)
except RuntimeError: pass
s._update_memory = orig
check("第一条的衰减也被撤回", close(mem(s, m1)["confidence"], 0.8))
check("没有留下半截日志", logs(s) == [])
check("会话没有被标为结束", s.conn.execute("SELECT ended_at FROM sessions WHERE session_id=?", (sid,)).fetchone()[0] is None)

print(f"\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
