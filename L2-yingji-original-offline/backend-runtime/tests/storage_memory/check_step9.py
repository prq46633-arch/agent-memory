"""存储与记忆模块 · 第 9 步的测试：旧版数据库升级（④第二轮复审 P1）。

问题：v3 有唯一索引 uq_mem_movie_title（只看片名），v3.1 换成了
uq_mem_movie_title_year（片名 + 年份）。schema.sql 全是 IF NOT EXISTS，
只会补上新索引，不会删旧索引。旧库升级后两个索引同时存在，
写了 Dune 1984 再写 Dune 2021 仍然报 UNIQUE constraint failed。

fixtures/schema_v3_old.sql 是 PR 第一次提交时的 schema.sql 原文件，用来造旧库。
"""
import sys
import pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "src"))  # 仓库根目录下的 src，放在哪里都能跑
import os, sqlite3, tempfile
from storage_memory.db import connect, init_db, migrate, SCHEMA_VERSION, SCHEMA_PATH
from storage_memory.store import MemoryStore

OLD_SCHEMA = (pathlib.Path(__file__).parent / "fixtures" / "schema_v3_old.sql").read_text(encoding="utf-8")

ok = fail = 0
def check(label, cond):
    global ok, fail
    if cond: ok += 1; print("  ok  ", label)
    else:    fail += 1; print("  FAIL", label)

def cand(**kw):
    base = dict(intent="assert", about="self", layer="event", type="movie", value="dune",
                movie_title="Dune", seen="yes", sentiment="like", strength="medium", evidence="x")
    base.update(kw); return base

def indexes(conn):
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index'")}

def make_old_db(path=":memory:"):
    """用旧版 schema 建库，并按旧版的样子写入一些数据。"""
    conn = connect(path)
    conn.executescript(OLD_SCHEMA)
    conn.execute("INSERT INTO users(user_id) VALUES (7)")
    conn.execute("INSERT INTO sessions(user_id) VALUES (7)")
    conn.execute("""INSERT INTO memories(user_id, about, layer, type, value, movie_title, movie_year,
                    seen, sentiment, confidence, source_text, session_id)
                    VALUES (7, 'self', 'event', 'movie', 'dune', 'Dune', 1984, 'yes', 'like', 0.6,
                    'I loved Dune 1984', 1)""")
    conn.execute("""INSERT INTO memories(user_id, about, layer, type, value,
                    seen, sentiment, confidence, source_text, session_id)
                    VALUES (7, 'self', 'long', 'genre', 'sci-fi', 'unknown', 'like', 0.8,
                    'I love sci-fi', 1)""")
    conn.commit()
    return conn

def snapshot(conn):
    return [tuple(r) for r in conn.execute("SELECT * FROM memories ORDER BY memory_id")]

def insert_dune_2021(conn):
    conn.execute("""INSERT INTO memories(user_id, about, layer, type, value, movie_title, movie_year,
                    seen, sentiment, confidence, session_id)
                    VALUES (7, 'self', 'event', 'movie', 'dune', 'Dune', 2021, 'no', 'want', 0.6, 1)""")


print("先复现：只执行新版 schema.sql、不做迁移")
c = make_old_db()
c.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
check("新旧两个索引同时存在", {"uq_mem_movie_title", "uq_mem_movie_title_year"} <= indexes(c))
try:
    insert_dune_2021(c); reproduced = False
except sqlite3.IntegrityError as e:
    reproduced = "UNIQUE" in str(e)
check("写入 Dune 2021 报 UNIQUE constraint failed（与④复现一致）", reproduced)
check("旧库没有版本号（user_version = 0）", c.execute("PRAGMA user_version").fetchone()[0] == 0)


