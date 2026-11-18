"""Verify the activated local service with a synthetic, dedicated test user."""
from datetime import datetime, timezone
import json
from pathlib import Path
import urllib.error
import urllib.request
import uuid

OUTPUT = Path(__file__).resolve().parents[1]/'outputs/dialogue_20261030/live-verification.json'
ORIGIN = 'http://127.0.0.1:8002/api/v1'


def call(path, body=None):
    request = urllib.request.Request(ORIGIN+path,
        data=None if body is None else json.dumps(body, ensure_ascii=False).encode('utf8'),
        headers={'Content-Type': 'application/json'}, method='GET' if body is None else 'POST')
    with urllib.request.urlopen(request, timeout=1800 if path=='/chat' else 20) as response:
        return json.load(response)


def main():
    if OUTPUT.exists():
        raise RuntimeError('existing_verification_requires_review')
    user = int(datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
    assert call('/health') == {'status': 'ok', 'dependency_mode': 'real'}
    try:
        call(f'/sessions?user_id={user}')
    except urllib.error.HTTPError as error:
        assert error.code == 404 and json.load(error)['code'] == 'user_not_found'
    else:
        raise RuntimeError('test_user_already_exists')
    state = {'status': 'running', 'data': 'synthetic test user; no screenshot text',
             'user_id': user, 'origin': ORIGIN, 'operations': []}

    def save():
        temp = OUTPUT.with_suffix('.tmp')
        temp.write_text(json.dumps(state, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
        temp.replace(OUTPUT)

    def write(path, body, label):
        row = {'label': label, 'path': path, 'body': body, 'state': 'pending'}
        state['operations'].append(row); save()
        result = call(path, body)
        row.update(state='confirmed', response=result); save()
        return result

    with OUTPUT.open('x', encoding='utf8') as file:
        json.dump(state, file)
    try:
        sid = write('/sessions', {'user_id': user, 'request_id': str(uuid.uuid4())}, 'create')['session_id']
        state['session_id'] = sid; save()

        def chat(text, label, count=0, strategy='all'):
            body = {'user_id': user, 'session_id': sid, 'request_id': str(uuid.uuid4()),
                    'strategy': strategy, 'message': text}
            result = write('/chat', body, label)
            print(json.dumps({'label': label, 'status': result['status'], 'count': len(result['recommendations']),
                              'reply': result['reply']}, ensure_ascii=False), flush=True)
            assert result['status'] == 'success', label+'_not_success'
            assert len(result['recommendations']) == count, label+'_count'
            return body, result

        chat('你好，我们随便聊聊天吧。', 'greeting')
        chat('我一直喜欢喜剧电影，请记住，今天先不推荐。', 'synthetic_preference')
        _, context = chat('我刚才说喜欢哪类电影？', 'context_followup')
        assert '喜剧' in context['reply']
        _, no = chat('我之前说过喜欢哪类电影吗？', 'no_memory_boundary', strategy='no')
        assert not no['used_memory_ids']
        assert any(s in no['reply'] for s in ('没有读取', '未读取', '不读取', '无法读取', '不读', '未读'))
        body, picked = chat('现在给我推荐一部喜剧电影。', 'explicit_recommendation', 1)
        before = call(f'/sessions/{sid}/messages?user_id={user}')['messages']
        assert write('/chat', body, 'completed_request_replay') == picked
        after = call(f'/sessions/{sid}/messages?user_id={user}')['messages']
        assert before == after and len(after) == 10
        for operation in state['operations']:
            if operation['path']=='/chat':
                result = operation['response']
                saved = next(m for m in after if m['role']=='assistant' and m['turn_id']==result['turn_id'])
                assert saved['text']==result['reply'] and saved['recommendations']==result['recommendations']
        write(f'/sessions/{sid}/end', {'user_id': user}, 'end_test_session')
        state.update(status='passed', new_chat_turns=5, history_and_replay='passed', session_ended=True)
        save()
        print(json.dumps({'status': 'passed', 'new_chat_turns': 5, 'user_id': user, 'session_id': sid}), flush=True)
        return 0
    except Exception as error:
        state.update(status='stopped', error={'type': type(error).__name__})
        if isinstance(error, AssertionError):
            state['error']['check'] = str(error)
        if isinstance(error, urllib.error.HTTPError):
            state['error']['http_status'] = error.code
        save()
        print(json.dumps({'status': 'stopped', **state['error']}), flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
