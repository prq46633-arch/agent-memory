"""存储与记忆模块 · 第 6 步的测试：get_all_memories / get_relevant_memories / get_seen_movies / mark_used。
记忆都通过 apply_candidates 真实写入，不再手工插库。"""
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
close = lambda a, b: abs(a - b) < 1e-3

class Clock:
    def __init__(self): self.t = datetime(2026, 10, 15, 8, 0, 0, tzinfo=timezone.utc)
    def __call__(self): return self.t.strftime("%Y-%m-%dT%H:%M:%SZ")
    def advance(self, minutes): self.t += timedelta(minutes=minutes)

def cand(**kw):
    base = dict(intent="assert", about="self", layer="long", type="genre", value="sci-fi",
                seen="unknown", sentiment="like", strength="medium", evidence="x")
    base.update(kw); return base

class World:
    def __init__(self, cfg=MemoryConfig()):
        self.clock = Clock(); self.s = MemoryStore(open_db(), cfg, self.clock); self.t = 0
    def new_session(self, user=7):
        self.clock.advance(60); return self.s.start_session(user)
    def say(self, sid, *cands, user=7):
        self.t += 1; self.clock.advance(1)
        r = self.s.apply_candidates(user, sid, self.t, {"status":"ok","source_text":f"s{self.t}","candidates":list(cands)})
        return [c["memory_id"] for c in r["changes"] if c["memory_id"]]
    def end(self, sid): self.clock.advance(1); self.s.end_session(7, sid)

def raises(code, f):
    try: f(); return False
    except MemoryStoreError as e: return e.code == code

print("get_all_memories：范围")
w = World()
s1 = w.new_session()
w.say(s1, cand(value="sci-fi"))
w.say(s1, cand(layer="event", type="movie", value="", movie_title="Inception", seen="yes"))
w.say(s1, cand(layer="short", value="comedy", sentiment="want"))
w.end(s1)
s2 = w.new_session()
w.say(s2, cand(layer="short", value="horror", sentiment="dislike"))
w.say(s2, cand(value="drama")); w.say(s2, cand(intent="forget", value="drama", sentiment=None, strength=None))
got = {(m["layer"], m["value"]) for m in w.s.get_all_memories(7, s2)}
check("包含长期和事件记忆", ("long","sci-fi") in got and ("event","inception") in got)
check("包含本次会话的短期记忆", ("short","horror") in got)
check("不含上次会话的短期记忆（已过期）", ("short","comedy") not in got)
check("不含已删除的", ("long","drama") not in got)
m = w.s.get_all_memories(7, s2)[0]
check("返回 08 的 Memory 格式（18 个字段）", len(m) == 18 and "movie_id" in m)
check("按置信度从高到低", [x["confidence"] for x in w.s.get_all_memories(7, s2)] == sorted([x["confidence"] for x in w.s.get_all_memories(7, s2)], reverse=True))
check("用户不存在 → user_not_found", raises("user_not_found", lambda: w.s.get_all_memories(99, s2)))
check("会话不属于这个用户 → session_not_found", raises("session_not_found", lambda: (w.s.start_session(8), w.s.get_all_memories(8, s2))[1]))

print("get_relevant_memories：09 的算例")
# 构造：喜欢喜剧 0.7、3 次会话前用过；喜欢科幻 0.9、上次会话用过；看过盗梦空间 0.6、9 次会话前
w = World()
s0 = w.new_session()
[comedy] = w.say(s0, cand(value="comedy", strength="medium")); w.say(s0, cand(value="comedy"))  # 0.6 → 0.72
[scifi]  = w.say(s0, cand(value="sci-fi", strength="strong")); w.say(s0, cand(value="sci-fi"))   # 0.8 → 0.86
[incep]  = w.say(s0, cand(layer="event", type="movie", value="", movie_title="Inception", seen="yes"))
w.s.mark_used(7, [comedy, scifi, incep]); w.end(s0)
cfg_off = MemoryConfig(decay_enabled=False)
w.s.cfg = cfg_off                                  # 关掉衰减，好让置信度保持不变，单独看新近度
sids = []
for i in range(8):
    sid = w.new_session(); sids.append(sid)
    if i == 5: w.s.mark_used(7, [comedy])          # 3 次会话前用过喜剧
    if i == 7: w.s.mark_used(7, [scifi])           # 上次会话用过科幻
    w.end(sid)
