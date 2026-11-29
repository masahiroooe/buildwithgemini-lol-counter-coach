@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "URL=http://127.0.0.1:8080"
set "PID_FILE=%~dp0data\server.pid"

powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 -Method Post '%URL%/api/server/shutdown' | Out-Null } catch {}"

if exist "%PID_FILE%" (
  set /p SERVER_PID=<"%PID_FILE%"
  if not "%SERVER_PID%"=="" (
    taskkill /PID %SERVER_PID% /F >nul 2>&1
  )
  del /Q "%PID_FILE%" >nul 2>&1
)

echo LoL Counter Coach サーバーを停止しました。
timeout /t 2 /nobreak >nul
