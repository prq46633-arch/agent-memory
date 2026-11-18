"""Durable real-service subject checks on one dedicated test account.

Never retries an unknown/failed chat. An explicit completed-request replay is
the sole intentional duplicate, to check that upgrade preserves idempotency.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import urllib.error
import urllib.request
import uuid

PROJECT = Path(__file__).resolve().parents[1]
OUTPUT = PROJECT / 'outputs/subject_policy_fix_20261030/live-verification.json'
ORIGIN = 'http://127.0.0.1:8002'


def call(path, method='GET', body=None):
    request = urllib.request.Request(ORIGIN + '/api/v1' + path,
        data=None if body is None else json.dumps(body, ensure_ascii=False).encode('utf8'),
        headers={'Content-Type': 'application/json'}, method=method)
    with urllib.request.urlopen(request, timeout=600 if path == '/chat' else 20) as response:
        return json.load(response)


def main():
    if OUTPUT.exists():
        raise RuntimeError('existing_verification_requires_review')
    user = int(datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
    state = {'origin': ORIGIN, 'user_id': user, 'operations': [], 'status': 'running'}

    def save():
        temporary = OUTPUT.with_suffix('.tmp')
        temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
        temporary.replace(OUTPUT)

    def write(path, body, label):
        operation = {'label': label, 'path': path, 'body': body, 'state': 'pending'}
        state['operations'].append(operation); save()
        result = call(path, 'POST', body)
        operation.update(state='confirmed', response=result); save()
        return result

    def chat(sid, message, strategy, label):
        body = {'user_id': user, 'session_id': sid, 'request_id': str(uuid.uuid4()), 'strategy': strategy, 'message': message}
        result = write('/chat', body, label)
        assert result['status'] == 'success', label + '_not_success'
        print(json.dumps({'label': label, 'session_id': sid, 'turn_id': result['turn_id'],
                          'strategy': strategy, 'used_memory_ids': result['used_memory_ids'],
                          'picks': len(result['recommendations'])}, ensure_ascii=False), flush=True)
        return body, result

    def memories():
        return call(f'/users/{user}/memories')['memories']

    def refs_about(result, allowed):
        records = {m['memory_id']: m for m in memories()}
        assert result['used_memory_ids'], 'expected_saved_reference'
        assert all(records[mid]['about'] in allowed for mid in result['used_memory_ids']), 'wrong_subject_reference'
        return records

    try:
        assert call('/health') == {'status': 'ok', 'dependency_mode': 'real'}
        with OUTPUT.open('x', encoding='utf8') as file:
            json.dump(state, file)
        sid = write('/sessions', {'user_id': user, 'request_id': str(uuid.uuid4())}, 'create')['session_id']
        state['session_id'] = sid; save()
        _, seed = chat(sid, '我长期喜欢科幻电影，这是我本人的稳定偏好，请记住。推荐一部电影。', 'no', 'seed_self')
        assert seed['used_memory_ids'] == []
        own = [m for m in memories() if m['about'] == 'self' and m['value'] == 'sci-fi' and m['layer'] == 'long']
        assert own, 'self_memory_missing'

        _, missing = chat(sid, '今天替我的伴侣选电影，请参考伴侣已保存的长期口味，推荐两部并说明依据。', 'selective', 'missing_partner')
        assert missing['recommendations'] == [] and missing['used_memory_ids'] == []
        assert '未找到伴侣' in missing['reply'], 'missing_partner_not_explained'

        _, seed_partner = chat(sid, '我的伴侣长期喜欢爱情电影。这是伴侣的偏好，不是我的偏好，请记住。为我的伴侣推荐一部电影。', 'no', 'seed_partner')
        assert seed_partner['used_memory_ids'] == []
        partner = [m for m in memories() if m['about'] == 'partner' and m['value'] == 'romance' and m['layer'] == 'long']
        assert partner, 'partner_memory_missing'
        state['fixture_memory_ids'] = {'self': own[0]['memory_id'], 'partner': partner[0]['memory_id']}; save()

        partner_body, partner_result = chat(sid, '今天替我的伴侣选电影，请参考伴侣已保存的长期口味，推荐两部并说明依据。', 'selective', 'partner_only')
        refs_about(partner_result, {'partner'})
        assert all('伴侣' in c['reason'] and '爱情' in c['reason'] for c in partner_result['recommendations'] if c['used_memory_ids'])

        _, joint = chat(sid, '为我和伴侣选电影，请参考双方已保存的偏好，推荐两部并说明依据。', 'selective', 'joint_viewing')
        refs_about(joint, {'self', 'partner'})
        for card in joint['recommendations']:
            if own[0]['memory_id'] in card['used_memory_ids']:
                assert '本人的长期记录：喜欢科幻电影' in card['reason']
            if partner[0]['memory_id'] in card['used_memory_ids']:
                assert '伴侣的长期记录：喜欢爱情电影' in card['reason']

        _, self_result = chat(sid, '现在改为给我自己选电影，请参考我本人的长期口味，推荐两部并说明依据。', 'selective', 'back_to_self')
        refs_about(self_result, {'self'})
        assert all('本人的长期记录：喜欢科幻电影' in c['reason'] for c in self_result['recommendations'] if c['used_memory_ids'])
        before = call(f'/sessions/{sid}/messages?user_id={user}')['messages']
        replay = write('/chat', partner_body, 'completed_request_replay')
        assert replay == partner_result, 'completed_receipt_changed'
        after = call(f'/sessions/{sid}/messages?user_id={user}')['messages']
        assert after == before and len(after) == 12, 'history_replay_changed'
        for operation in state['operations']:
            if operation['path'] == '/chat':
                result = operation['response']
                saved = next(m for m in after if m['role'] == 'assistant' and m['turn_id'] == result['turn_id'])
                assert saved['text'] == result['reply'] and saved['recommendations'] == result['recommendations']
        write(f'/sessions/{sid}/end', {'user_id': user}, 'end_test_session')
        state.update(status='passed', summary={'new_chat_turns': 6, 'missing_partner': 'passed',
            'partner_only': 'passed', 'joint_viewing': 'passed', 'back_to_self': 'passed',
            'no_memory_saves_subjects_without_reading': 'passed', 'completed_replay_and_history': 'passed',
            'test_session_ended': True})
        save(); print(json.dumps({'status': 'passed', 'user_id': user, 'session_id': sid, **state['summary']}), flush=True)
        return 0
    except Exception as error:
        state.update(status='stopped', error={'type': type(error).__name__})
        if isinstance(error, AssertionError):
            state['error']['check'] = str(error)
        if isinstance(error, urllib.error.HTTPError):
            state['error']['http_status'] = error.code
            try:
                state['error']['code'] = json.load(error).get('code')
            except Exception:
                pass
        save(); print(json.dumps({'status': 'stopped', **state['error']}), flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
