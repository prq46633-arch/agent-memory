@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONIOENCODING=utf-8"
set "REAL_PYTHON=%~dp0.venv-real\Scripts\python.exe"
if not exist "%REAL_PYTHON%" (
 echo 缺少真实模型运行环境，请先按 docs/deepseek-local-runbook.md 完成安装。
 pause
 exit /b 1
)
set "REAL_RESUME="
if exist "local-real\deepseek-run" set "REAL_RESUME=--resume"
set "MOVIE_SOURCE=%~dp0..\data\movie_matching\redial_v33.db"
if not exist "%MOVIE_SOURCE%" set "MOVIE_SOURCE=%~dp0..\..\远端分支\feat-strategy-recommendation\data\movie_matching\redial_v33.db"
echo 正在检查启动环境、密钥和真实模型连接。检查通过后才启动8002。
echo 已有记录会使用原数据库；如果8002已在运行，请保留原服务，不要重复启动。
"%REAL_PYTHON%" -I -B -u scripts/run_backend4_real.py --backend-root local-real/backend-runtime --env-file local-real/.env --work-dir local-real/deepseek-run --movie-source "%MOVIE_SOURCE%" --port 8002 %REAL_RESUME%
set "REAL_EXIT=%ERRORLEVEL%"
if not "%REAL_EXIT%"=="0" (
 echo 启动未完成，请查看上面的具体原因。不要清空数据库或重复发送旧请求。
)
pause
exit /b %REAL_EXIT%
