@echo off
chcp 65001 >nul
setlocal

set "LEDGER_ROOT=%~dp0.."
set "LEDGER_PID_FILE=%~dp0..\data\server.pid"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$root = [System.IO.Path]::GetFullPath($env:LEDGER_ROOT);" ^
  "$pidFile = $env:LEDGER_PID_FILE;" ^
  "$targets = @();" ^
  "if (Test-Path $pidFile) {" ^
  "  $rawPid = (Get-Content -Path $pidFile -ErrorAction SilentlyContinue | Select-Object -First 1).Trim();" ^
  "  if ($rawPid -match '^\d+$') {" ^
  "    $proc = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $rawPid) -ErrorAction SilentlyContinue;" ^
  "    if ($proc -and $proc.CommandLine -match 'run_server\.py') {" ^
  "      $targets += [int]$rawPid;" ^
  "    } elseif (-not $proc) {" ^
  "      $gp = Get-Process -Id ([int]$rawPid) -ErrorAction SilentlyContinue;" ^
  "      if ($gp -and ($gp.ProcessName -eq 'pythonw' -or $gp.ProcessName -eq 'python')) { $targets += [int]$rawPid }" ^
  "    }" ^
  "  }" ^
  "}" ^
  "$byCmd = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { ($_.Name -eq 'pythonw.exe' -or $_.Name -eq 'python.exe') -and $_.CommandLine -match 'run_server\.py' -and ($_.ExecutablePath -like ($root + '*') -or $_.CommandLine -like ('*' + $root + '*')) };" ^
  "foreach ($p in $byCmd) { $targets += [int]$p.ProcessId }" ^
  "$targets = $targets | Select-Object -Unique;" ^
  "if ($targets.Count -eq 0) {" ^
  "  Write-Host '[INFO] 目前沒有正在背景執行的記帳系統服務。';" ^
  "} else {" ^
  "  foreach ($procId in $targets) {" ^
  "    Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue;" ^
  "    Write-Host ('[OK] 已停止背景記帳系統服務 (PID: ' + $procId + ')');" ^
  "  }" ^
  "}" ^
  "if (Test-Path $pidFile) { Remove-Item -Path $pidFile -Force -ErrorAction SilentlyContinue }"

echo.
pause
