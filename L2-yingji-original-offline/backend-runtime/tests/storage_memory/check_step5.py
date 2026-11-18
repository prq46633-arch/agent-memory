"""存储与记忆模块 · 第 5 步的测试：apply_candidates。例子尽量取自 07 协议第七部分。"""
import sys, json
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
    def __init__(self): self.t = datetime(2026, 10, 15, 8, 0, 0, tzinfo=timezone.utc)
    def __call__(self): return self.t.strftime("%Y-%m-%dT%H:%M:%SZ")
    def advance(self, minutes): self.t += timedelta(minutes=minutes)

def setup(**kw):
    clock = Clock()
    s = MemoryStore(open_db(), clock=clock, **kw)
    return s, clock, s.start_session(7)

def cand(**kw):
    base = dict(intent="assert", about="self", layer="long", type="genre", value="sci-fi",
                seen="unknown", sentiment="like", strength="medium", evidence="x")
    base.update(kw); return base

def payload(*cands, source="hi", status="ok"):
    return {"status": status, "source_text": source, "candidates": list(cands)}

turn = {"n": 0}
def apply(s, sid, *cands, source=None, user=7, **kw):
    turn["n"] += 1
    return s.apply_candidates(user, sid, turn["n"], payload(*cands, source=source or f"s{turn['n']}", **kw))

def active(s, **where):
    q = "SELECT * FROM memories WHERE status='active'" + "".join(f" AND {k}=?" for k in where)
    return s.conn.execute(q, tuple(where.values())).fetchall()

def nlogs(s): return s.conn.execute("SELECT count(*) FROM memory_log").fetchone()[0]

def raises(code, f):
    try: f(); return False
    except MemoryStoreError as e: return e.code == code

print("R2 新增（07 例 1：I like variety like The Lion King and Brokeback Mountain）")
s, clock, sid = setup()
r = s.apply_candidates(7, sid, 1, {
  "status": "ok", "source_text": "I like variety like The Lion King and Brokeback Mountain",
  "candidates": [
    {"intent":"assert","about":"self","layer":"event","type":"movie","value":"the lion king",
     "movie_title":"The Lion King","seen":"unknown","sentiment":"like","strength":"medium","evidence":"I like ... The Lion King"},
    {"intent":"assert","about":"self","layer":"event","type":"movie","value":"brokeback mountain",
     "movie_title":"Brokeback Mountain","seen":"unknown","sentiment":"like","strength":"medium","evidence":"..."},
    {"intent":"assert","about":"self","layer":"long","type":"trait","value":"open_to_new_genres",
     "seen":"unknown","sentiment":"like","strength":"medium","evidence":"I like variety"}]})
check("一句话产生三条记忆", len(active(s)) == 3 and [c["op"] for c in r["changes"]] == ["add"]*3)
check("medium → 初始置信度 0.6", all(close(m["confidence"], 0.6) for m in active(s)))
lk = active(s, type="movie", value="lion king")
check("片名标准化存 value，原文存 movie_title", len(lk) == 1 and lk[0]["movie_title"] == "The Lion King")
check("没有匹配函数时 movie_id 留空", lk[0]["movie_id"] is None)
check("三条共用同一句原话", all(m["source_text"].startswith("I like variety") for m in active(s)))
check("写了三条 add 日志", nlogs(s) == 3)
check("返回 duplicate=false", r["duplicate"] is False)
check("add 的 before 是 null", r["changes"][0]["before"] is None)

print("R3 强化")
s, clock, sid = setup()
apply(s, sid, cand(strength="medium"))
r = apply(s, sid, cand(value="Science Fiction"))
m = active(s)[0]
check("同义词也算同一条：0.6 → 0.72", len(active(s)) == 1 and close(m["confidence"], 0.72))
check("op 是 reinforce", r["changes"][0]["op"] == "reinforce")
check("返回差异只含 confidence", set(r["changes"][0]["after"]) == {"confidence"})

