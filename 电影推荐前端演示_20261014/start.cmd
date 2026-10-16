@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"
set "DATABASE_PATH=data/demo.db"
set "PYTHONIOENCODING=utf-8"
set "DEMO_PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%DEMO_PYTHON%" set "DEMO_PYTHON=%~dp0..\memory-recommender\.venv\Scripts\python.exe"
if not exist "%DEMO_PYTHON%" (
 echo Python environment not found. See README.md for installation.
 pause
 exit /b 1
)
echo Open http://127.0.0.1:8765 in your browser. Press Ctrl+C to stop.
"%DEMO_PYTHON%" -m uvicorn app.main:app --host 127.0.0.1 --port 8765
pause
