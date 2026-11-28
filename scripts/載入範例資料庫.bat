@echo off
chcp 65001 >nul
set "APP_ROOT=%~dp0.."
set "DEMO_DB=%APP_ROOT%\examples\demo_ledger.db"
set "TARGET_DB=%APP_ROOT%\data\ledger.db"

if not exist "%DEMO_DB%" (
  echo [ERROR] 找不到範例資料庫：%DEMO_DB%
  echo 請先執行 backend\seed_demo.py 重新產生範例資料庫。
  pause
  exit /b 1
)

if not exist "%APP_ROOT%\data" mkdir "%APP_ROOT%\data"

if exist "%TARGET_DB%" (
  echo ============================================================
  echo   [安全警告] 偵測到本機已存在真實帳本：data\ledger.db
  echo   為避免覆蓋您的個人帳務資料，腳本已中止！
  echo   若確定要切換為範例資料庫，請先手動備份並移走 data\ledger.db
  echo ============================================================
  pause
  exit /b 1
)

copy "%DEMO_DB%" "%TARGET_DB%" >nul
echo [OK] 已成功載入範例資料庫至 data\ledger.db！
echo 現在可以雙擊「啟動記帳系統.bat」體驗所有功能。
pause