print("R4 态度改变")
s, clock, sid = setup()
apply(s, sid, cand(strength="strong"))
apply(s, sid, cand(strength="strong"))                 # 0.8 → 0.86
r = apply(s, sid, cand(sentiment="dislike", strength="weak"), source="sci-fi isn't really my thing")
m = active(s)[0]
check("原地修改，仍然只有一行", len(active(s)) == 1)
check("态度翻成 dislike", m["sentiment"] == "dislike")
check("置信度重置成 weak 的 0.4，不沿用 0.86", close(m["confidence"], 0.4))
check("reason 写明反转", r["changes"][0]["reason"].startswith("偏好反转"))
check("日志 before 里还有原来的 like", json.loads(s.conn.execute("SELECT before_json FROM memory_log WHERE op='update'").fetchone()[0])["sentiment"] == "like")
check("source_text 换成新的那句", m["source_text"] == "sci-fi isn't really my thing")

print("R4 + R5：想看 Dune → 看过并且喜欢")
s, clock, sid = setup()
apply(s, sid, cand(layer="event", type="movie", value="dune", movie_title="Dune", seen="no", sentiment="want"))
r = apply(s, sid, cand(layer="event", type="movie", value="dune", movie_title="Dune", seen="yes", sentiment="like", strength="strong"))
m = active(s)[0]
check("同一部电影只有一行", len(active(s)) == 1)
check("seen no → yes", m["seen"] == "yes")
check("want → like", m["sentiment"] == "like")
check("是一条 update，不是两条", [c["op"] for c in r["changes"]] == ["update"])
check("reason 写态度改变", "态度改变" in r["changes"][0]["reason"])

print("R5：seen 只进不退（态度不变时也要更新）")
s, clock, sid = setup()
apply(s, sid, cand(layer="event", type="movie", value="dune", movie_title="Dune", seen="no", sentiment="want"))
r = apply(s, sid, cand(layer="event", type="movie", value="dune", movie_title="Dune", seen="yes", sentiment="want"))
check("想重看：态度相同走强化，seen 照样更新为 yes", active(s)[0]["seen"] == "yes" and r["changes"][0]["op"] == "reinforce")
apply(s, sid, cand(layer="event", type="movie", value="dune", movie_title="Dune", seen="no", sentiment="want"))
check("yes → no 被忽略", active(s)[0]["seen"] == "yes")

print("电影：同名、年份、匹配函数")
s, clock, sid = setup()
apply(s, sid, cand(layer="event", type="movie", value="", movie_title="The Lion King (1994)"))
apply(s, sid, cand(layer="event", type="movie", value="", movie_title="lion king"))
m = active(s)
check("“The Lion King (1994)” 和 “lion king” 是同一条", len(m) == 1 and close(m[0]["confidence"], 0.72))
check("从片名里取出了年份", m[0]["movie_year"] == 1994)
s, clock, sid = setup(movie_matcher=lambda title, year: {1994: 101, 2019: 202}.get(year))
# 电影库在另一个文件（redial.db），记忆表的 movie_id 不加外键，匹配到编号直接存
apply(s, sid, cand(layer="event", type="movie", value="", movie_title="The Lion King", movie_year=1994))
apply(s, sid, cand(layer="event", type="movie", value="", movie_title="The Lion King", movie_year=2019))
check("有匹配函数时：同名不同年份是两部电影", sorted(r["movie_id"] for r in active(s)) == [101, 202])

print("身份规则：层、人分开")
s, clock, sid = setup()
apply(s, sid, cand(layer="long", sentiment="like", strength="strong"))
apply(s, sid, cand(layer="short", sentiment="dislike"), source="not in the mood for sci-fi tonight")
check("短期的“今晚不想看”不会掀翻长期的“喜欢”", active(s, layer="long")[0]["sentiment"] == "like" and len(active(s)) == 2)
apply(s, sid, cand(about="partner", value="comedy"))
apply(s, sid, cand(value="comedy", sentiment="dislike"))
check("女朋友喜欢喜剧、自己不喜欢，是两条", len(active(s, value="comedy")) == 2)

print("R0：单条拒收不影响其他")
s, clock, sid = setup()
r = apply(s, sid, cand(value="comedy"), cand(value="superhero"), cand(value="horror", certainty=0.2))
ops = [c["op"] for c in r["changes"]]
check(f"一条写入、两条拒收 {ops}", ops == ["add", "rejected", "rejected"])
check("拒收带 candidate_index", [c.get("candidate_index") for c in r["changes"]] == [None, 1, 2])
check("拒收原因说清是哪个值", "superhero" in r["changes"][1]["reason"])
check("被拒收的不写日志", nlogs(s) == 1)

