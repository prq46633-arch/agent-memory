# 存储与记忆模块（storage_memory）

负责人：①。面向对话推荐的记忆机制：三层记忆（短期 / 长期 / 事件）、强化、态度改变、衰减、遗忘、升级，以及相关记忆的 Top-K 检索。

只依赖 Python 标准库（sqlite3），Python 3.10 以上。

## 位置

| 路径 | 内容 |
|---|---|
| `src/storage_memory/` | 代码。对外只用 `store.py` 里的 `MemoryStore` |
| `tests/storage_memory/` | 测试 |
| `docs/storage_memory/` | 设计文档（本目录） |

## 用法

```python
from storage_memory.db import open_db
from storage_memory.store import MemoryStore, MemoryStoreError

store = MemoryStore(open_db("memory.db"))
sid = store.start_session(user_id=7)
store.apply_candidates(7, sid, 1, payload)        # payload 是③的输出，原样传入
store.end_session(7, sid)
```

每个请求新建一个连接（`open_db` 一次），不要在多个线程之间共用。

`open_db` 会自动把旧版数据库升级到当前表结构（版本号记在 SQLite 的 `user_version` 里），已有记忆全部保留。旧库不用删，也不用手动处理。升级过程有事务保护，重复执行安全；已是最新版本时直接跳过，不占写锁。

运行时需要让 Python 找到 `src/`：在仓库根目录执行 `set PYTHONPATH=src`（Windows）或 `export PYTHONPATH=src`（Mac/Linux）。

## 测试

```bash
pytest tests/storage_memory                 # 和其他模块一起用 pytest 跑
python tests/storage_memory/run_all.py      # 不装 pytest 也能跑
```

## 文档

| 文件 | 内容 |
|---|---|
| 04 标注规则 | 从阅读对话中得到的发现，以及它们落在了哪里 |
| 05 对话阅读笔记 | 精读 6 段对话的笔记 |
| 06 记忆表设计 | 表结构和字段的依据 |
| 07 Candidate 协议 | ③交给存储模块的候选记忆格式 |
| 08 接口说明 | 所有接口的输入、输出、错误码 |
| 09 记忆规则说明 | 十条记忆规则、打分公式、参数表 |

`src/storage_memory/schema.sql` 是建表脚本；电影库不在这里，在数据同学的 `redial.db` 里。
