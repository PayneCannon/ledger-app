@echo off
chcp 65001 >nul
setlocal

echo ========================================
echo   個人本地記帳與資產視覺化系統
echo   設定開機自動啟動（無黑窗系統匣模式）
echo ========================================
echo.
echo 請選擇開機啟動方式：
echo   [1] 靜默常駐背景（預設，僅在右下角顯示系統匣圖示，不自動彈出瀏覽器）
echo   [2] 背景啟動並自動開啟瀏覽器
echo.
set "CHOICE=1"
set /p "CHOICE=請輸入 1 或 2（直接按 Enter 使用預設 1）："

set "LEDGER_EXTRA_ARGS= --no-browser"
if "%CHOICE%"=="2" set "LEDGER_EXTRA_ARGS="

set "LEDGER_BACKEND=%~dp0..\backend"
set "LEDGER_PYW=%LEDGER_BACKEND%\.venv\Scripts\pythonw.exe"
set "LEDGER_ICON=%~dp0..\assets\app-icon-minimal.ico"
set "LEDGER_SHORTCUT=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\個人本地記帳系統.lnk"

if not exist "%LEDGER_PYW%" (
  echo [ERROR] 找不到 Python 虛擬環境：%LEDGER_PYW%
  echo 請先執行 scripts\首次環境安裝.bat
  pause
  exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$backend = [System.IO.Path]::GetFullPath($env:LEDGER_BACKEND);" ^
  "$script = [System.IO.Path]::GetFullPath((Join-Path $backend 'run_server.py'));" ^
  "$pyw = [System.IO.Path]::GetFullPath($env:LEDGER_PYW);" ^
  "$icon = [System.IO.Path]::GetFullPath($env:LEDGER_ICON);" ^
  "$lnk = $env:LEDGER_SHORTCUT;" ^
  "$argsStr = ([char]34 + $script + [char]34 + $env:LEDGER_EXTRA_ARGS);" ^
  "$wsh = New-Object -ComObject WScript.Shell;" ^
  "$s = $wsh.CreateShortcut($lnk);" ^
  "$s.TargetPath = $pyw;" ^
  "$s.Arguments = $argsStr;" ^
  "$s.WorkingDirectory = $backend;" ^
  "if (Test-Path $icon) { $s.IconLocation = ($icon + ',0') };" ^
  "$s.Description = '個人本地記帳與資產視覺化系統（開機背景自動啟動）';" ^
  "$s.Save();" ^
  "Write-Host ('[OK] 已建立開機自動啟動捷徑：' + $lnk);" ^
  "Write-Host ('[OK] 啟動參數：' + $argsStr)"

echo.
pause
