@echo off
setlocal
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\coach_ctl.ps1" stop
timeout /t 2 /nobreak >nul
