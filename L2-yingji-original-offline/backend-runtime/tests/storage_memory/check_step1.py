"""存储与记忆模块 · 第 1 步的测试：配置自检、建库、时间格式、事务回滚。"""
import sys, sqlite3, re
import pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "src"))  # 仓库根目录下的 src，放在哪里都能跑
from storage_memory.config import MemoryConfig, DEFAULT_CONFIG
from storage_memory.db import open_db, transaction, utc_now

ok = fail = 0
def check(label, cond):
    global ok, fail
    if cond: ok += 1; print("  ok  ", label)
    else:    fail += 1; print("  FAIL", label)

print("配置")
check("默认配置能构造", DEFAULT_CONFIG.default_k == 10)
check("strong 初值 0.8", DEFAULT_CONFIG.initial_confidence["strong"] == 0.8)
check("权重加起来是 1", abs(DEFAULT_CONFIG.w_relevance + DEFAULT_CONFIG.w_confidence + DEFAULT_CONFIG.w_recency - 1) < 1e-9)
check("默认只衰减不遗忘", DEFAULT_CONFIG.decay_enabled and not DEFAULT_CONFIG.forget_enabled)
def bad(f):
    """f 抛异常才算通过。"""
    try: f(); return False
    except Exception: return True
check("改配置会报错（frozen）", bad(lambda: setattr(DEFAULT_CONFIG, "default_k", 5)))
check("gamma=1.5 被拦住", bad(lambda: MemoryConfig(decay_gamma=1.5)))
check("alpha=0 被拦住", bad(lambda: MemoryConfig(reinforce_alpha=0)))
check("k=0 被拦住", bad(lambda: MemoryConfig(default_k=0)))
check("能改出实验用的配置", MemoryConfig(default_k=20, decay_gamma=0.9).default_k == 20)

print("时间")
check("格式是 2026-10-15T08:30:00Z", re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", utc_now()) is not None)

print("建库")
conn = open_db()
names = {r[0] for r in conn.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'")}
check("七张表都在（电影库在 redial.db，不在这里；turn_requests 为 v3.2 新增）",
      names == {"users","sessions","memories","memory_log","messages","processed_turns","turn_requests"})
from storage_memory.db import init_db
init_db(conn); check("重复建表不报错", True)
check("外键已打开", conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1)
conn.execute("insert into users(user_id,name) values(1,'a')")
row = conn.execute("select * from users where user_id=1").fetchone()
check("能按列名取值", row["name"] == "a")

print("事务")
conn.commit()
try:
    with transaction(conn):
        conn.execute("insert into users(user_id,name) values(2,'b')")
        conn.execute("insert into sessions(user_id) values(999)")   # 外键错，整笔撤回
except sqlite3.IntegrityError:
    pass
check("出错后整笔撤回，2 号用户没进去", conn.execute("select count(*) from users where user_id=2").fetchone()[0] == 0)
with transaction(conn):
    conn.execute("insert into users(user_id,name) values(3,'c')")
check("成功时提交了", conn.execute("select count(*) from users where user_id=3").fetchone()[0] == 1)

print(f"\n通过 {ok}，失败 {fail}")
sys.exit(1 if fail else 0)
