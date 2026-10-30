PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(id, user_id)
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL REFERENCES users(id),
    session_id TEXT,
    kind TEXT NOT NULL CHECK(kind IN ('preference', 'temporary', 'watched', 'feedback')),
    content TEXT NOT NULL,
    source_message_id INTEGER REFERENCES messages(id),
    source_type TEXT NOT NULL DEFAULT 'manual' CHECK(source_type IN ('manual','dialogue')),
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','superseded','expired','deleted')),
    expires_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(session_id, user_id) REFERENCES sessions(id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_memory_user_status ON memories(user_id, status);
