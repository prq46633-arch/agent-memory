"""存储与记忆模块 · 第 10 步的测试：请求登记与整轮幂等（08 第十二部分，④v1 协议 2026-10-23）。

覆盖：start_session(request_id)、list_sessions / get_session、
begin_turn / complete_turn / fail_turn 的全部返回状态和错误码、
重试时各步骤不产生新变化、执行令牌、并发分配轮次编号。
"""
import sys
import pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "src"))  # 仓库根目录下的 src，放在哪里都能跑
import os, tempfile, threading
from datetime import datetime, timedelta, timezone
from storage_memory.config import MemoryConfig
from storage_memory.db import open_db
from storage_memory.store import MemoryStore, MemoryStoreError

ok = fail = 0
def check(label, cond):
    global ok, fail
    if cond: ok += 1; print("  ok  ", label)
    else:    fail += 1; print("  FAIL", label)

class Clock:
    def __init__(self): self.t = datetime(2026, 10, 23, 8, 0, 0, tzinfo=timezone.utc)
    def __call__(self): return self.t.strftime("%Y-%m-%dT%H:%M:%SZ")
    def advance(self, seconds): self.t += timedelta(seconds=seconds)

def setup(cfg=MemoryConfig()):
    clock = Clock()
    return MemoryStore(open_db(), cfg, clock), clock

def err(f):
    """调用 f，返回 (错误码, details)；没报错返回 (None, 返回值)。"""
    try: return None, f()
    except MemoryStoreError as e: return e.code, e.details

def req(s, rid):
    return s.conn.execute("SELECT * FROM turn_requests WHERE request_id = ?", (rid,)).fetchone()

def n_requests(s):
    return s.conn.execute("SELECT count(*) FROM turn_requests").fetchone()[0]

RESP = {"reply": "How about Superbad?", "recommendations": [{"movie_id": 1, "title": "Superbad"}]}

def cand(**kw):
    base = dict(intent="assert", about="self", layer="long", type="genre", value="comedy",
                seen="unknown", sentiment="like", strength="medium", evidence="x")
    base.update(kw); return base


print("start_session：创建会话幂等")
s, clock = setup()
a = s.start_session(7, request_id="create-1")
check("同一 request_id 重试返回同一个会话", s.start_session(7, request_id="create-1") == a)
check("没有多建会话", s.conn.execute("SELECT count(*) FROM sessions").fetchone()[0] == 1)
b = s.start_session(7, request_id="create-2")
check("不同 request_id 新建会话", b != a)
check("不传 request_id 照常新建", s.start_session(7) not in (a, b))
c = s.start_session(8, request_id="create-1")
check("request_id 按用户区分：别的用户用同一个编号会新建自己的会话", c not in (a, b)
      and s.conn.execute("SELECT user_id FROM sessions WHERE session_id=?", (c,)).fetchone()[0] == 8)
s, clock = setup()
old = s.start_session(7, request_id="r-old")
clock.advance(31 * 60)
again = s.start_session(7, request_id="r-old")
check("重试命中已建会话时，不补结束超时会话（重试不产生副作用）",
      again == old and s.conn.execute("SELECT ended_at FROM sessions WHERE session_id=?", (old,)).fetchone()[0] is None)
check("request_id 为空串 → invalid_value", err(lambda: s.start_session(7, request_id=""))[0] == "invalid_value")
check("request_id 不是字符串 → invalid_value", err(lambda: s.start_session(7, request_id=123))[0] == "invalid_value")
check("request_id 超过 128 字符 → invalid_value", err(lambda: s.start_session(7, request_id="x" * 129))[0] == "invalid_value")


