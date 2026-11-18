"""存储与记忆模块 · 第 7 步的测试：前端的 5 个管理接口 + 消息记录的 2 个函数。"""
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
    def __init__(self): self.t = datetime(2026, 10, 16, 8, 0, 0, tzinfo=timezone.utc)
    def __call__(self): return self.t.strftime("%Y-%m-%dT%H:%M:%SZ")
    def advance(self, minutes): self.t += timedelta(minutes=minutes)

def cand(**kw):
    base = dict(intent="assert", about="self", layer="long", type="genre", value="sci-fi",
                seen="unknown", sentiment="like", strength="medium", evidence="x")
    base.update(kw); return base

class World:
    def __init__(self):
        self.clock = Clock(); self.s = MemoryStore(open_db(), clock=self.clock); self.t = 0
    def new_session(self, user=7):
        self.clock.advance(60); return self.s.start_session(user)
    def say(self, sid, *cands, user=7):
        self.t += 1; self.clock.advance(1)
        r = self.s.apply_candidates(user, sid, self.t, {"status":"ok","source_text":f"s{self.t}","candidates":list(cands)})
        return [c["memory_id"] for c in r["changes"] if c["memory_id"]]

def raises(code, f):
    try: f(); return False
    except MemoryStoreError as e: return e.code == code

# ------------------------------------------------------------ 准备一个有历史的用户
w = World(); s = w.s
s1 = w.new_session()
[scifi]  = w.say(s1, cand(value="sci-fi", strength="strong"))
w.say(s1, cand(value="sci-fi"))                                    # 强化
[horror] = w.say(s1, cand(value="horror", sentiment="dislike"))
[short]  = w.say(s1, cand(layer="short", value="comedy", sentiment="want"))
[gf]     = w.say(s1, cand(about="partner", type="actor", value="Adam Sandler"))
[dune]   = w.say(s1, cand(layer="event", type="movie", value="", movie_title="Dune", seen="yes"))
w.clock.advance(1); s.end_session(7, s1)
s.start_session(8)

print("list_memories")
act = s.list_memories(7)
check("默认只列有效的（短期已过期，不在）", {m["memory_id"] for m in act} == {scifi, horror, gf, dune})
check("按置信度从高到低", [m["confidence"] for m in act] == sorted([m["confidence"] for m in act], reverse=True))
check("status=expired 能看到过期的短期记忆", [m["memory_id"] for m in s.list_memories(7, status="expired")] == [short])
check("status=all 全部", len(s.list_memories(7, status="all")) == 5)
check("按层筛选", [m["memory_id"] for m in s.list_memories(7, layer="event")] == [dune])
check("按人筛选", [m["memory_id"] for m in s.list_memories(7, about="partner")] == [gf])
check("没有符合条件的返回空列表", s.list_memories(7, layer="short") == [])
check("别的用户看不到", s.list_memories(8) == [])
check("用户不存在 → user_not_found", raises("user_not_found", lambda: s.list_memories(99)))
check("status 非法 → invalid_value", raises("invalid_value", lambda: s.list_memories(7, status="gone")))
check("layer 非法 → invalid_value", raises("invalid_value", lambda: s.list_memories(7, layer="medium")))

print("get_memory_history")
h = s.get_memory_history(7, scifi)
check("科幻的时间线：新增、强化（本次会话提到过，结束时不衰减）", [x["op"] for x in h] == ["add", "reinforce"])
check("从早到晚", [x["log_id"] for x in h] == sorted(x["log_id"] for x in h))
check("add 的 before 是 null", h[0]["before"] is None)
check("reinforce 只返回变化的字段", h[1]["before"] == {"confidence": 0.8} and close(h[1]["after"]["confidence"], 0.86))
check("日志带时间和会话编号", h[0]["created_at"] and h[0]["session_id"] == s1)
check("ops 过滤", [x["op"] for x in s.get_memory_history(7, scifi, ops=["add"])] == ["add"])
check("ops 非法 → invalid_value", raises("invalid_value", lambda: s.get_memory_history(7, scifi, ops=["read"])))
check("短期记忆的历史里有 expire", [x["op"] for x in s.get_memory_history(7, short)] == ["add", "expire"])
check("别人的记忆 → memory_not_found（不说属于别人）", raises("memory_not_found", lambda: s.get_memory_history(8, scifi)))
check("不存在 → memory_not_found", raises("memory_not_found", lambda: s.get_memory_history(7, 999)))

print("get_session_changes")
ch = s.get_session_changes(7, s1)
ops = [x["op"] for x in ch]
check(f"会话里的变化：{ops}", ops[:6] == ["add", "reinforce", "add", "add", "add", "add"])
check("包含会话结束时的过期", "expire" in ops)
check("从早到晚", [x["log_id"] for x in ch] == sorted(x["log_id"] for x in ch))
check("别人的会话 → session_not_found", raises("session_not_found", lambda: s.get_session_changes(8, s1)))
check("不存在 → session_not_found", raises("session_not_found", lambda: s.get_session_changes(7, 999)))

