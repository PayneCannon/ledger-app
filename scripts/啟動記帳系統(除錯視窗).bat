@echo off
chcp 65001 >nul
cd /d "%~dp0..\backend"
if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] Python virtualenv not found at backend\.venv
  pause
  exit /b 1
)
".venv\Scripts\python.exe" run_server.py --console %*
pause