print("R1：用户要求忘掉")
s, clock, sid = setup()
apply(s, sid, cand(value="horror", layer="long"))
apply(s, sid, cand(value="horror", layer="short"))
r = apply(s, sid, cand(intent="forget", value="horror", layer="long", sentiment=None, strength=None),
          source="别再记我喜欢恐怖片了")
check("长期和短期的都删了（不看层）", len(active(s, value="horror")) == 0 and [c["op"] for c in r["changes"]] == ["delete","delete"])
check("软删除，记录还在", s.conn.execute("SELECT count(*) FROM memories WHERE value='horror' AND status='deleted'").fetchone()[0] == 2)
r = apply(s, sid, cand(intent="forget", value="western", sentiment=None, strength=None))
check("忘掉不存在的东西：不报错、没变化", r["changes"] == [])
r = apply(s, sid, cand(value="horror", strength="weak"))
check("删了之后再提到：新建一条，从初始值开始", r["changes"][0]["op"] == "add" and close(active(s, value="horror")[0]["confidence"], 0.4))

print("R6：升级")
s, clock, sid1 = setup()
apply(s, sid1, cand(layer="short", value="comedy", sentiment="want"))
s.end_session(7, sid1)
check("第一次会话结束，短期过期", len(active(s, value="comedy")) == 0)
clock.advance(60); sid2 = s.start_session(7)
r = apply(s, sid2, cand(layer="short", value="comedy", sentiment="want"))
check(f"第二次会话又出现：先新增再升级 {[c['op'] for c in r['changes']]}", [c["op"] for c in r["changes"]] == ["add", "promote"])
m = active(s, value="comedy")
check("变成长期，置信度保持 0.6", len(m) == 1 and m[0]["layer"] == "long" and close(m[0]["confidence"], 0.6))
s.end_session(7, sid2)
check("升级后的不会在会话结束时过期", len(active(s, value="comedy", layer="long")) == 1)
clock.advance(60); sid3 = s.start_session(7)
apply(s, sid3, cand(layer="short", value="comedy", sentiment="want"))
check("第三次：已有长期记忆，只强化它，短期的留在本次会话",
      close(active(s, value="comedy", layer="long")[0]["confidence"], 0.72) and len(active(s, value="comedy", layer="short")) == 1)
s, clock, sid1 = setup()
apply(s, sid1, cand(layer="short", value="comedy", sentiment="want")); s.end_session(7, sid1)
clock.advance(60); sid2 = s.start_session(7)
r = apply(s, sid2, cand(layer="short", value="comedy", sentiment="dislike"))
check("态度不同不算同一需求，不升级", [c["op"] for c in r["changes"]] == ["add"])

print("strength 缺失时兜底（③的抽取偶尔会漏，尤其是“想看”这类）")
s, clock, sid = setup()
c_no = cand(layer="event", type="movie", value="", movie_title="Dune", seen="no", sentiment="want"); del c_no["strength"]
r = apply(s, sid, c_no, source="I want to see Dune")
check("没被拒收，照常写入", r["changes"][0]["op"] == "add")
check("按 medium 给 0.6", close(active(s)[0]["confidence"], 0.6))
check("原因里注明 strength 缺失，③能看到", "strength 缺失" in r["changes"][0]["reason"])
c_no2 = cand(layer="event", type="movie", value="", movie_title="Dune", seen="yes", sentiment="like"); del c_no2["strength"]
r = apply(s, sid, c_no2, source="Saw Dune, liked it")
check("态度改变时缺失也兜底，置信度重置为 0.6", r["changes"][0]["op"] == "update" and close(active(s)[0]["confidence"], 0.6))
check("态度改变的原因里也注明缺失", "strength 缺失" in r["changes"][0]["reason"])
r = apply(s, sid, cand(layer="event", type="movie", value="", movie_title="Dune", seen="yes", sentiment="like", strength="strong"))
check("给了 strength 的原因里不出现提示", "缺失" not in r["changes"][0]["reason"])
r = apply(s, sid, cand(value="comedy", strength="very"))
check("strength 取值不对仍然拒收", r["changes"][0]["op"] == "rejected")