print("list_sessions / get_session")
s, clock = setup()
s1 = s.start_session(7); clock.advance(60)
s2 = s.start_session(7); clock.advance(60)
s.append_message(7, s1, 1, "user", "hi"); s.append_message(7, s1, 1, "assistant", "hello")
s.append_message(7, s1, 2, "user", "comedy?")
s.start_session(8)
ls = s.list_sessions(7)
check("按开始时间从新到旧", [x["session_id"] for x in ls] == [s2, s1])
check("turn_count 是有消息的轮数（2 轮）", ls[1]["turn_count"] == 2 and ls[0]["turn_count"] == 0)
check("字段齐全", set(ls[0]) == {"session_id", "user_id", "started_at", "last_active_at", "ended_at", "turn_count"})
check("不含别人的会话", all(x["user_id"] == 7 for x in ls))
check("get_session 返回同样的结构", s.get_session(7, s1) == ls[1])
check("别人的会话 → session_not_found", err(lambda: s.get_session(8, s1))[0] == "session_not_found")
check("不存在的会话 → session_not_found", err(lambda: s.get_session(7, 999))[0] == "session_not_found")
check("用户不存在 → user_not_found", err(lambda: s.list_sessions(999))[0] == "user_not_found")


print("begin_turn：新请求与轮次分配")
s, clock = setup()
sid = s.start_session(7)
r = s.begin_turn(7, sid, "q1", "fp1")
check("第一个请求：status=new，turn_id=1，attempt=1，response=None",
      r == {"turn_id": 1, "status": "new", "attempt": 1, "response": None})
check("登记为 in_progress", req(s, "q1")["status"] == "in_progress")
check("第二个请求分到 turn_id=2", s.begin_turn(7, sid, "q2", "fp2")["turn_id"] == 2)
s.append_message(7, sid, 5, "user", "旧流程里④自己编的第 5 轮")
check("避开旧流程已用过的编号：下一个是 6", s.begin_turn(7, sid, "q3", "fp3")["turn_id"] == 6)
sid2 = s.start_session(7)
check("每个会话从 1 开始编号", s.begin_turn(7, sid2, "q-other", "fp")["turn_id"] == 1)


print("begin_turn：重复与冲突")
n = n_requests(s)
code, d = err(lambda: s.begin_turn(7, sid, "q1", "fp1"))
check("处理中再来一次 → request_in_progress，stale=false", code == "request_in_progress" and d == {"turn_id": 1, "stale": False})
clock.advance(121)
code, d = err(lambda: s.begin_turn(7, sid, "q1", "fp1"))
check("超过 120 秒仍在处理中 → 仍是 request_in_progress，但 stale=true（不接管）", code == "request_in_progress" and d["stale"] is True)
check("超时后状态和令牌都没变", req(s, "q1")["status"] == "in_progress" and req(s, "q1")["attempt"] == 1)
check("fingerprint 不同 → request_conflict", err(lambda: s.begin_turn(7, sid, "q1", "fp-other"))[0] == "request_conflict")
check("同一 request_id 用在别的会话 → request_conflict", err(lambda: s.begin_turn(7, sid2, "q1", "fp1"))[0] == "request_conflict")
check("别人的会话 → session_not_found", err(lambda: s.begin_turn(8, sid, "z", "fp"))[0] == "session_not_found")
check("fingerprint 为空 → invalid_value", err(lambda: s.begin_turn(7, sid, "z", ""))[0] == "invalid_value")
check("request_id 不合法 → invalid_value", err(lambda: s.begin_turn(7, sid, None, "fp"))[0] == "invalid_value")
check("以上出错都没有新增登记", n_requests(s) == n)
s.end_session(7, sid2)
check("会话已结束时的新请求 → session_ended", err(lambda: s.begin_turn(7, sid2, "late", "fp"))[0] == "session_ended")