print("旧库 → init_db 升级")
c = make_old_db()
before = snapshot(c)
init_db(c)
idx = indexes(c)
check("旧索引 uq_mem_movie_title 已删除", "uq_mem_movie_title" not in idx)
check("新索引 uq_mem_movie_title_year 存在", "uq_mem_movie_title_year" in idx)
check("另外两个唯一索引还在", {"uq_mem_nonmovie", "uq_mem_movie_id"} <= idx)
check(f"版本号写成 {SCHEMA_VERSION}", c.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION)
check("已有记忆一条不少、一个字段都没变", snapshot(c) == before)
check("用户和会话还在", c.execute("SELECT count(*) FROM users").fetchone()[0] == 1
      and c.execute("SELECT count(*) FROM sessions").fetchone()[0] == 1)
check("补上了旧库没有的表（processed_turns）",
      c.execute("SELECT 1 FROM sqlite_master WHERE name = 'processed_turns'").fetchone() is not None)


print("升级后通过正式接口写入同名不同年份的电影")
s = MemoryStore(c)
sid = s.start_session(7)
r = s.apply_candidates(7, sid, 1, {"status": "ok", "source_text": "I want to see Dune 2021",
                                   "candidates": [cand(movie_year=2021, seen="no", sentiment="want")]})
check("Dune 2021 写入成功，是新增", [x["op"] for x in r["changes"]] == ["add"])
rows = c.execute("""SELECT movie_year, sentiment FROM memories
                    WHERE type = 'movie' AND status = 'active' ORDER BY movie_year""").fetchall()
check("库里有两部 Dune：1984 喜欢、2021 想看", [tuple(x) for x in rows] == [(1984, "like"), (2021, "want")])
r = s.apply_candidates(7, sid, 2, {"status": "ok", "source_text": "Dune 1984 is great",
                                   "candidates": [cand(movie_year=1984, strength="strong")]})
check("再提 Dune 1984 是强化旧库里那条，不是新增", [x["op"] for x in r["changes"]] == ["reinforce"])
check("仍然只有两条电影记忆",
      c.execute("SELECT count(*) FROM memories WHERE type = 'movie' AND status = 'active'").fetchone()[0] == 2)


print("新索引仍然兜底：同一年份不能有两条")
try:
    insert_dune_2021(c); blocked = False
except sqlite3.IntegrityError:
    blocked = True
check("绕过接口直接插第二条 Dune 2021 被唯一索引拦下", blocked)


print("重复执行安全")
before = (snapshot(c), indexes(c))
init_db(c); init_db(c); migrate(c)
check("再跑 3 次不报错，数据和索引都不变", (snapshot(c), indexes(c)) == before)


print("事务保护：新索引不存在时不删旧索引")
c = make_old_db()   # 只有旧 schema，没执行新 schema，新索引不存在
before = snapshot(c)
try:
    migrate(c); raised = False
except RuntimeError as e:
    raised = "升级中止" in str(e)
check("迁移报错中止", raised)
check("旧索引还在（没有出现“一个片名唯一约束都没有”的状态）", "uq_mem_movie_title" in indexes(c))
check("版本号没改", c.execute("PRAGMA user_version").fetchone()[0] == 0)
check("数据没变", snapshot(c) == before)
check("事务已结束，连接可以继续用", not c.in_transaction)


print("真实文件：关掉连接再打开")
tmp = tempfile.mkdtemp()
path = os.path.join(tmp, "old.db")
make_old_db(path).close()
c = connect(path); init_db(c); c.close()
c = connect(path)
check("重新打开后旧索引仍不存在", "uq_mem_movie_title" not in indexes(c))
check("重新打开后版本号仍是新版本", c.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION)
insert_dune_2021(c)
check("文件库里也能写入 Dune 2021", c.execute("SELECT count(*) FROM memories WHERE value = 'dune'").fetchone()[0] == 2)
c.close()