now = w.new_session()
req = {"genres": ["comedy"], "styles": ["light"], "context": ["tonight"], "for_whom": ["self","partner"]}
res = w.s.get_relevant_memories(7, now, req)
by = {m["value"]: m for m in res}
check(f"喜欢喜剧排第一（{by['comedy']['score']}）", res[0]["value"] == "comedy")
check("喜剧 = 0.5×1 + 0.3×0.72 + 0.2×0.25 = 0.766", close(by["comedy"]["score"], 0.5 + 0.3*0.72 + 0.2*0.25))
check("科幻 = 0 + 0.3×0.86 + 0.2×0.5 = 0.358", close(by["sci-fi"]["score"], 0.3*0.86 + 0.2*0.5))
check("盗梦空间 = 0 + 0.3×0.6 + 0.2×0.1 = 0.2", close(by["inception"]["score"], 0.3*0.6 + 0.2*0.1))
check("置信度高的科幻，因为不相关排在喜剧后面", [m["value"] for m in res] == ["comedy", "sci-fi", "inception"])
check("match_reason：类型匹配", by["comedy"]["match_reason"] == "类型匹配 comedy")
check("match_reason：补位", by["sci-fi"]["match_reason"].startswith("按置信度"))
check("电影显示原片名", "Inception" in by["inception"]["match_reason"] or by["inception"]["match_reason"].startswith("按"))
check("多了 score 和 match_reason 两个字段", len(res[0]) == 20)

print("get_relevant_memories：优先层和 k")
w = World()
s1 = w.new_session()
[h] = w.say(s1, cand(value="horror", sentiment="dislike", strength="weak"))
for g in ("drama","action","crime","war","western","musical","fantasy","mystery","adventure","thriller","sci-fi","crime"):
    w.say(s1, cand(value=g, strength="strong"))
w.end(s1)
s2 = w.new_session()
w.say(s2, cand(layer="short", value="comedy", sentiment="want", strength="weak"))
w.say(s2, cand(layer="short", type="context", value="tonight", strength="weak"))
res = w.s.get_relevant_memories(7, s2, {"genres": ["comedy"], "exclude_genres": ["horror"]})
vals = [m["value"] for m in res]
check(f"k 默认 10，严格上限（{len(res)} 条）", len(res) == 10)
check("本次会话的短期记忆进了优先层", "comedy" in vals[:3] and "tonight" in vals[:3])
check("相关的负面偏好（讨厌恐怖片）进了优先层，即使置信度只有 0.4", "horror" in vals[:3])
check("负面偏好的理由写清楚", [m for m in res if m["value"]=="horror"][0]["match_reason"] == "相关的负面偏好：类型 horror")
res5 = w.s.get_relevant_memories(7, s2, {"genres": ["comedy"]}, k=5)
check("k=5 时返回 5 条", len(res5) == 5)
res_empty = w.s.get_relevant_memories(7, s2, None)
check("current_request 为 null 也能用", len(res_empty) == 10)
check("空需求时负面偏好不特殊对待（不进优先层）",
      {m["value"] for m in res_empty[:2]} == {"comedy", "tonight"} and res_empty[2]["value"] != "horror")
check("current_request 是字符串 → invalid_value", raises("invalid_value", lambda: w.s.get_relevant_memories(7, s2, "comedy")))
check("k=0 → invalid_value", raises("invalid_value", lambda: w.s.get_relevant_memories(7, s2, {}, k=0)))