print("④审查 1：同一包里混了非法候选，合法的照常写入")
s, clock, sid = setup()
r = apply(s, sid, cand(value="comedy"), cand(value=123), cand(value="drama"))
check("没有抛异常，合法的两条写入、非法的一条拒收", [c["op"] for c in r["changes"]] == ["add", "rejected", "add"])
check("拒收原因说清楚", "value 必须是文本" in r["changes"][1]["reason"])
check("库里两条", len(active(s)) == 2)
r = apply(s, sid, cand(type="movie", layer="event", movie_title=None, value=None), cand(value="war"))
check("片名是 null 的电影也只拒收这一条", [c["op"] for c in r["changes"]] == ["rejected", "add"])

print("④审查 2：没匹配到编号的同名电影，靠年份区分")
s, clock, sid = setup()
def movie(title, year=None, **kw):
    c = cand(layer="event", type="movie", value="", movie_title=title, **kw)
    if year: c["movie_year"] = year
    return c
apply(s, sid, movie("Dune", 1984))
r = apply(s, sid, movie("Dune", 2021))
check("Dune 1984 和 Dune 2021 是两条（原来会被合并）", r["changes"][0]["op"] == "add" and len(active(s, type="movie")) == 2)
r = apply(s, sid, movie("Dune", 2021, strength="strong"))
check("再说 Dune 2021：强化 2021 那条", r["changes"][0]["op"] == "reinforce" and
      close([m for m in active(s, type="movie") if m["movie_year"] == 2021][0]["confidence"], 0.72))
r = apply(s, sid, movie("Dune"))
check("两部都记过时只说“Dune”：分不清，新建一条没年份的，不硬合并", r["changes"][0]["op"] == "add" and len(active(s, type="movie")) == 3)
s, clock, sid = setup()
apply(s, sid, movie("Arrival"))
r = apply(s, sid, movie("Arrival", 2016))
m = active(s, type="movie")
check("先没说年份、后说了年份：认为是同一部，并补上年份", len(m) == 1 and m[0]["movie_year"] == 2016 and r["changes"][0]["op"] == "reinforce")
r = apply(s, sid, movie("Arrival"))
check("之后只说片名：同名只有一条，就是它", len(active(s, type="movie")) == 1 and r["changes"][0]["op"] == "reinforce")
s, clock, sid = setup()
apply(s, sid, movie("Dune", 1984, seen="yes")); apply(s, sid, movie("Dune", 2021, seen="yes"))
check("看过列表里两部 Dune 都在", len(s.get_seen_movies(7)) == 2)
apply(s, sid, movie("Dune", 1984, intent="forget", sentiment=None, strength=None))
check("忘掉 Dune 1984：只删那一部", [m["movie_year"] for m in active(s, type="movie")] == [2021])
apply(s, sid, movie("Dune", intent="forget", sentiment=None, strength=None))
check("忘掉“Dune”不带年份：同名的都删", len(active(s, type="movie")) == 0)

print("④审查 3：source_text 必填")
s, clock, sid = setup()
c1 = cand(value="drama")
check("缺 source_text → invalid_value", raises("invalid_value", lambda: s.apply_candidates(7, sid, 1, {"status":"ok","candidates":[c1]})))
check("source_text=None → invalid_value", raises("invalid_value", lambda: s.apply_candidates(7, sid, 1, {"status":"ok","source_text":None,"candidates":[c1]})))
check("source_text=123 → invalid_value", raises("invalid_value", lambda: s.apply_candidates(7, sid, 1, {"status":"ok","source_text":123,"candidates":[c1]})))
check("source_text 全是空格 → invalid_value", raises("invalid_value", lambda: s.apply_candidates(7, sid, 1, {"status":"ok","source_text":"  ","candidates":[c1]})))
check("什么都没写，这个 turn_id 也没被占用", len(active(s)) == 0 and s.conn.execute("SELECT count(*) FROM processed_turns").fetchone()[0] == 0)
s.apply_candidates(7, sid, 1, {"status":"ok","source_text":"I like drama","candidates":[c1]})
check("原来会被当成重试悄悄放过的情况，现在报编号冲突",
      raises("turn_conflict", lambda: s.apply_candidates(7, sid, 1, {"status":"ok","source_text":"I like comedy","candidates":[cand(value="comedy")]})))
r = s.apply_candidates(7, sid, 2, {"status":"empty","source_text":"hello","candidates":[]})
check("current_request 可以缺失", r["changes"] == [])

