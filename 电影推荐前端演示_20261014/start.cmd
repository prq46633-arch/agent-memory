@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONIOENCODING=utf-8"
set "FRONTEND_PYTHON=%~dp0.venv-real\Scripts\python.exe"
if not exist "%FRONTEND_PYTHON%" set "FRONTEND_PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%FRONTEND_PYTHON%" set "FRONTEND_PYTHON=%~dp0..\memory-recommender\.venv\Scripts\python.exe"
if not exist "%FRONTEND_PYTHON%" (
 echo Python environment not found. See README.md for installation.
 pause
 exit /b 1
)
echo Open http://127.0.0.1:8765 in your browser. Press Ctrl+C to stop.
"%FRONTEND_PYTHON%" -m uvicorn app.main:app --host 127.0.0.1 --port 8765
pause
