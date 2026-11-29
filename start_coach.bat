@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

set "HOST=127.0.0.1"
set "PORT=8080"
set "URL=http://%HOST%:%PORT%"
set "DATA_DIR=%~dp0data"

if not exist "%DATA_DIR%" mkdir "%DATA_DIR%"

REM すでに起動中ならブラウザだけ開く
powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 '%URL%/api/health' | Out-Null; exit 0 } catch { exit 1 }"
if %errorlevel%==0 (
  echo すでに起動中です。ブラウザを開きます...
  start "" "%URL%"
  exit /b 0
)

REM 初回セットアップが必要か確認
set "NEED_SETUP=0"
if not exist ".venv\Scripts\python.exe" (
  set "NEED_SETUP=1"
) else (
  ".venv\Scripts\python.exe" -c "import fastapi, uvicorn, google.genai, pydantic, dotenv" >nul 2>&1
  if errorlevel 1 set "NEED_SETUP=1"
)

if "%NEED_SETUP%"=="1" (
  echo ============================================================
  echo 初回セットアップを自動で実行します（通常 1〜2 分かかります）
  echo 終わると自動でブラウザが開きますので、そのままお待ちください...
  echo ============================================================
  set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"
  where uv >nul 2>&1
  if errorlevel 1 (
    echo 必要なツール ^(uv^) を自動インストールしています...
    powershell -ExecutionPolicy ByPass -NoProfile -Command "irm https://astral.sh/uv/install.ps1 | iex"
    set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"
  )
  where uv >nul 2>&1
  if errorlevel 1 (
    echo エラー: uv のインストールに失敗しました。ネットワーク接続を確認してください。
    pause
    exit /b 1
  )
  echo Python 環境と必要なライブラリを自動準備しています...
  uv sync --no-dev
  if errorlevel 1 (
    echo エラー: セットアップに失敗しました。
    pause
    exit /b 1
  )
)

echo LoL Counter Coach を起動しています...
start "" /B ".venv\Scripts\pythonw.exe" -m app.server > "%DATA_DIR%\server.log" 2>&1
if errorlevel 1 (
  start "" /B ".venv\Scripts\python.exe" -m app.server > "%DATA_DIR%\server.log" 2>&1
)

for /L %%i in (1,1,30) do (
  powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 1 '%URL%/api/health' | Out-Null; exit 0 } catch { exit 1 }"
  if !errorlevel!==0 (
    echo 起動しました！ブラウザを開きます ^(%URL%^)
    start "" "%URL%"
    exit /b 0
  )
  timeout /t 1 /nobreak >nul
)

echo 起動確認がタイムアウトしました。data\server.log を確認してください。
pause
exit /b 1
