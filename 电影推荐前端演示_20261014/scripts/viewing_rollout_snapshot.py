"""Consistent, non-destructive backup and old-table verification for viewing."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import sys

PROJECT=Path(__file__).resolve().parents[1]
DB=PROJECT/'local-real/deepseek-run/memories.db'
OUT=PROJECT/'local-real/viewing-activation'


def snapshot(conn,tables):
    result={}
    for table in tables:
        safe='"'+table.replace('"','""')+'"'
        rows=[dict(r) for r in conn.execute('SELECT * FROM '+safe+' ORDER BY rowid')]
        result[table]={'rows':len(rows),'sha256':hashlib.sha256(json.dumps(rows,ensure_ascii=False,sort_keys=True).encode()).hexdigest()}
    return result


def main(action):
    OUT.mkdir(parents=True,exist_ok=True)
    with closing(sqlite3.connect(DB.resolve().as_uri()+'?mode=ro',uri=True)) as conn:
        conn.row_factory=sqlite3.Row
        if action=='before':
            if conn.execute("SELECT count(*) FROM turn_requests WHERE status='in_progress'").fetchone()[0]:
                raise RuntimeError('active_requests_do_not_restart')
            if (OUT/'before.db').exists():raise RuntimeError('existing_backup_do_not_overwrite')
            tables=[r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            with closing(sqlite3.connect(OUT/'before.db')) as backup:
                conn.backup(backup)
                backup.row_factory=sqlite3.Row
                result=snapshot(backup,tables)
            (OUT/'before.json').write_text(json.dumps(result,indent=2),encoding='utf8')
            print(json.dumps({'backup_created':True,'active_requests':0,'tables':len(tables)}))
        elif action=='after':
            before=json.loads((OUT/'before.json').read_text(encoding='utf8'))
            after=snapshot(conn,before.keys())
            (OUT/'after.json').write_text(json.dumps(after,indent=2),encoding='utf8')
            if before!=after:raise RuntimeError('existing_business_rows_changed')
            print(json.dumps({'existing_business_tables_unchanged':True,'tables':len(before)}))
        else:raise ValueError('before_or_after_required')


if __name__=='__main__':main(sys.argv[1])