print("status 为 empty / error")
s, clock, sid = setup()
r = apply(s, sid, cand(), status="empty")
check("empty：什么都不写", r["changes"] == [] and len(active(s)) == 0)
r = apply(s, sid, cand(), status="error")
check("error：什么都不写", r["changes"] == [] and len(active(s)) == 0)

print("整包格式错误")
s, clock, sid = setup()
check("缺 candidates → invalid_value", raises("invalid_value", lambda: s.apply_candidates(7, sid, 1, {"status":"ok","source_text":"x"})))
check("status 非法 → invalid_value", raises("invalid_value", lambda: s.apply_candidates(7, sid, 1, {"status":"good","candidates":[]})))
check("turn_id=0 → invalid_value", raises("invalid_value", lambda: s.apply_candidates(7, sid, 0, payload(cand()))))
check("turn_id='1' → invalid_value", raises("invalid_value", lambda: s.apply_candidates(7, sid, "1", payload(cand()))))
check("什么都没写", len(active(s)) == 0)

print("重复请求（turn_id 幂等）")
s, clock, sid = setup()
first = s.apply_candidates(7, sid, 1, payload(cand(), source="I love sci-fi"))
n = nlogs(s)
again = s.apply_candidates(7, sid, 1, payload(cand(), source="I love sci-fi"))
check("同一轮再发一次：duplicate=true", again["duplicate"] is True)
check("返回第一次的结果", again["changes"] == first["changes"])
check("没有被强化第二次", close(active(s)[0]["confidence"], 0.6) and nlogs(s) == n)
again2 = s.apply_candidates(7, sid, 1, payload(cand(value="comedy"), source="I love sci-fi"))
check("原话相同但③重新抽取的结果不同：仍以第一次为准", again2["duplicate"] and len(active(s)) == 1)
check("同一编号对应另一句话 → turn_conflict",
      raises("turn_conflict", lambda: s.apply_candidates(7, sid, 1, payload(cand(), source="something else"))))
r = s.apply_candidates(7, sid, 2, payload(cand(), source="I love sci-fi"))
check("下一轮说同样的话：正常强化", r["duplicate"] is False and close(active(s)[0]["confidence"], 0.72))

print("会话检查")
s, clock, sid = setup()
check("会话不存在 → session_not_found", raises("session_not_found", lambda: s.apply_candidates(7, 99, 1, payload(cand()))))
check("会话属于别的用户 → session_not_found", raises("session_not_found", lambda: s.apply_candidates(8, sid, 1, payload(cand()))))
s.end_session(7, sid)
check("已结束的会话 → session_ended", raises("session_ended", lambda: s.apply_candidates(7, sid, 1, payload(cand()))))
s, clock, sid = setup(); clock.advance(5)
apply(s, sid, cand())
check("写入后更新了最后活动时间", s.conn.execute("SELECT last_active_at FROM sessions WHERE session_id=?", (sid,)).fetchone()[0] == "2026-10-15T08:05:00Z")

print("出错时整笔撤回，重试能正常处理")
s, clock, sid = setup()
orig = s._insert_memory; calls = {"n": 0}
def boom(**kw):
    calls["n"] += 1
    if calls["n"] == 2: raise RuntimeError("模拟数据库出错")
    return orig(**kw)
s._insert_memory = boom
try: s.apply_candidates(7, sid, 1, payload(cand(value="comedy"), cand(value="drama"), source="x"))
except RuntimeError: pass
s._insert_memory = orig
check("第一条也被撤回", len(active(s)) == 0 and nlogs(s) == 0)
check("没有记成“已处理”", s.conn.execute("SELECT count(*) FROM processed_turns").fetchone()[0] == 0)
r = s.apply_candidates(7, sid, 1, payload(cand(value="comedy"), cand(value="drama"), source="x"))
check("用同一个 turn_id 重试：正常写入", r["duplicate"] is False and len(active(s)) == 2)

print("衔接 end_session：本次刚提到的长期记忆不衰减")
s, clock, sid = setup()
apply(s, sid, cand(strength="strong")); clock.advance(5)
s.end_session(7, sid)
check("刚说的“喜欢科幻”会话结束后仍是 0.8", close(active(s)[0]["confidence"], 0.8))

print(f"\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
