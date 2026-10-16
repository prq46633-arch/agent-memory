"""存储与记忆模块 · 第 8 步的测试：多个连接同时写（④审查建议）。

真实部署时 FastAPI 是多线程的，每个请求一个连接。这里用一个真实的数据库文件、
多个线程同时发请求，看幂等和数据正确性在并发下是否还成立。
"""
import sys
import pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "src"))  # 仓库根目录下的 src，放在哪里都能跑
import os, tempfile, threading
from storage_memory.db import open_db
from storage_memory.store import MemoryStore

ok = fail = 0
def check(label, cond):
    global ok, fail
    if cond: ok += 1; print("  ok  ", label)
    else:    fail += 1; print("  FAIL", label)

def cand(**kw):
    base = dict(intent="assert", about="self", layer="long", type="genre", value="sci-fi",
                seen="unknown", sentiment="like", strength="medium", evidence="x")
    base.update(kw); return base

def run_parallel(n, work):
    """n 个线程，各自开一个连接，在同一时刻开始执行 work(store, i)。"""
    results, errors, bar = [None] * n, [], threading.Barrier(n)
    def go(i):
        st = MemoryStore(open_db(PATH))
        bar.wait()
        try: results[i] = work(st, i)
        except Exception as e: errors.append(f"{type(e).__name__}: {e}")
        finally: st.conn.close()
    ts = [threading.Thread(target=go, args=(i,)) for i in range(n)]
    [t.start() for t in ts]; [t.join() for t in ts]
    return results, errors

N = 8
tmp = tempfile.mkdtemp()

print(f"同一轮（同一个 turn_id）被 {N} 个请求同时提交")
PATH = os.path.join(tmp, "a.db")
s = MemoryStore(open_db(PATH)); sid = s.start_session(7)
p = {"status": "ok", "source_text": "I love sci-fi", "candidates": [cand()]}
res, err = run_parallel(N, lambda st, i: st.apply_candidates(7, sid, 1, p)["duplicate"])
check(f"没有报错（原来 {N} 个里有 {N-1} 个报 IntegrityError）", err == [])
check("只有 1 个真正写入", res.count(False) == 1)
check(f"其余 {N-1} 个都按重复请求返回", res.count(True) == N - 1)
c = s.conn
check("库里只有 1 条记忆，置信度 0.6（没被重复强化）",
      [r[0] for r in c.execute("SELECT confidence FROM memories")] == [0.6])
check("只写了 1 条日志", c.execute("SELECT count(*) FROM memory_log").fetchone()[0] == 1)
check("processed_turns 只有 1 条", c.execute("SELECT count(*) FROM processed_turns").fetchone()[0] == 1)

print(f"同一会话里 {N} 个不同的轮次同时提交同一句话")
PATH = os.path.join(tmp, "b.db")
s = MemoryStore(open_db(PATH)); sid = s.start_session(7)
res, err = run_parallel(N, lambda st, i: st.apply_candidates(
    7, sid, i + 1, {"status": "ok", "source_text": f"I love sci-fi #{i}", "candidates": [cand()]})["changes"][0]["op"])
check("没有报错", err == [])
check(f"1 次新增、{N-1} 次强化", sorted(res) == ["add"] + ["reinforce"] * (N - 1))
conf = 0.6
for _ in range(N - 1): conf = conf + (1 - conf) * 0.3
got = s.conn.execute("SELECT confidence FROM memories").fetchone()[0]
check(f"置信度 = 0.6 连续强化 {N-1} 次 = {conf:.4f}（没有丢更新）", abs(got - conf) < 1e-9)
check(f"日志 {N} 条", s.conn.execute("SELECT count(*) FROM memory_log").fetchone()[0] == N)

print(f"同一条消息被 {N} 个请求同时写入 messages")
PATH = os.path.join(tmp, "c.db")
s = MemoryStore(open_db(PATH)); sid = s.start_session(7)
res, err = run_parallel(N, lambda st, i: st.append_message(sid, 1, "user", "hi")["duplicate"])
check("没有报错", err == [])
check("只写入 1 条，其余返回重复", res.count(False) == 1 and res.count(True) == N - 1)
check("messages 表里只有 1 条", s.conn.execute("SELECT count(*) FROM messages").fetchone()[0] == 1)

print(f"\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