print("complete_turn：正常完成与原样恢复")
s, clock = setup()
sid = s.start_session(7)
t = s.begin_turn(7, sid, "q1", "fp1")
code, d = err(lambda: s.complete_turn(7, sid, "q1", 1, RESP))
check("助手消息还没写 → assistant_message_missing", code == "assistant_message_missing" and d == {"turn_id": 1})
check("状态没变，仍是 in_progress", req(s, "q1")["status"] == "in_progress")
s.append_message(7, sid, t["turn_id"], "assistant", "How about Superbad?")
check("写了助手消息后登记完成", s.complete_turn(7, sid, "q1", 1, RESP) == {"duplicate": False})
check("状态为 completed", req(s, "q1")["status"] == "completed")
r = s.begin_turn(7, sid, "q1", "fp1")
check("同一请求再来：status=completed，同一 turn_id，原样返回 response，不重新执行",
      r["status"] == "completed" and r["turn_id"] == 1 and r["response"] == RESP)
check("重复登记相同 response → duplicate=true", s.complete_turn(7, sid, "q1", 1, RESP) == {"duplicate": True})
check("重复登记不同 response → request_conflict", err(lambda: s.complete_turn(7, sid, "q1", 1, {"reply": "x"}))[0] == "request_conflict")
check("保存的 response 没被改", s.begin_turn(7, sid, "q1", "fp1")["response"] == RESP)
check("已完成后报告失败 → request_state_invalid", err(lambda: s.fail_turn(7, sid, "q1", 1, "llm_error"))[0] == "request_state_invalid")
s.end_session(7, sid)
check("会话结束后，已完成的请求仍能取回结果", s.begin_turn(7, sid, "q1", "fp1")["response"] == RESP)


print("complete_turn：参数与状态校验")
s, clock = setup(MemoryConfig(max_response_bytes=200))
sid = s.start_session(7)
s.begin_turn(7, sid, "q1", "fp1"); s.append_message(7, sid, 1, "assistant", "a")
check("response 不是对象（列表）→ invalid_value", err(lambda: s.complete_turn(7, sid, "q1", 1, [1, 2]))[0] == "invalid_value")
check("response 是字符串 → invalid_value", err(lambda: s.complete_turn(7, sid, "q1", 1, "{}"))[0] == "invalid_value")
check("response 含 NaN（不是合法 JSON）→ invalid_value", err(lambda: s.complete_turn(7, sid, "q1", 1, {"x": float("nan")}))[0] == "invalid_value")
check("response 含不能序列化的对象 → invalid_value", err(lambda: s.complete_turn(7, sid, "q1", 1, {"x": object()}))[0] == "invalid_value")
code, d = err(lambda: s.complete_turn(7, sid, "q1", 1, {"x": "长" * 100}))
check("超过大小上限 → response_too_large，details 有 size 和 limit", code == "response_too_large" and d["limit"] == 200)
check("attempt 不对 → stale_attempt", err(lambda: s.complete_turn(7, sid, "q1", 2, {"a": 1}))[0] == "stale_attempt")
check("attempt 不是正整数 → invalid_value", err(lambda: s.complete_turn(7, sid, "q1", 0, {"a": 1}))[0] == "invalid_value")
check("请求不存在 → request_not_found", err(lambda: s.complete_turn(7, sid, "nope", 1, {"a": 1}))[0] == "request_not_found")
check("别人的会话 → session_not_found", err(lambda: s.complete_turn(8, sid, "q1", 1, {"a": 1}))[0] == "session_not_found")
check("以上都没改状态", req(s, "q1")["status"] == "in_progress" and req(s, "q1")["response"] is None)


