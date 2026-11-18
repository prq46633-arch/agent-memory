"""Two synthetic real-service turns; never replay a failed request."""
from datetime import datetime, timezone
import json
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request
import uuid

OUT = Path(__file__).resolve().parents[1]/'outputs/recommendation_constraints_20261031/live.json'
ORIGIN = 'http://127.0.0.1:8002/api/v1'


def call(path, body=None):
    request = urllib.request.Request(ORIGIN+path,
        data=None if body is None else json.dumps(body, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json'}, method='GET' if body is None else 'POST')
    with urllib.request.urlopen(request, timeout=300 if path == '/chat' else 15) as response:
        return json.load(response)


def main():
    if OUT.exists():
        raise RuntimeError('saved_run_do_not_repeat')
    assert call('/health') == {'status': 'ok', 'dependency_mode': 'real'}
    uid = int(datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S'))
    try:
        call('/sessions?user_id='+str(uid))
    except urllib.error.HTTPError as error:
        assert error.code == 404
    else:
        raise RuntimeError('diagnostic_user_already_exists')
    state = {'user_id': uid, 'synthetic_only': True, 'status': 'running', 'operations': []}

    def save():
        OUT.write_text(json.dumps(state, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')

    def write(path, body):
        operation = {'path': path, 'request': body, 'status': 'pending'}
        state['operations'].append(operation); save()
        result = call(path, body)
        operation.update(status='confirmed', response=result); save()
        return result

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.touch(exist_ok=False)
    try:
        toy = next(m for m in call('/viewing/catalog?q=Toy%20Story&limit=20')['movies'] if m['year'] == 1995)
        personal = next(m for m in call('/viewing/catalog?limit=10')['movies'] if m['movie_id'] != toy['movie_id'])
        memories = write(f'/users/{uid}/memories', {'request_id': uuid.uuid4().hex, 'source_text':
            'Synthetic rule verification: I dislike horror. I have watched Toy Story (1995).', 'candidates': [
                {'about': 'self', 'layer': 'long', 'type': 'genre', 'value': 'horror', 'sentiment': 'dislike', 'strength': 'strong'},
                {'about': 'self', 'layer': 'event', 'type': 'movie', 'value': toy['title'], 'movie_title': toy['title'],
                 'movie_year': toy['year'], 'seen': 'yes', 'sentiment': 'neutral', 'strength': 'strong'}]})
        assert memories['memories'][1]['movie_id'] == toy['movie_id']
        write(f'/users/{uid}/viewing/actions', {'request_id': uuid.uuid4().hex, 'movie_id': personal['movie_id'],
                                             'action': 'watched', 'version': 0})
        sid = write('/sessions', {'user_id': uid, 'request_id': uuid.uuid4().hex})['session_id']
        excluded = {toy['movie_id'], personal['movie_id']}
        for message in ('请为我推荐两部电影。', '不要重看，也不要重复刚才的片单，请推荐两部新电影。'):
            response = write('/chat', {'user_id': uid, 'session_id': sid, 'request_id': uuid.uuid4().hex,
                                       'strategy': 'selective', 'message': message})
            cards = response['recommendations']
            assert response['status'] == 'success' and len(cards) == 2, 'expected_two_valid_picks'
            assert not excluded.intersection(c['movie_id'] for c in cards), 'seen_or_repeated_movie'
            assert all('horror' not in [g.casefold() for g in c['genres']] for c in cards), 'disliked_genre'
            excluded.update(c['movie_id'] for c in cards)
            print(json.dumps({'status': 'turn_passed', 'turn_id': response['turn_id'], 'cards': len(cards)}, ensure_ascii=False), flush=True)
        state['status'] = 'passed'; save()
        print(json.dumps({'status': 'passed', 'synthetic_turns': 2, 'user_id': uid}), flush=True)
    except Exception as error:
        state.update(status='failed', error_type=type(error).__name__); save()
        raise


if __name__ == '__main__':
    main()
