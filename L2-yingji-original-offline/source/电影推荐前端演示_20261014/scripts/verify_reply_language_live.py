"""Two explicit synthetic turns against the running real service; no auto retry."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import uuid

import httpx
from backend4_language import reply_matches_language

PROJECT = Path(__file__).resolve().parents[1]


def main(user_id):
    if not 202610310000 <= user_id <= 202610319999:
        raise ValueError('dedicated_diagnostic_user_required')
    db = PROJECT/'local-real/deepseek-run/memories.db'
    with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro', uri=True)) as conn:
        if conn.execute('SELECT 1 FROM users WHERE user_id=?', (user_id,)).fetchone():
            raise ValueError('diagnostic_user_already_exists_do_not_repeat')
    out = PROJECT/'outputs/reply_language_20261031'/str(user_id)
    out.mkdir(parents=True, exist_ok=False)
    report = {'user_id': user_id, 'operations': [], 'results': []}

    def save():
        (out/'live.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

    with httpx.Client(base_url='http://127.0.0.1:8002/api/v1', timeout=180, trust_env=False) as client:
        def post(path, body):
            report['operations'].append({'path': path, 'body': body})
            save()  # Retain the original request even when the acknowledgement is lost.
            response = client.post(path, json=body)
            response.raise_for_status()
            return response.json()

        session = post('/sessions', {'user_id': user_id, 'request_id': str(uuid.uuid4())})
        sid = session['session_id']
        report['session_id'] = sid
        messages = [
            ('zh', '你好，我长期喜欢喜剧和科幻电影，不喜欢恐怖片。先聊聊天，不用推荐。'),
            ('en', 'can you recommend a film'),
        ]
        for language, message in messages:
            body = {'user_id': user_id, 'session_id': sid, 'request_id': str(uuid.uuid4()),
                    'strategy': 'selective', 'message': message}
            result = post('/chat', body)
            report['results'].append(result)
            save()
            titles = [m['title'] for m in result['recommendations']]
            assert reply_matches_language(result['reply'], language, message=message, titles=titles), 'reply_language_mismatch'
            if language == 'en':
                assert result['recommendations'], 'recommendations_missing'
                assert all(reply_matches_language(m['reason'], 'en', titles=[m['title']]) for m in result['recommendations'])
            print(json.dumps({'turn': result['turn_id'], 'expected_language': language,
                              'language_verified': True, 'status': result['status'],
                              'cards': len(result['recommendations'])}), flush=True)
        history = client.get(f'/sessions/{sid}/messages', params={'user_id': user_id}).raise_for_status().json()['messages']
        assistants = [m for m in history if m['role'] == 'assistant']
        assert len(assistants) == 2 and assistants[0]['text'] == report['results'][0]['reply']
        assert assistants[1]['text'] == report['results'][1]['reply']
        report['history_originals_preserved'] = True
        report['passed'] = True
        save()
        print(json.dumps({'passed': True, 'user_id': user_id, 'session_id': sid,
                          'history_originals_preserved': True}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--user-id', type=int, required=True)
    main(parser.parse_args().user_id)
