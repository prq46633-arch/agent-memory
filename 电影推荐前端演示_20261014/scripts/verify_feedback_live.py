"""Real local API and model checks using a new synthetic account only."""
from datetime import datetime, timezone
from pathlib import Path
import json
import sys
import urllib.error
import urllib.request
import uuid

PROJECT = Path(__file__).resolve().parents[1]
OUT = PROJECT / 'outputs/recommendation_feedback_20261031/live.json'
BASE = 'http://127.0.0.1:8002/api/v1'


def call(path, body=None):
    req = urllib.request.Request(BASE + path, data=None if body is None else json.dumps(body, ensure_ascii=False).encode(),
        headers={'Content-Type': 'application/json'}, method='GET' if body is None else 'POST')
    with urllib.request.urlopen(req, timeout=480 if path == '/chat' else 30) as response:
        return json.load(response)


def main():
    if OUT.exists():
        raise RuntimeError('existing_verification_do_not_replay')
    uid = int(datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
    try:
        call(f'/sessions?user_id={uid}')
    except urllib.error.HTTPError as e:
        assert e.code == 404
    else:
        raise RuntimeError('synthetic_user_already_exists')
    state = dict(status='running', synthetic_only=True, user_id=uid, operations=[], checks=[])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.touch(exist_ok=False)

    def save():
        OUT.write_text(json.dumps(state, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    def write(path, body):
        entry = dict(path=path, body=body, status='pending')
        state['operations'].append(entry); save()
        result = call(path, body)
        entry.update(status='confirmed', response=result); save()
        return result

    def check(name):
        state['checks'].append(name); save()
        print(json.dumps(dict(check=name, status='passed')), flush=True)

    try:
        assert call('/health')['dependency_mode'] == 'real'
        assert call('/recommendation-feedback/capabilities')['version'] == 'recommendation-feedback-v1'
        sid = write('/sessions', dict(user_id=uid, request_id=uuid.uuid4().hex))['session_id']
        original_body = dict(user_id=uid, session_id=sid, request_id=uuid.uuid4().hex,
            strategy='selective', message='只要喜剧类型，给我自己推荐三部电影。')
        original = write('/chat', original_body)
        assert original['status'] == 'success' and len(original['recommendations']) == 3
        assert all('comedy' in [g.casefold() for g in c['genres']] for c in original['recommendations'])
        check('real_model_three_valid_comedies')
        votes = []
        for card in original['recommendations']:
            body = dict(request_id=uuid.uuid4().hex, session_id=sid, turn_id=original['turn_id'],
                movie_id=card['movie_id'], action='accepted', version=0, subjects=['self'])
            ack = write(f'/users/{uid}/recommendation-feedback', body)
            votes.append((body, ack))
        learned = call(f'/users/{uid}/recommendation-feedback?session_id={sid}')['model']
        assert learned['count'] == 3 and 0 < learned['genre_weights']['comedy'] < .6
        state['learned_model'] = learned
        check('three_distinct_feedbacks_produce_bounded_genre_weights')
        replay = write(f'/users/{uid}/recommendation-feedback', votes[0][0])
        assert replay == votes[0][1]
        assert call(f'/users/{uid}/recommendation-feedback?session_id={sid}')['model'] == learned
        check('same_request_replays_exact_ack_without_double_learning')
        next_sid = write('/sessions', dict(user_id=uid, request_id=uuid.uuid4().hex))['session_id']
        state['ui_session_id'] = next_sid; save()
        future = write('/chat', dict(user_id=uid, session_id=next_sid, request_id=uuid.uuid4().hex,
            strategy='all', message='给我自己推荐三部电影。'))
        assert future['status'] == 'success' and len(future['recommendations']) == 3
        assert any('推荐反馈' in c['reason'] for c in future['recommendations'])
        state['future_movie_ids'] = [c['movie_id'] for c in future['recommendations']]
        check('future_real_recommendation_uses_feedback_ranking_and_provenance')
        negative_body = {**votes[0][0], 'request_id': uuid.uuid4().hex, 'action': 'not_interested', 'version': 1}
        negative = write(f'/users/{uid}/recommendation-feedback', negative_body)
        assert negative['movie_id'] in negative['model']['rejected_ids']
        clear = write(f'/users/{uid}/recommendation-feedback', {**negative_body,
            'request_id': uuid.uuid4().hex, 'action': 'clear', 'version': 2})
        assert clear['model']['count'] == 2 and clear['model']['genre_weights'] == {}
        check('change_and_undo_remove_the_vote_and_recompute_weights')
        receipt = call(f'/users/{uid}/requests/{original_body["request_id"]}?session_id={sid}')
        assert receipt['response'] == original
        check('original_recommendation_receipt_remains_unchanged')
        # Read the persisted audit snapshot; do not mutate data through a second connection.
        import sqlite3
        with sqlite3.connect((PROJECT / 'local-real/deepseek-run/memories.db').resolve().as_uri() + '?mode=ro', uri=True) as conn:
            audit = conn.execute('SELECT ranking_snapshot FROM app_recommendation_contexts WHERE user_id=? AND session_id=? AND turn_id=?',
                (uid, next_sid, future['turn_id'])).fetchone()
            assert json.loads(audit[0]) == learned
            assert conn.execute('SELECT COUNT(*) FROM app_viewings WHERE user_id=?', (uid,)).fetchone()[0] == 0
            state['ranking_snapshot'] = json.loads(audit[0])
        check('ranking_audit_matches_actual_feedback_and_no_viewing_facts_created')
        state['status'] = 'passed'; save()
    except Exception:
        state['status'] = 'failed_or_unconfirmed'; save()
        raise


if __name__ == '__main__':
    main()
