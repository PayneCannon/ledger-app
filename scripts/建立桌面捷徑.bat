@echo off
chcp 65001 >nul
setlocal

echo ========================================
echo   個人本地記帳與資產視覺化系統
echo   建立 Windows 桌面捷徑（無黑窗系統匣模式）
echo ========================================
echo.
echo 請選擇桌面與系統匣圖示風格：
echo   [1] 極簡幾何帳本風（預設，小尺寸最清晰）
echo   [2] Fluent 玻璃層次風（立體光影質感）
echo.
set "CHOICE=1"
set /p "CHOICE=請輸入 1 或 2（直接按 Enter 使用預設 1）："

set "ICON_NAME=app-icon-minimal.ico"
if "%CHOICE%"=="2" set "ICON_NAME=app-icon-fluent.ico"

set "LEDGER_BACKEND=%~dp0..\backend"
set "LEDGER_PYW=%LEDGER_BACKEND%\.venv\Scripts\pythonw.exe"
set "LEDGER_ICON=%~dp0..\assets\%ICON_NAME%"

if not exist "%LEDGER_PYW%" (
  echo [ERROR] 找不到 Python 虛擬環境：%LEDGER_PYW%
  echo 請先執行 scripts\首次環境安裝.bat
  pause
  exit /b 1
)

if not exist "%LEDGER_ICON%" (
  echo [ERROR] 找不到圖示檔案：%LEDGER_ICON%
  pause
  exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$desktop = [Environment]::GetFolderPath('Desktop');" ^
  "$lnk = Join-Path $desktop '個人本地記帳系統.lnk';" ^
  "$backend = [System.IO.Path]::GetFullPath($env:LEDGER_BACKEND);" ^
  "$script = [System.IO.Path]::GetFullPath((Join-Path $backend 'run_server.py'));" ^
  "$pyw = [System.IO.Path]::GetFullPath($env:LEDGER_PYW);" ^
  "$icon = [System.IO.Path]::GetFullPath($env:LEDGER_ICON);" ^
  "$wsh = New-Object -ComObject WScript.Shell;" ^
  "$s = $wsh.CreateShortcut($lnk);" ^
  "$s.TargetPath = $pyw;" ^
  "$s.Arguments = ([char]34 + $script + [char]34 + ' --icon ' + [char]34 + $icon + [char]34);" ^
  "$s.WorkingDirectory = $backend;" ^
  "$s.IconLocation = ($icon + ',0');" ^
  "$s.Description = '個人本地記帳與資產視覺化系統（背景系統匣模式）';" ^
  "$s.Save();" ^
  "Write-Host ('[OK] 已建立桌面捷徑：' + $lnk);" ^
  "Write-Host ('[OK] 啟動模式：背景無黑窗 + 右下角系統匣圖示');" ^
  "Write-Host ('[OK] 使用圖示：' + $icon)"

echo.
pause
