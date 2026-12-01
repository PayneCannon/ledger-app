@echo off
chcp 65001 >nul
setlocal
set "APP_ROOT=%~dp0.."

echo [1/3] 建立 Python 虛擬環境並安裝後端依賴...
cd /d "%APP_ROOT%\backend"

set "PY_MODE="
if not exist ".venv\Scripts\python.exe" (
  where python >nul 2>&1
  if not errorlevel 1 (
    python --version >nul 2>&1
    if not errorlevel 1 set "PY_MODE=python"
  )
)
if not exist ".venv\Scripts\python.exe" if not defined PY_MODE (
  where py >nul 2>&1
  if not errorlevel 1 set "PY_MODE=py"
)
if not exist ".venv\Scripts\python.exe" if not defined PY_MODE (
  if exist "%LOCALAPPDATA%\Programs\Python\Python314\python.exe" set "PY_MODE=local314"
)

if not exist ".venv\Scripts\python.exe" (
  if "%PY_MODE%"=="python" (
    echo 正在使用 python 建立虛擬環境...
    python -m venv .venv
  ) else if "%PY_MODE%"=="py" (
    echo 正在使用 py -3 建立虛擬環境...
    py -3 -m venv .venv
  ) else if "%PY_MODE%"=="local314" (
    echo 正在使用 Python 3.14 建立虛擬環境...
    "%LOCALAPPDATA%\Programs\Python\Python314\python.exe" -m venv .venv
  ) else (
    echo [ERROR] 找不到 Python，請確認已安裝 Python 3.10+ 並勾選加入 PATH。
    pause
    exit /b 1
  )
  if errorlevel 1 (
    echo [ERROR] 建立 Python 虛擬環境失敗。
    pause
    exit /b 1
  )
)

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] 虛擬環境建立失敗，找不到 backend\.venv\Scripts\python.exe
  pause
  exit /b 1
)

".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
  echo [ERROR] 後端依賴安裝失敗，請確認網路連線與 Python 3.10+ 環境。
  pause
  exit /b 1
)

echo.
echo [2/3] 安裝前端依賴並建置靜態頁面...
cd /d "%APP_ROOT%\frontend"
call npm install
if errorlevel 1 (
  echo [ERROR] 前端 npm install 失敗，請確認已安裝 Node.js 18+。
  pause
  exit /b 1
)
call npm run build
if errorlevel 1 (
  echo [ERROR] 前端建置失敗。
  pause
  exit /b 1
)

echo.
echo [3/3] 安裝完成！
if not exist "%APP_ROOT%\data\ledger.db" (
  echo 提示：若想先瀏覽範例帳本，可執行 scripts\載入範例資料庫.bat
)
echo 接著雙擊 scripts\啟動記帳系統.bat 即可開啟系統！
pause