print("v3.1 → v3.2：请求登记（④要求的旧 Schema 兼容性测试）")
# fixtures/schema_v3_1_old.sql 是 PR #2 合并后 main 上的 schema.sql 原文件（user_version = 2）
V31 = (pathlib.Path(__file__).parent / "fixtures" / "schema_v3_1_old.sql").read_text(encoding="utf-8")
def make_v31_db(path=":memory:"):
    conn = connect(path)
    conn.executescript(V31)
    conn.execute("PRAGMA user_version = 2")
    conn.execute("INSERT INTO users(user_id) VALUES (7)")
    conn.execute("INSERT INTO sessions(user_id) VALUES (7)")
    conn.execute("""INSERT INTO memories(user_id, about, layer, type, value, seen, sentiment,
                    confidence, source_text, session_id)
                    VALUES (7, 'self', 'long', 'genre', 'sci-fi', 'unknown', 'like', 0.8, 'I love sci-fi', 1)""")
    conn.execute("INSERT INTO messages(session_id, turn_id, role, text) VALUES (1, 1, 'user', 'I love sci-fi')")
    conn.execute("INSERT INTO processed_turns(session_id, turn_id, source_text, result) VALUES (1, 1, 'I love sci-fi', '{}')")
    conn.commit()
    return conn
def table_dump(conn, t):
    return [tuple(r) for r in conn.execute(f"SELECT * FROM {t} ORDER BY rowid")]

c = make_v31_db()
check("旧库确实是 v3.1：没有 turn_requests 表、会话表没有 create_request_id",
      "turn_requests" not in {r[0] for r in c.execute("SELECT name FROM sqlite_master")}
      and "create_request_id" not in {r[1] for r in c.execute("PRAGMA table_info(sessions)")})
before = {t: table_dump(c, t) for t in ("users", "memories", "messages", "processed_turns")}
sess_before = table_dump(c, "sessions")
init_db(c)
check(f"升级后版本号是 {SCHEMA_VERSION}", c.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION)
check("新增了 turn_requests 表", "turn_requests" in {r[0] for r in c.execute("SELECT name FROM sqlite_master")})
check("会话表补上了 create_request_id 列", "create_request_id" in {r[1] for r in c.execute("PRAGMA table_info(sessions)")})
check("建好了唯一索引 uq_sessions_create_request", "uq_sessions_create_request" in indexes(c))
check("用户、记忆、消息、已处理轮次一行不少、一个字段不变",
      all(table_dump(c, t) == before[t] for t in before))
check("已有会话原有字段不变，新列为空",
      [r[:-1] for r in table_dump(c, "sessions")] == sess_before and all(r[-1] is None for r in table_dump(c, "sessions")))
before = ({t: table_dump(c, t) for t in ("sessions", "memories", "messages")}, indexes(c))
init_db(c); init_db(c); migrate(c)
check("再升级 3 次不报错，数据和索引不变",
      ({t: table_dump(c, t) for t in ("sessions", "memories", "messages")}, indexes(c)) == before)
s = MemoryStore(c)
check("升级后旧会话可以继续用：begin_turn 避开已用的第 1 轮，分到第 2 轮",
      s.begin_turn(7, 1, "q1", "fp")["turn_id"] == 2)
new = s.start_session(7, request_id="create-1")
check("升级后 start_session(request_id) 幂等", s.start_session(7, request_id="create-1") == new)
check("升级后旧接口照常工作（检索、列会话）",
      len(s.get_all_memories(7, 1)) == 1 and len(s.list_sessions(7)) == 2)
c = make_v31_db()
c.execute("INSERT INTO sessions(user_id) VALUES (7)"); c.commit()
init_db(c)
check("多个旧会话升级后，create_request_id 都为空也不违反唯一索引（部分索引只管非空）",
      c.execute("SELECT count(*) FROM sessions WHERE create_request_id IS NULL").fetchone()[0] == 2)

print("v3（最早的旧库）一步升级到 v3.2")
c = make_old_db()
init_db(c)
check("旧片名索引删了、请求登记的表和列都有了",
      "uq_mem_movie_title" not in indexes(c) and "uq_sessions_create_request" in indexes(c)
      and "create_request_id" in {r[1] for r in c.execute("PRAGMA table_info(sessions)")})

print("全新数据库")
c = connect(); init_db(c)
check("新库直接是新版本", c.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION)
check("新库没有旧索引", "uq_mem_movie_title" not in indexes(c))

print(f"\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
