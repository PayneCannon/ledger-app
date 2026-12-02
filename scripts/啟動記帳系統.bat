@echo off
chcp 65001 >nul
setlocal

set "BACKEND_DIR=%~dp0..\backend"
set "PYW=%BACKEND_DIR%\.venv\Scripts\pythonw.exe"

if not exist "%PYW%" (
  echo [ERROR] 找不到 Python 虛擬環境：%PYW%
  echo 請先執行 scripts\首次環境安裝.bat
  pause
  exit /b 1
)

start "" /D "%BACKEND_DIR%" "%PYW%" "%BACKEND_DIR%\run_server.py" %*
exit /b 0
