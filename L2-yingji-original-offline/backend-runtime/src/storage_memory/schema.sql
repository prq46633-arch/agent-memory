-- 存储与记忆模块 · 表结构 v3.2（对应 06《记忆表设计》第三版、08《接口说明》v0.14）
-- 全部使用 IF NOT EXISTS，重复执行不会报错
-- 时间统一用 UTC 的 ISO 字符串，如 2026-10-11T08:30:00Z

PRAGMA foreign_keys = ON;

-- ============ 用户 ============
CREATE TABLE IF NOT EXISTS users (
    user_id     INTEGER PRIMARY KEY,
    name        TEXT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- ============ 会话 ============
-- 一次完整的对话。ended_at 为空表示还没结束。
-- last_active_at 用于“30 分钟无活动，下次开始时补结束”。
CREATE TABLE IF NOT EXISTS sessions (
    session_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL REFERENCES users(user_id),
    started_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    last_active_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    ended_at        TEXT,
    -- 创建会话的请求编号（④传入，可为空）。同一用户同一编号重试时返回已建的会话。
    -- 唯一索引 uq_sessions_create_request 不在这里建：旧库没有这一列，
    -- 建索引必须在 db.migrate() 补上这一列之后，所以放在 migrate 里。
    create_request_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id, started_at);

-- 电影库不在这里：它在数据同学的 redial.db 里（movies 表），是另一个数据库文件。
-- 所以记忆表的 movie_id 只是一个普通整数，含义是 redial.db 里 movies 表的编号，
-- 不加外键：SQLite 的外键只能指向同一个文件里的表，加了的话，
-- 每次匹配到电影编号写入都会失败。也不在这里另建一张 movies 表，免得项目里有两份电影库。

-- ============ 记忆表：记忆的当前状态 ============
CREATE TABLE IF NOT EXISTS memories (
    memory_id    INTEGER PRIMARY KEY AUTOINCREMENT,

    -- 身份：这条记忆是谁的
    user_id      INTEGER NOT NULL REFERENCES users(user_id),
    about        TEXT NOT NULL DEFAULT 'self'
                 CHECK (about IN ('self', 'partner', 'child', 'friend', 'family', 'other')),

    -- 内容：记的是什么
    layer        TEXT NOT NULL CHECK (layer IN ('short', 'long', 'event')),
    type         TEXT NOT NULL CHECK (type IN
                 ('genre', 'style', 'actor', 'director', 'movie', 'context', 'constraint', 'trait')),
    value        TEXT NOT NULL,          -- 标准化后的内容；电影类是标准化后的片名
    movie_id     INTEGER,               -- redial.db 里 movies 表的编号；非电影类、或没匹配上时为 NULL
    movie_title  TEXT,                   -- 用户说的片名原文（仅电影类）
    movie_year   INTEGER,                -- 用户说了年份才有（仅电影类）
    seen         TEXT NOT NULL DEFAULT 'unknown' CHECK (seen IN ('yes', 'no', 'unknown')),
    sentiment    TEXT NOT NULL CHECK (sentiment IN ('like', 'dislike', 'want', 'neutral')),

    -- 强度与状态
    confidence   REAL NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    status       TEXT NOT NULL DEFAULT 'active'
                 CHECK (status IN ('active', 'expired', 'forgotten', 'deleted')),

    -- 溯源
    source_text  TEXT,                   -- 依据的用户原话
    session_id   INTEGER REFERENCES sessions(session_id),   -- 创建时所在会话

    -- 时间
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    last_used_at TEXT
);

-- “同一条记忆”的规则（06 第三部分第 6 条），在数据库层面兜底：
-- 只对 status='active' 的记忆生效，已过期、遗忘、删除的不算。
-- 非电影类：user + about + layer + type + value
CREATE UNIQUE INDEX IF NOT EXISTS uq_mem_nonmovie
    ON memories(user_id, about, layer, type, value)
    WHERE status = 'active' AND type <> 'movie';
-- 电影类，已匹配到电影库：user + about + layer + movie_id
CREATE UNIQUE INDEX IF NOT EXISTS uq_mem_movie_id
    ON memories(user_id, about, layer, movie_id)
    WHERE status = 'active' AND type = 'movie' AND movie_id IS NOT NULL;
-- 电影类，没匹配上：用标准化后的片名 + 年份（年份为空记为 0）。
-- 只看片名的话，Dune（1984）和 Dune（2021）会被当成同一部。
-- 用 COALESCE 是因为 SQLite 的唯一索引认为两个 NULL 互不相等，
-- 直接写 movie_year 的话，两条“没说年份”的同名记忆会被放进来。
CREATE UNIQUE INDEX IF NOT EXISTS uq_mem_movie_title_year
    ON memories(user_id, about, layer, value, COALESCE(movie_year, 0))
    WHERE status = 'active' AND type = 'movie' AND movie_id IS NULL;

-- 查询用的索引（06 第三部分第 7 条）
CREATE INDEX IF NOT EXISTS idx_mem_user_status_layer ON memories(user_id, status, layer);
CREATE INDEX IF NOT EXISTS idx_mem_user_movie        ON memories(user_id, movie_id);
-- 升级规则要统计“同一内容在几次不同会话中作为短期出现”，包含已过期的记录
CREATE INDEX IF NOT EXISTS idx_mem_promote
    ON memories(user_id, about, type, value, layer, session_id);

-- ============ 日志表：记忆的每一次变化 ============
-- before_json / after_json 存整条记忆的快照；接口返回时再算出差异。
-- mark_used（只改最近使用时间）不写日志。
CREATE TABLE IF NOT EXISTS memory_log (
    log_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    memory_id   INTEGER NOT NULL REFERENCES memories(memory_id),
    session_id  INTEGER REFERENCES sessions(session_id),
    op          TEXT NOT NULL CHECK (op IN
                ('add', 'reinforce', 'update', 'promote', 'decay', 'expire', 'forget', 'delete')),
    before_json TEXT,                    -- 新增时为 NULL
    after_json  TEXT,
    reason      TEXT,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);
CREATE INDEX IF NOT EXISTS idx_log_memory  ON memory_log(memory_id, log_id);
CREATE INDEX IF NOT EXISTS idx_log_session ON memory_log(session_id, log_id);

-- ============ 聊天记录（08 第四（补）部分） ============
-- meta：助手消息存当轮的策略和推荐结果，结构由④定，存储模块只原样存取。
CREATE TABLE IF NOT EXISTS messages (
    message_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  INTEGER NOT NULL REFERENCES sessions(session_id),
    turn_id     INTEGER NOT NULL CHECK (turn_id > 0),
    role        TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    text        TEXT NOT NULL,
    meta        TEXT,                    -- JSON 文本或 NULL
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    UNIQUE (session_id, turn_id, role)   -- 同一轮同一角色只能有一条
);

-- ============ 已处理的轮次（08 第四部分“重复请求”） ============
-- 防止网络超时重试造成同一轮被写入两次。
CREATE TABLE IF NOT EXISTS processed_turns (
    session_id   INTEGER NOT NULL REFERENCES sessions(session_id),
    turn_id      INTEGER NOT NULL CHECK (turn_id > 0),
    source_text  TEXT,                   -- 用来区分“重试”和“编号冲突”
    result       TEXT NOT NULL,          -- 第一次处理的返回结果（JSON）
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    PRIMARY KEY (session_id, turn_id)
);

-- ============ 请求登记（08 第十二部分，v3.2 新增） ============
-- 一次 HTTP 聊天请求对应一行。用来做整轮幂等：分配轮次编号、记录执行状态、
-- 保存已完成请求的响应，重试时原样返回，不重新调用 LLM。
-- status：
--   in_progress      正在执行（attempt 是当前执行者的令牌）
--   completed        已完成，response 是最终响应
--   failed_retryable 执行者报告失败，且助手消息还没写，可以用同一个 request_id 重试
--   failed           执行者报告失败，声明不可重试
--   needs_recovery   执行者报告失败时助手消息已经写入，不能重跑 LLM，等待以后的恢复机制
CREATE TABLE IF NOT EXISTS turn_requests (
    user_id            INTEGER NOT NULL REFERENCES users(user_id),
    request_id         TEXT NOT NULL,
    session_id         INTEGER NOT NULL REFERENCES sessions(session_id),
    turn_id            INTEGER NOT NULL CHECK (turn_id > 0),
    fingerprint        TEXT NOT NULL,          -- ④计算，存储层只比较
    status             TEXT NOT NULL CHECK (status IN
                       ('in_progress', 'completed', 'failed_retryable', 'failed', 'needs_recovery')),
    attempt            INTEGER NOT NULL DEFAULT 1 CHECK (attempt > 0),
    response           TEXT,                   -- JSON 对象，原样存取
    error_code         TEXT,
    created_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL,
    attempt_started_at TEXT NOT NULL,          -- 本次执行开始时间，用来判断是否超时（stale）
    PRIMARY KEY (user_id, request_id),
    UNIQUE (session_id, turn_id)               -- 兜底：同一会话的轮次编号不会重复分配
);
