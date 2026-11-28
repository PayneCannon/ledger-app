@echo off
chcp 65001 >nul
set "SHORTCUT=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\個人本地記帳系統.lnk"
if exist "%SHORTCUT%" (
  del "%SHORTCUT%"
  echo [OK] 已取消開機自動啟動。
) else (
  echo [INFO] 目前尚未設定開機自動啟動。
)
pause