print("edit_memory")
r = s.edit_memory(7, scifi, {"sentiment": "dislike"})
check("改成功，返回改后的记忆", r["memory"]["sentiment"] == "dislike")
check("change 是 Log 格式，只含变化", r["change"]["op"] == "update" and r["change"]["before"] == {"sentiment": "like"} and r["change"]["after"] == {"sentiment": "dislike"})
check("reason 默认“用户手动修改”", r["change"]["reason"] == "用户手动修改")
check("手动修改不属于任何会话", r["change"]["session_id"] is None)
check("历史里多了一条 update", s.get_memory_history(7, scifi)[-1]["op"] == "update")
r = s.edit_memory(7, scifi, {"sentiment": "dislike"})
check("改成一样的值：不写日志，change 为 null", r["change"] is None)
r = s.edit_memory(7, dune, {"seen": "no"}, reason="用户说其实没看过")
check("手动修改可以让 seen 倒退（用户纠正）", r["memory"]["seen"] == "no" and r["change"]["reason"] == "用户说其实没看过")
r = s.edit_memory(7, horror, {"confidence": 0.95, "sentiment": "dislike"})
check("同时改多个字段，只报变了的", r["change"]["after"] == {"confidence": 0.95})
check("不允许改 value → invalid_field", raises("invalid_field", lambda: s.edit_memory(7, scifi, {"value": "drama"})))
check("sentiment=love → invalid_value", raises("invalid_value", lambda: s.edit_memory(7, scifi, {"sentiment": "love"})))
check("confidence=1.5 → invalid_value", raises("invalid_value", lambda: s.edit_memory(7, scifi, {"confidence": 1.5})))
check("confidence=True → invalid_value", raises("invalid_value", lambda: s.edit_memory(7, scifi, {"confidence": True})))
check("空的 fields → invalid_value", raises("invalid_value", lambda: s.edit_memory(7, scifi, {})))
check("电影改成 long → invalid_value", raises("invalid_value", lambda: s.edit_memory(7, dune, {"layer": "long"})))
check("过期的记忆 → not_active", raises("not_active", lambda: s.edit_memory(7, short, {"sentiment": "like"})))
check("别人的记忆 → memory_not_found", raises("memory_not_found", lambda: s.edit_memory(8, scifi, {"sentiment": "like"})))
s2 = w.new_session()
[drama_s] = w.say(s2, cand(layer="short", value="drama"))
[drama_l] = w.say(s2, cand(layer="long", value="drama"))
check("改层后和已有记忆重复 → duplicate_memory，不自动合并",
      raises("duplicate_memory", lambda: s.edit_memory(7, drama_s, {"layer": "long"})))
check("重复时什么都没改", s.list_memories(7, layer="short")[0]["memory_id"] == drama_s)
[west] = w.say(s2, cand(layer="short", value="western"))
r = s.edit_memory(7, west, {"layer": "long"})
check("短期手动改成长期", r["memory"]["layer"] == "long")
s.end_session(7, s2)
check("手动改成长期的，会话结束时不过期", s.list_memories(7, layer="long", status="active") and any(m["memory_id"] == west for m in s.list_memories(7)))

print("delete_memory")
r = s.delete_memory(7, horror)
check("软删除：状态改为 deleted", r["memory"]["status"] == "deleted")
check("change 是 delete，reason 默认“用户手动删除”", r["change"]["op"] == "delete" and r["change"]["reason"] == "用户手动删除")
check("数据还在，历史可查", [x["op"] for x in s.get_memory_history(7, horror)][-1] == "delete")
check("列表里看不到了", horror not in {m["memory_id"] for m in s.list_memories(7)})
check("回收站能看到", horror in {m["memory_id"] for m in s.list_memories(7, status="deleted")})
n = len(s.get_memory_history(7, horror))
r = s.delete_memory(7, horror)
check("重复删除：不报错，change 为 null，不重复写日志", r["change"] is None and len(s.get_memory_history(7, horror)) == n)
r = s.delete_memory(7, short)
check("过期的记忆也可以删除", r["memory"]["status"] == "deleted")
check("别人的记忆 → memory_not_found", raises("memory_not_found", lambda: s.delete_memory(8, scifi)))
check("删除 Dune 之后，它不在看过列表里",
      (s.delete_memory(7, dune), s.get_seen_movies(7))[1] == [])

