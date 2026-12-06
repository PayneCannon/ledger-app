@echo off
chcp 65001 >nul
setlocal
set "APP_ROOT=%~dp0.."

echo ========================================
echo   個人本地記帳與資產視覺化系統
echo   首次環境安裝（約需 1~3 分鐘）
echo ========================================
echo.

if not exist "%APP_ROOT%\backend\requirements.txt" (
  echo [ERROR] 找不到 backend\requirements.txt！
  echo 請確認您已將 GitHub 下載的 ZIP 壓縮檔「完整解壓縮」後，再執行 scripts\首次環境安裝.bat。
  pause
  exit /b 1
)

echo [1/3] 建立 Python 虛擬環境並安裝後端依賴...
cd /d "%APP_ROOT%\backend"

set "PY_CMD="
if not exist ".venv\Scripts\python.exe" (
  where python >nul 2>&1
  if not errorlevel 1 (
    python --version >nul 2>&1
    if not errorlevel 1 set "PY_CMD=python"
  )
)
if not exist ".venv\Scripts\python.exe" if not defined PY_CMD (
  where py >nul 2>&1
  if not errorlevel 1 (
    py -3 --version >nul 2>&1
    if not errorlevel 1 set "PY_CMD=py -3"
  )
)
if not exist ".venv\Scripts\python.exe" if not defined PY_CMD (
  for %%V in (Python314 Python313 Python312 Python311 Python310) do (
    if not defined PY_CMD if exist "%LOCALAPPDATA%\Programs\Python\%%V\python.exe" (
      set "PY_CMD=%LOCALAPPDATA%\Programs\Python\%%V\python.exe"
    )
  )
)

if not exist ".venv\Scripts\python.exe" (
  if not defined PY_CMD (
    echo [ERROR] 找不到 Python，請確認已安裝 Python 3.10+ 並勾選「Add python.exe to PATH」。
    pause
    exit /b 1
  )
  echo 正在使用 %PY_CMD% 建立虛擬環境...
  if "%PY_CMD%"=="python" (
    python -m venv .venv
  ) else if "%PY_CMD%"=="py -3" (
    py -3 -m venv .venv
  ) else (
    "%PY_CMD%" -m venv .venv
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
where npm >nul 2>&1
if errorlevel 1 (
  echo [ERROR] 找不到 npm，請先安裝 Node.js 18+（https://nodejs.org/）並重新開啟此腳本。
  pause
  exit /b 1
)
cd /d "%APP_ROOT%\frontend"
call npm install
if errorlevel 1 (
  echo [ERROR] 前端 npm install 失敗，請確認網路連線與 Node.js 18+ 環境。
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