print("fail_turn：可重试的失败（助手消息未写）")
s, clock = setup()
sid = s.start_session(7)
t = s.begin_turn(7, sid, "q1", "fp1")
s.append_message(7, sid, t["turn_id"], "user", "I like comedies")
p = {"status": "ok", "source_text": "I like comedies", "candidates": [cand()]}
first = s.apply_candidates(7, sid, t["turn_id"], p)
r = s.fail_turn(7, sid, "q1", 1, "llm_timeout")
check("助手消息未写 → failed_retryable，retryable=true", r == {"status": "failed_retryable", "retryable": True})
check("记录了错误码", req(s, "q1")["error_code"] == "llm_timeout")
check("同一令牌重复报告 → 返回已记录的结果", s.fail_turn(7, sid, "q1", 1, "llm_timeout") == r)
r = s.begin_turn(7, sid, "q1", "fp1")
check("重试：status=retry，同一个 turn_id，attempt=2", r == {"turn_id": 1, "status": "retry", "attempt": 2, "response": None})
check("重新登记为 in_progress，错误码清空", req(s, "q1")["status"] == "in_progress" and req(s, "q1")["error_code"] is None)
mem_n = s.conn.execute("SELECT count(*) FROM memories").fetchone()[0]
log_n = s.conn.execute("SELECT count(*) FROM memory_log").fetchone()[0]
check("重试时用户消息再写一次 → duplicate", s.append_message(7, sid, 1, "user", "I like comedies")["duplicate"])
again = s.apply_candidates(7, sid, 1, p)
check("重试时 apply_candidates → duplicate，返回第一次的处理结果（④要求）",
      again["duplicate"] and again["changes"] == first["changes"])
check("重试没有产生新的记忆或日志",
      s.conn.execute("SELECT count(*) FROM memories").fetchone()[0] == mem_n
      and s.conn.execute("SELECT count(*) FROM memory_log").fetchone()[0] == log_n)
s.mark_used(7, [first["changes"][0]["memory_id"]])
check("旧令牌 1 登记完成 → stale_attempt（旧执行者被挡住）", err(lambda: s.complete_turn(7, sid, "q1", 1, RESP))[0] == "stale_attempt")
check("旧令牌 1 报告失败 → stale_attempt", err(lambda: s.fail_turn(7, sid, "q1", 1, "x"))[0] == "stale_attempt")
s.append_message(7, sid, 1, "assistant", "Superbad?")
check("新令牌 2 正常完成", s.complete_turn(7, sid, "q1", 2, RESP) == {"duplicate": False})
check("完成后登记完成时用了旧令牌，按“已完成 + 内容一致”幂等返回",
      s.complete_turn(7, sid, "q1", 1, RESP) == {"duplicate": True})
s2 = s.start_session(7, request_id="c2")
s.begin_turn(7, s2, "q9", "fp9"); s.fail_turn(7, s2, "q9", 1, "llm_timeout")
s.end_session(7, s2)
check("会话已结束后重试 → session_ended", err(lambda: s.begin_turn(7, s2, "q9", "fp9"))[0] == "session_ended")


print("fail_turn：不可重试的失败")
s, clock = setup()
sid = s.start_session(7)
s.begin_turn(7, sid, "q1", "fp1")
r = s.fail_turn(7, sid, "q1", 1, "invalid_input", retryable=False)
check("调用方声明不可重试 → failed，retryable=false", r == {"status": "failed", "retryable": False})
code, d = err(lambda: s.begin_turn(7, sid, "q1", "fp1"))
check("再来 → request_failed，details 带 error_code", code == "request_failed" and d["error_code"] == "invalid_input")
check("登记完成 → request_state_invalid", err(lambda: s.complete_turn(7, sid, "q1", 1, RESP))[0] == "request_state_invalid")
check("retryable 不是布尔 → invalid_value", err(lambda: s.fail_turn(7, sid, "q1", 1, "x", retryable="yes"))[0] == "invalid_value")
check("error_code 为空 → invalid_value", err(lambda: s.fail_turn(7, sid, "q1", 1, ""))[0] == "invalid_value")


print("fail_turn：助手消息已写入（需要恢复）")
s, clock = setup()
sid = s.start_session(7)
s.begin_turn(7, sid, "q1", "fp1")
s.append_message(7, sid, 1, "assistant", "Superbad?")
r = s.fail_turn(7, sid, "q1", 1, "mark_used_failed", retryable=True)
check("即使调用方说可以重试，也是 needs_recovery、retryable=false（不能重跑 LLM）",
      r == {"status": "needs_recovery", "retryable": False})
