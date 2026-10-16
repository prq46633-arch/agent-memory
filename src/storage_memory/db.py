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


def init_db(conn: sqlite3.Connection) -> None:
    """按 schema.sql 建表。脚本里全是 IF NOT EXISTS，重复执行不会报错。"""
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.commit()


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
