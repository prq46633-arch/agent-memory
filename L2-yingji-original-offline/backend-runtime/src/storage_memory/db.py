"""数据库连接、建表、事务。

这一层只管“怎么和 SQLite 打交道”，不含任何记忆规则。
规则在 rules.py，对外接口在 store.py。
"""

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def utc_now() -> str:
    """统一的时间格式：2026-10-15T08:30:00Z（08 第一部分约定）。

    全项目只用这一个函数取时间，不要各处 datetime.now()：
    1. 本地时间和 UTC 混用，排序会错；
    2. 测试时只要替换这一个函数，就能伪造时间。
    """
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(db_path: str = ":memory:") -> sqlite3.Connection:
    """新建一个连接。

    每个请求新建一个连接，不要全局共用一个：SQLite 的连接默认只能在创建它的
    线程里使用，而 Web 服务是多线程的（08 第七部分已写明）。
    """
    # isolation_level=None：关掉 Python 自动开事务的行为，事务由 transaction() 明确控制。
    # timeout=5：另一个连接正在写时，最多等 5 秒，而不是立刻报“database is locked”。
    conn = sqlite3.connect(db_path, isolation_level=None, timeout=5)
    # 查询结果可以按列名取，conn.execute(...).fetchone()["user_id"]，
    # 比按下标取不容易错位。
    conn.row_factory = sqlite3.Row
    # SQLite 默认不检查外键，必须每个连接单独打开。
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


#: 表结构版本号，存在 SQLite 文件头的 user_version 里。
#: 0 = 没有记录版本的旧库（v3 及以前），2 = v3.1，3 = 当前版本（v3.2，请求登记）。
SCHEMA_VERSION = 3

#: 旧版（v3）的电影唯一索引：只看片名，不看年份。
#: 它会把 Dune（1984）和 Dune（2021）当成同一部，升级时必须删掉。
_OLD_MOVIE_TITLE_INDEX = "uq_mem_movie_title"
_NEW_MOVIE_TITLE_INDEX = "uq_mem_movie_title_year"


def init_db(conn: sqlite3.Connection) -> None:
    """按 schema.sql 建表，再把旧版数据库升级到当前版本。

    schema.sql 里全是 IF NOT EXISTS，只会补上缺的表和索引，不会删除旧的东西。
    所以从旧版升级时，旧索引要靠 migrate() 明确删掉（④第二轮复审发现）。
    新库和旧库都走这一个入口，重复执行不会报错。
    """
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.commit()
    migrate(conn)


def _index_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = ?", (name,)
    ).fetchone()
    return row is not None


def migrate(conn: sqlite3.Connection) -> None:
    """把旧版数据库升级到 SCHEMA_VERSION，保留全部已有数据。

    v3 → v3.1：删除旧索引 uq_mem_movie_title。新索引 uq_mem_movie_title_year
    由 schema.sql 建好；新索引比旧索引多了年份这一列，所以旧库里已有的数据
    一定满足新索引，建索引不会失败，也不需要改动任何一行数据。

    三条保证：
    1. 事务保护：检查、删除、写版本号在同一个事务里，中途出错全部撤回，
       旧索引还在，数据库仍是完整的旧版本。
    2. 先确认新索引已经存在，再删旧索引。顺序反过来的话，中间会有一段时间
       数据库里没有任何片名唯一约束。
    3. 重复执行安全：已经是新版本就直接返回；DROP 用 IF EXISTS。

    v3.1 → v3.2：sessions 表补一列 create_request_id，并建唯一索引
    uq_sessions_create_request。新表 turn_requests 由 schema.sql 建好（IF NOT EXISTS，
    对旧库同样生效）。加列只是在表结构里多一列，已有的行这一列为空，数据不动。
    """
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version >= SCHEMA_VERSION and not _index_exists(conn, _OLD_MOVIE_TITLE_INDEX):
        return  # 已是最新版本，不拿写锁，避免每个请求开连接时都排队

    with transaction(conn):
        # ---- v3 → v3.1：删旧的片名唯一索引
        if _index_exists(conn, _OLD_MOVIE_TITLE_INDEX):
            if not _index_exists(conn, _NEW_MOVIE_TITLE_INDEX):
                raise RuntimeError(
                    f"升级中止：新索引 {_NEW_MOVIE_TITLE_INDEX} 不存在，"
                    f"旧索引 {_OLD_MOVIE_TITLE_INDEX} 保留，数据未改动")
            conn.execute(f"DROP INDEX IF EXISTS {_OLD_MOVIE_TITLE_INDEX}")
        elif not _index_exists(conn, _NEW_MOVIE_TITLE_INDEX):
            raise RuntimeError(f"升级中止：新索引 {_NEW_MOVIE_TITLE_INDEX} 不存在，数据未改动")

        # ---- v3.1 → v3.2：会话表补 create_request_id（先查列是否已存在，重复执行安全）
        cols = {r[1] for r in conn.execute("PRAGMA table_info(sessions)")}
        if "create_request_id" not in cols:
            conn.execute("ALTER TABLE sessions ADD COLUMN create_request_id TEXT")
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_sessions_create_request"
            " ON sessions(user_id, create_request_id) WHERE create_request_id IS NOT NULL")
        if not _index_exists(conn, "uq_sessions_create_request") or \
                conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'turn_requests'").fetchone() is None:
            raise RuntimeError("升级中止：请求登记相关的表或索引没有建好，数据未改动")

        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def open_db(db_path: str = ":memory:") -> sqlite3.Connection:
    """连接 + 建表，一步到位。"""
    conn = connect(db_path)
    init_db(conn)
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection):
    """把一组操作放进同一个事务：要么全成功，要么全撤回。

    用法：
        with transaction(conn):
            ...一堆写操作...

    为什么需要它（08 第四部分）：
    apply_candidates 一次要改好几条记忆、写好几条日志。如果中途出错只写了一半，
    库里就会留下自相矛盾的数据（比如改了记忆但没写日志）。事务保证不会出现半截状态。

    判断“这一轮处理过没有”和“写入”也必须在同一个事务里，否则两个并发请求
    可能同时通过检查，于是同一轮被写了两次。

    为什么用 BEGIN IMMEDIATE：默认的事务要到第一次写入时才去拿写锁。两个请求会
    同时读到“这一轮没处理过”，再同时去写，后一个只能撞上唯一索引报错（④审查时
    发现：8 个并发的重复请求里 7 个报了 IntegrityError）。IMMEDIATE 在事务一开始
    就拿写锁，后来的请求排队等，等到时前一个已经写完，它查到“处理过”，
    就按重复请求正常返回 duplicate=true。
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")
