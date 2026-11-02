"""One real search/model turn in an isolated DB; no existing user data touched."""
from pathlib import Path
import json
import os
import sys

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT/'scripts'))
from run_backend4_real import compose, credential


def main():
    from tempfile import TemporaryDirectory
    report, execution, dependencies = compose(PROJECT/'local-real/backend-runtime', PROJECT/'docs/real-environment.json')
    os.environ['DEEPSEEK_API_KEY'] = credential(PROJECT/'local-real/.env')
    os.environ['PYTHON_DOTENV_DISABLED'] = '1'
    from backend4_policy import create_app
    from backend4_web_search import DuckDuckGoSearch, ONLINE_ID_BASE
    from strategy_recommendation.api.config import AppConfig
    from fastapi.testclient import TestClient
    output = PROJECT/'outputs/web_search_20261101'
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='web-movie-live-', dir=output) as directory:
        config = AppConfig(Path(directory)/'memory.db', PROJECT/'local-real/deepseek-run/movies.db', execution)
        with TestClient(create_app(config, dependencies=dependencies, search_provider=DuckDuckGoSearch())) as client:
            sid = client.post('/api/v1/sessions', json={'user_id': 901101, 'request_id': 'web-real-create'}).json()['session_id']
            print('isolated session ready; checking one real recommendation turn', flush=True)
            response = client.post('/api/v1/chat', json={'user_id':901101, 'session_id':sid,
                'request_id':'web-real-one', 'strategy':'no',
                'message':'Please recommend one science fiction film released in 2024 or 2025. Search online for movie information.'})
            data = response.json()
            rows = client.app.state.runtime.run_sync(lambda r: [dict(row) for row in r.store.conn.execute('SELECT title,year,sources FROM app_online_movies')])
            result = {'http_status':response.status_code, 'status':data.get('status'),
                'reply':data.get('reply'), 'recommendations':data.get('recommendations'),
                'failed_steps':data.get('failed_steps'), 'registered_online_films':len(rows),
                'online_only_recommended':any(m['movie_id'] > ONLINE_ID_BASE for m in data.get('recommendations',[]))}
            (output/'real-isolated-result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(result, ensure_ascii=False), flush=True)
            return 0 if response.status_code == 200 and result['online_only_recommended'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