check("再来 → request_needs_recovery，不放行", err(lambda: s.begin_turn(7, sid, "q1", "fp1"))[0] == "request_needs_recovery")
check("令牌没有增加", req(s, "q1")["attempt"] == 1)


print("进程崩溃：没有调用 fail_turn")
s, clock = setup()
sid = s.start_session(7)
s.begin_turn(7, sid, "crash-a", "fp")                     # 崩溃在助手消息之前
s.begin_turn(7, sid, "crash-b", "fp")
s.append_message(7, sid, 2, "assistant", "已写入")           # 崩溃在助手消息之后
clock.advance(30)
code, d = err(lambda: s.begin_turn(7, sid, "crash-b", "fp"))
check("助手消息已写、没超时 → request_in_progress（执行者可能马上就要完成）", code == "request_in_progress" and d["stale"] is False)
clock.advance(100)
code, d = err(lambda: s.begin_turn(7, sid, "crash-a", "fp"))
check("助手消息未写、超时 → request_in_progress，stale=true，不接管", code == "request_in_progress" and d["stale"] is True)
code, d = err(lambda: s.begin_turn(7, sid, "crash-b", "fp"))
check("助手消息已写、超时 → request_needs_recovery", code == "request_needs_recovery" and d["turn_id"] == 2)
check("两个请求都还是 in_progress、令牌是 1（没有被接管）",
      all(req(s, x)["status"] == "in_progress" and req(s, x)["attempt"] == 1 for x in ("crash-a", "crash-b")))
check("换一个新的 request_id 可以继续对话，分到 turn_id=3", s.begin_turn(7, sid, "next", "fp")["turn_id"] == 3)


print("并发：多个连接同时 begin_turn")
tmp = tempfile.mkdtemp()
def run_parallel(path, n, work):
    results, errors, bar = [None] * n, [], threading.Barrier(n, timeout=10)
    def go(i):
        try: st = MemoryStore(open_db(path))
        except Exception as e:
            errors.append(f"init {e}"); bar.abort(); return
        try:
            bar.wait(); results[i] = work(st, i)
        except threading.BrokenBarrierError: errors.append("barrier")
        except Exception as e: errors.append(f"{type(e).__name__}: {e}")
        finally: st.conn.close()
    ts = [threading.Thread(target=go, args=(i,), daemon=True) for i in range(n)]
    for t in ts: t.start()
    for t in ts: t.join(timeout=30)
    if any(t.is_alive() for t in ts): errors.append("timeout")
    return results, errors
N = 8
path = os.path.join(tmp, "a.db")
s = MemoryStore(open_db(path)); sid = s.start_session(7)
res, errs = run_parallel(path, N, lambda st, i: st.begin_turn(7, sid, f"r{i}", "fp")["turn_id"])
check(f"{N} 个不同请求同时登记：没有报错", errs == [])
check(f"分到 1..{N}，没有重复", sorted(res) == list(range(1, N + 1)))
path = os.path.join(tmp, "b.db")
s = MemoryStore(open_db(path)); sid = s.start_session(7)
res, errs = run_parallel(path, N, lambda st, i: err(lambda: st.begin_turn(7, sid, "same", "fp"))[0])
check(f"同一请求 {N} 个同时到达：没有数据库错误", errs == [])
check(f"只有 1 个放行，其余 {N-1} 个 request_in_progress", res.count(None) == 1 and res.count("request_in_progress") == N - 1)
check("只登记了 1 条", s.conn.execute("SELECT count(*) FROM turn_requests").fetchone()[0] == 1)
path = os.path.join(tmp, "c.db")
MemoryStore(open_db(path)).start_session(7)   # 先建好用户
res, errs = run_parallel(path, N, lambda st, i: st.start_session(7, request_id="create"))
check(f"同一个创建会话请求 {N} 个同时到达：只建了 1 个会话", errs == [] and len(set(res)) == 1
      and MemoryStore(open_db(path)).conn.execute("SELECT count(*) FROM sessions").fetchone()[0] == 2)

print(f"\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
