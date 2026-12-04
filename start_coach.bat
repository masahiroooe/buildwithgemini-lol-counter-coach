@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\coach_ctl.ps1" start
if errorlevel 1 (
  echo.
  pause
  exit /b 1
)
