"""Consistent backup and row checks for a local policy-only service restart."""
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

PROJECT = Path(__file__).resolve().parents[1]
OUT = PROJECT / 'outputs/subject_policy_fix_20261030'
DB = PROJECT / 'local-real/deepseek-run/memories.db'
TABLES = ('users', 'sessions', 'memories', 'memory_log', 'messages', 'processed_turns', 'turn_requests', 'sqlite_sequence')


def read_only(path):
    conn = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def digest(conn):
    result = {}
    for table in TABLES:
        data = [dict(r) for r in conn.execute(f'SELECT * FROM {table} ORDER BY rowid')]
        result[table] = {'rows': len(data), 'sha256': hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()}
    return result


def main(action, label=''):
    global OUT
    if label:
        if not label.isascii() or not label.replace('-', '').isalnum():
            raise ValueError('invalid_rollout_label')
        OUT = OUT / label
    OUT.mkdir(parents=True, exist_ok=True)
    with read_only(DB) as source:
        if action == 'before':
            pending = source.execute("SELECT count(*) FROM turn_requests WHERE status='in_progress'").fetchone()[0]
            if pending:
                raise RuntimeError('active_requests_do_not_restart')
            backup = OUT / 'before-restart.db'
            if backup.exists():
                raise RuntimeError('existing_backup_requires_review')
            target = sqlite3.connect(backup)
            try:
                source.backup(target)
                target.row_factory = sqlite3.Row
                state = digest(target)
            finally:
                target.close()
            (OUT / 'before-restart.json').write_text(json.dumps(state, indent=2), encoding='utf8')
            print(json.dumps({'backup': 'created', 'in_progress': pending, 'counts': {k: v['rows'] for k, v in state.items()}}))
        elif action == 'after':
            before = json.loads((OUT / 'before-restart.json').read_text(encoding='utf8'))
            after = digest(source)
            result = {'unchanged': before == after, 'tables': after}
            (OUT / 'after-restart.json').write_text(json.dumps(result, indent=2), encoding='utf8')
            if before != after:
                raise RuntimeError('business_data_changed_requires_review')
            print(json.dumps({'business_tables_unchanged': True}))
        else:
            raise ValueError('before_or_after_required')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else '')
