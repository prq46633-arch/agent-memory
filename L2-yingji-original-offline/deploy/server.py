"""Serve the latest UI and API on one port."""
from hashlib import file_digest
import os
from pathlib import Path
import sys
import time

from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

PACKAGE = Path(__file__).resolve().parents[1]
ROOT = Path(os.environ.get('YINGJI_APP_ROOT') or PACKAGE).resolve()
BACKEND = PACKAGE / 'backend-runtime'
SOURCE_DEMO = PACKAGE / 'source' / '电影推荐前端演示_20261014'
SOURCE_FRONTEND = SOURCE_DEMO / 'frontend'
USE_DEEPSEEK = False
STANDALONE_FRONTEND = 'data-api-origin="standalone"'
sys.path[:0] = [str(SOURCE_DEMO / 'scripts'), str(ROOT / 'scripts'), str(BACKEND / 'src'), str(BACKEND)]

from backend4_policy import create_app
import local_model
from run_backend4_real import MOVIE_HASH
from strategy_recommendation.api.config import AppConfig
from strategy_recommendation.request_coordinator import ExecutionConfig


def create_offline_app():
    frontend = SOURCE_FRONTEND
    source_index = SOURCE_FRONTEND / 'index.html'
    if source_index.is_file() and STANDALONE_FRONTEND in source_index.read_text(encoding='utf-8'):
        frontend = SOURCE_FRONTEND
    index = frontend / 'index.html'
    movies = PACKAGE / 'movies.db'
    with movies.open('rb') as stream:
        if file_digest(stream, 'sha256').hexdigest() != MOVIE_HASH:
            raise RuntimeError('Bundled movie catalog checksum mismatch.')

    dependencies = local_model.factories(BACKEND)
    execution = ExecutionConfig(candidate_limit=100, candidate_seed=7, max_recommendations=3,
                                k=10, dependency_profile=dependencies.profile)
    data_dir = Path(os.environ.get('YINGJI_DATA_DIR') or '/data')
    app = create_app(AppConfig(data_dir / 'memories.db', movies, execution),
                     dependencies=dependencies, search_provider=None)
    app.mount('/static', StaticFiles(directory=frontend), name='static')

    @app.get('/', include_in_schema=False)
    def home():
        markup = index.read_text(encoding='utf-8')
        return HTMLResponse(markup.replace(STANDALONE_FRONTEND, 'data-api-origin="same-origin"', 1),
                            headers={'Cache-Control': 'no-store'})

    @app.get('/api/health', include_in_schema=False)
    def health():
        ready = app.state.runtime is not None and (USE_DEEPSEEK or local_model.model_ready())
        return JSONResponse({'status': 'ok' if ready else 'starting', 'model': local_model.MODEL,
                             'release': 'original-offline-20261114',
                             'performance_mode': local_model.PERFORMANCE_MODE if not USE_DEEPSEEK else 'legacy',
                             'web_search': 'off'}, status_code=200 if ready else 503)

    return app


if __name__ == '__main__':
    os.umask(0o077)
    if USE_DEEPSEEK:
        try:
            local_model.verify_deepseek()
        except RuntimeError as exc:
            raise SystemExit(str(exc)) from None
    else:
        startup_timeout = int(os.environ.get('YINGJI_STARTUP_TIMEOUT') or '600')
        if not 30 <= startup_timeout <= 3600:
            raise SystemExit('YINGJI_STARTUP_TIMEOUT must be between 30 and 3600 seconds.')
        deadline = time.monotonic() + startup_timeout
        while not local_model.model_ready():
            if time.monotonic() >= deadline:
                raise SystemExit(f'Local model did not load within {startup_timeout} seconds.')
            time.sleep(1)
    host = os.environ.get('YINGJI_HTTP_HOST') or '0.0.0.0'
    port = int(os.environ.get('YINGJI_PORT') or '8765')
    uvicorn.run(create_offline_app(), host=host, port=port, workers=1, access_log=False)
