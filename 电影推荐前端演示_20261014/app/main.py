"""Static application shell; all business requests use the real backend."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[1]
REAL_BACKEND = 'http://127.0.0.1:8002'
app = FastAPI(title='映迹 · 电影与记忆', version='1.0.0')
app.mount('/static', StaticFiles(directory=ROOT/'frontend'), name='static')

@app.get('/api/health')
def health():
    return {'status': 'ok', 'service': 'frontend', 'backend_origin': REAL_BACKEND}

@app.get('/', include_in_schema=False)
def home():
    return FileResponse(ROOT/'frontend'/'index.html', headers={'Cache-Control': 'no-store'})