print("append_message / get_messages")
w = World(); s = w.s
sid = w.new_session()
r1 = s.append_message(7, sid, 1, "user", "I want a comedy")
r2 = s.append_message(7, sid, 1, "assistant", "How about Superbad?", meta={"strategy": "selective", "recommendations": [{"title": "Superbad"}]})
check("写入成功", r1["duplicate"] is False and r1["message"]["message_id"] == 1)
check("meta 原样存取", r2["message"]["meta"] == {"strategy": "selective", "recommendations": [{"title": "Superbad"}]})
check("用户消息 meta 为 null", r1["message"]["meta"] is None)
w.clock.advance(2)
s.append_message(7, sid, 2, "user", "Something with Adam Sandler")
check("写入后更新了会话的最后活动时间",
      s.conn.execute("SELECT last_active_at FROM sessions WHERE session_id=?", (sid,)).fetchone()[0] == w.clock())
again = s.append_message(7, sid, 1, "user", "I want a comedy")
check("同一轮同一角色、正文相同：duplicate=true，不重复写", again["duplicate"] and again["message"]["message_id"] == 1)
check("条数没变", s.conn.execute("SELECT count(*) FROM messages").fetchone()[0] == 3)
again = s.append_message(7, sid, 1, "assistant", "How about Superbad?", meta={"strategy": "all"})
check("重复写入时 meta 以第一次为准", again["message"]["meta"]["strategy"] == "selective")
check("同一轮同一角色、正文不同 → turn_conflict", raises("turn_conflict", lambda: s.append_message(7, sid, 1, "user", "Something else")))
check("role 非法 → invalid_value", raises("invalid_value", lambda: s.append_message(7, sid, 3, "system", "x")))
check("turn_id=0 → invalid_value", raises("invalid_value", lambda: s.append_message(7, sid, 0, "user", "x")))
check("meta 不是对象 → invalid_value", raises("invalid_value", lambda: s.append_message(7, sid, 3, "user", "x", meta="hi")))
check("meta 转不成 JSON → invalid_value", raises("invalid_value", lambda: s.append_message(7, sid, 3, "user", "x", meta={"a": object()})))
check("会话不存在 → session_not_found", raises("session_not_found", lambda: s.append_message(7, 999, 1, "user", "x")))
# 归属校验（④要求，2026-10-22）：别的用户不能往这个会话写消息
n_before = s.conn.execute("SELECT count(*) FROM messages").fetchone()[0]
active_before = s.conn.execute("SELECT last_active_at FROM sessions WHERE session_id=?", (sid,)).fetchone()[0]
w.clock.advance(5)
check("别人的会话 → session_not_found（④发现的越权写入）",
      raises("session_not_found", lambda: s.append_message(8, sid, 9, "user", "hack")))
check("越权写入什么都没写", s.conn.execute("SELECT count(*) FROM messages").fetchone()[0] == n_before)
check("越权写入没有更新会话活动时间",
      s.conn.execute("SELECT last_active_at FROM sessions WHERE session_id=?", (sid,)).fetchone()[0] == active_before)
check("越权写入时同轮重复内容也报 session_not_found，不返回别人的消息",
      raises("session_not_found", lambda: s.append_message(8, sid, 1, "user", "I want a comedy")))
s.append_message(7, sid, 2, "assistant", "Try Grown Ups")
s.append_message(7, sid, 3, "assistant", "Or Click")           # 先写助手、再写用户，读出来仍是用户在前
s.append_message(7, sid, 3, "user", "Anything else?")
msgs = s.get_messages(7, sid)
check("全部 6 条", len(msgs) == 6)
check("按轮次，同一轮用户在前助手在后", [(m["turn_id"], m["role"]) for m in msgs] ==
      [(1,"user"),(1,"assistant"),(2,"user"),(2,"assistant"),(3,"user"),(3,"assistant")])
last2 = s.get_messages(7, sid, last_n=2)
check("last_n=2 是最近 2 轮（4 条），不是 2 条", [(m["turn_id"], m["role"]) for m in last2] ==
      [(2,"user"),(2,"assistant"),(3,"user"),(3,"assistant")])
check("last_n=0 → invalid_value", raises("invalid_value", lambda: s.get_messages(7, sid, last_n=0)))
s.start_session(8)
check("别人的会话 → session_not_found", raises("session_not_found", lambda: s.get_messages(8, sid)))
s.end_session(7, sid)
check("会话结束后不能再写 → session_ended", raises("session_ended", lambda: s.append_message(7, sid, 4, "user", "x")))
check("别人的已结束会话 → session_not_found，不暴露“已结束”",
      raises("session_not_found", lambda: s.append_message(8, sid, 4, "user", "x")))
check("会话结束后还能读", len(s.get_messages(7, sid)) == 6)
check("消息不受记忆规则影响（结束会话不删消息）", s.conn.execute("SELECT count(*) FROM messages").fetchone()[0] == 6)

print(f"\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
