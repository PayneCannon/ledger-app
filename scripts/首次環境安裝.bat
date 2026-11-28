@echo off
chcp 65001 >nul
set "APP_ROOT=%~dp0.."

echo [1/3] 建立 Python 虛擬環境並安裝後端依賴...
cd /d "%APP_ROOT%\backend"
if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv
)
".venv\Scripts\pip.exe" install -r requirements.txt
if errorlevel 1 (
  echo [ERROR] 後端依賴安裝失敗，請確認已安裝 Python 3.10+
  pause
  exit /b 1
)

echo.
echo [2/3] 安裝前端依賴並建置靜態頁面...
cd /d "%APP_ROOT%\frontend"
call npm install
if errorlevel 1 (
  echo [ERROR] 前端 npm install 失敗，請確認已安裝 Node.js 18+
  pause
  exit /b 1
)
call npm run build
if errorlevel 1 (
  echo [ERROR] 前端建置失敗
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
