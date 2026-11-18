"""Small real-service check with durable intents; never replays a failed turn."""
from datetime import datetime, timezone
import json
from pathlib import Path
import urllib.error
import urllib.request
import uuid

OUTPUT = Path(__file__).resolve().parents[1]/'outputs/recommendation_policy_20261030/live-verification.json'
ORIGIN = 'http://127.0.0.1:8002'


def call(path, method='GET', body=None):
    request = urllib.request.Request(ORIGIN+'/api/v1'+path,
        data=None if body is None else json.dumps(body, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json'}, method=method)
    with urllib.request.urlopen(request, timeout=900 if path == '/chat' else 30) as response:
        return json.load(response)


def main():
    if OUTPUT.exists():
        raise RuntimeError('existing_verification_requires_review')
    user = int(datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
    health = call('/health')
    assert health == {'status': 'ok', 'dependency_mode': 'real'}
    try:
        call('/sessions?user_id='+str(user))
    except urllib.error.HTTPError as error:
        assert error.code == 404 and json.load(error)['code'] == 'user_not_found'
    else:
        raise RuntimeError('test_user_already_exists')
    state = {'origin': ORIGIN, 'user_id': user, 'operations': [], 'status': 'running'}

    def save():
        temporary = OUTPUT.with_suffix('.tmp')
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        temporary.replace(OUTPUT)

    def write(path, body):
        intent = {'path': path, 'body': body, 'state': 'pending'}
        state['operations'].append(intent); save()
        result = call(path, 'POST', body)
        intent.update(state='confirmed', response=result); save()
        return result

    def create():
        return write('/sessions', {'user_id': user, 'request_id': str(uuid.uuid4())})['session_id']

    def chat(sid, strategy, message):
        body = {'user_id': user, 'session_id': sid, 'request_id': str(uuid.uuid4()), 'strategy': strategy, 'message': message}
        result = write('/chat', body)
        assert result['status'] == 'success', 'chat_not_success'
        print(json.dumps({'session_id': sid, 'strategy': strategy, 'turn_id': result['turn_id'],
                          'movies': [x['title'] for x in result['recommendations']], 'count': len(result['recommendations'])}), flush=True)
        return body, result

    def ids(response):
        return {item['movie_id'] for item in response['recommendations']}

    try:
        with OUTPUT.open('x', encoding='utf-8') as file:
            json.dump(state, file)
        sid = create()
        seen = set()
        first_body = first_result = None
        for message in ('再推荐一部电影，并说明理由。', '这些电影我都不喜欢，换一些', '全部更换'):
            body, result = chat(sid, 'all', message)
            assert len(result['recommendations']) == 1, 'one_pick_required'
            assert not ids(result) & seen, 'repeated_movie'
            seen.update(ids(result))
            if first_body is None:
                first_body, first_result = body, result
        replay = write('/chat', first_body)
        assert replay == first_result, 'replay_changed'
        history = call(f'/sessions/{sid}/messages?user_id={user}')['messages']
        assert len(history) == 6 and all(x['snapshot_status'] == 'complete' for x in history if x['role'] == 'assistant')
        write(f'/sessions/{sid}/end', {'user_id': user})

        selective_sid = create()
        seen_selective = set()
        for message in ('推荐两部电影，并说明理由。', '这些电影我都不喜欢，换一些'):
            _, result = chat(selective_sid, 'selective', message)
            assert len(result['recommendations']) == 2, 'two_picks_required'
            assert not ids(result) & seen_selective, 'selective_repeated_movie'
            seen_selective.update(ids(result))
        _, clarification = chat(selective_sid, 'no', '这些电影我都不喜欢，换一些')
        assert clarification['recommendations'] == [] and '注明' in clarification['reply']
        excluded = ','.join(map(str, sorted(seen_selective)))
        _, explicit = chat(selective_sid, 'no', f'排除电影ID: {excluded}，推荐一部其他电影')
        assert len(explicit['recommendations']) == 1 and not ids(explicit) & seen_selective
        history = call(f'/sessions/{selective_sid}/messages?user_id={user}')['messages']
        assert len(history) == 8
        for operation in state['operations']:
            if operation['path'] == '/chat' and operation['body']['session_id'] == selective_sid:
                result = operation['response']
                saved = next(x for x in history if x['role'] == 'assistant' and x['turn_id'] == result['turn_id'])
                assert saved['text'] == result['reply'] and saved['recommendations'] == result['recommendations']
        write(f'/sessions/{selective_sid}/end', {'user_id': user})
        state.update(status='passed', summary={'all_unique_picks': len(seen), 'selective_unique_picks': len(seen_selective),
                     'count_one': 'passed', 'count_two': 'passed', 'no_memory_clarification': 'passed',
                     'explicit_no_memory_exclusions': 'passed', 'replay_without_new_turn': 'passed', 'history_consistency': 'passed',
                     'all_test_sessions_ended': True})
        save(); print(json.dumps({'status': 'passed', 'user_id': user, **state['summary']}), flush=True)
    except Exception as error:
        state.update(status='stopped', error={'type': type(error).__name__})
        if isinstance(error, urllib.error.HTTPError):
            state['error']['status'] = error.code
            try:
                state['error']['code'] = json.load(error).get('code')
            except Exception:
                pass
        save()
        print(json.dumps({'status': 'stopped', **state['error']}), flush=True)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