print("get_relevant_memories：for_whom")
w = World(); s1 = w.new_session()
w.say(s1, cand(about="partner", type="actor", value="Adam Sandler", strength="strong"))
r1 = w.s.get_relevant_memories(7, s1, {"people": ["adam sandler"], "for_whom": ["self","partner"]})
r2 = w.s.get_relevant_memories(7, s1, {"people": ["adam sandler"]})
check("和女朋友一起看：她的偏好参与匹配", r1[0]["match_reason"] == "演员匹配 adam sandler")
check("只为自己找：她的偏好不算相关", r2[0]["match_reason"].startswith("按置信度"))

print("只读：检索不会改 last_used_at")
w = World(); s1 = w.new_session(); [m1] = w.say(s1, cand())
w.s.get_all_memories(7, s1); w.s.get_relevant_memories(7, s1, {"genres":["sci-fi"]}); w.s.get_seen_movies(7)
check("查了三次，last_used_at 仍为空", w.s.conn.execute("SELECT last_used_at FROM memories WHERE memory_id=?", (m1,)).fetchone()[0] is None)

print("get_seen_movies")
w = World(); s1 = w.new_session()
w.say(s1, cand(layer="event", type="movie", value="", movie_title="Inception", seen="yes"))
w.say(s1, cand(layer="event", type="movie", value="", movie_title="Dune", seen="no", sentiment="want"))
w.say(s1, cand(layer="event", type="movie", value="", movie_title="The Notebook", seen="yes", sentiment="dislike"))
w.say(s1, cand(about="partner", layer="event", type="movie", value="", movie_title="inception", seen="yes"))
w.say(s1, cand(layer="event", type="movie", value="", movie_title="Titanic", seen="yes"))
w.say(s1, cand(intent="forget", type="movie", value="", movie_title="Titanic", sentiment=None, strength=None))
seen = w.s.get_seen_movies(7)
titles = sorted(x["title"] for x in seen)
check(f"看过的：{titles}", titles == ["Inception", "The Notebook"])
check("没看过的 Dune 不在里面", "Dune" not in titles)
check("看过但不喜欢的也在（④要用来过滤）", "The Notebook" in titles)
check("自己和女朋友都看过的只出现一次", titles.count("Inception") == 1)
check("被删除的不在里面", "Titanic" not in titles)
check("每项只有两个字段", all(set(x) == {"movie_id","title"} for x in seen))
check("没匹配到电影库时 movie_id 是 null", all(x["movie_id"] is None for x in seen))
check("用户不存在 → user_not_found", raises("user_not_found", lambda: w.s.get_seen_movies(99)))
w.s.start_session(8)
check("没有记忆的用户返回空列表", w.s.get_seen_movies(8) == [])

print("mark_used")
w = World(); s1 = w.new_session()
[a] = w.say(s1, cand(value="comedy")); [b] = w.say(s1, cand(value="drama"))
n_logs = w.s.conn.execute("SELECT count(*) FROM memory_log").fetchone()[0]
w.clock.advance(3); w.s.mark_used(7, [a, a])
check("更新了 last_used_at", w.s.conn.execute("SELECT last_used_at FROM memories WHERE memory_id=?", (a,)).fetchone()[0] == w.clock())
check("不写日志", w.s.conn.execute("SELECT count(*) FROM memory_log").fetchone()[0] == n_logs)
check("空列表不报错", w.s.mark_used(7, []) is None)
check("编号不存在 → memory_not_found", raises("memory_not_found", lambda: w.s.mark_used(7, [999])))
w.s.start_session(8)
check("不属于这个用户 → memory_not_found", raises("memory_not_found", lambda: w.s.mark_used(8, [a])))
before = w.s.conn.execute("SELECT last_used_at FROM memories WHERE memory_id=?", (b,)).fetchone()[0]
raises("memory_not_found", lambda: w.s.mark_used(7, [b, 999]))
check("有一个错就整批不更新", w.s.conn.execute("SELECT last_used_at FROM memories WHERE memory_id=?", (b,)).fetchone()[0] == before)
w.end(s1)
check("用过的不衰减（衔接 end_session）", close(w.s.conn.execute("SELECT confidence FROM memories WHERE memory_id=?", (a,)).fetchone()[0], 0.6))

print(f"\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
