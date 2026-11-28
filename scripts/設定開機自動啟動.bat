@echo off
chcp 65001 >nul
set "TARGET=%~dp0啟動記帳系統.bat"
set "SHORTCUT=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\個人本地記帳系統.lnk"
powershell -NoProfile -Command "$s=(New-Object -COM WScript.Shell).CreateShortcut('%SHORTCUT%'); $s.TargetPath='%TARGET%'; $s.WorkingDirectory='%~dp0'; $s.Save()"
echo [OK] 已建立開機自動啟動捷徑：%SHORTCUT%
pause
