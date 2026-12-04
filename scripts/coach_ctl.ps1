# LoL Counter Coach Windows ローカルサーバー制御スクリプト（初回自動セットアップ付き）
# Usage: coach_ctl.ps1 [start|stop|status|toggle|setup]
param(
    [ValidateSet("start", "stop", "status", "toggle", "setup")]
    [string]$Action = "start"
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent $ScriptDir
$DataDir = if ($env:LOL_COACH_DATA_DIR) { $env:LOL_COACH_DATA_DIR } else { Join-Path $RootDir "data" }
$PidFile = Join-Path $DataDir "server.pid"
$LogOut = Join-Path $DataDir "server.log"
$LogErr = Join-Path $DataDir "server.err.log"

# .env から HOST / PORT を読み込み（任意）
$HostAddr = "127.0.0.1"
$Port = "8080"
$EnvFile = Join-Path $RootDir ".env"
if (Test-Path $EnvFile) {
    foreach ($line in Get-Content -Path $EnvFile -Encoding UTF8) {
        if ($line -match '^\s*HOST\s*=\s*"?([^"\r\n#]+)"?') {
            $HostAddr = $Matches[1].Trim()
        }
        elseif ($line -match '^\s*PORT\s*=\s*"?([^"\r\n#]+)"?') {
            $Port = $Matches[1].Trim()
        }
    }
}

$Url = "http://${HostAddr}:${Port}"
$HealthUrl = "${Url}/api/health"
$VenvPython = Join-Path $RootDir ".venv\Scripts\python.exe"

function Refresh-UvPath {
    $candidates = @(
        (Join-Path $env:USERPROFILE ".local\bin"),
        (Join-Path $env:USERPROFILE ".cargo\bin"),
        (Join-Path $env:LOCALAPPDATA "uv\bin")
    )
    foreach ($p in $candidates) {
        if ((Test-Path $p) -and ($env:PATH -notlike "*$p*")) {
            $env:PATH = "$p;$env:PATH"
        }
    }
}

function Test-ServerHealthy {
    try {
        $resp = Invoke-WebRequest -Uri $HealthUrl -UseBasicParsing -TimeoutSec 1
        return ($resp.StatusCode -eq 200)
    }
    catch {
        return $false
    }
}

function Get-RunningPid {
    if (-not (Test-Path $PidFile)) {
        return $null
    }
    try {
        $pidText = (Get-Content -Path $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
        if ($pidText -and ($pidText.Trim() -match '^\d+$')) {
            $pidNum = [int]$pidText.Trim()
            $proc = Get-Process -Id $pidNum -ErrorAction SilentlyContinue
            if ($proc) {
                return $pidNum
            }
        }
    }
    catch {}
    return $null
}

function Test-EnvReady {
    if (-not (Test-Path $VenvPython)) {
        return $false
    }
    try {
        & $VenvPython -c "import fastapi, uvicorn, google.genai, pydantic, dotenv" *> $null
        return ($LASTEXITCODE -eq 0)
    }
    catch {
        return $false
    }
}

function Invoke-EnsureSetup {
    if (Test-EnvReady) {
        return
    }

    Write-Host "============================================================"
    Write-Host "初回セットアップを自動で実行します（通常 1〜2 分ほどかかります）"
    Write-Host "終わると自動でブラウザが開きますので、そのままお待ちください..."
    Write-Host "============================================================"

    Refresh-UvPath
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host "▶ 必要なツール (uv) を自動インストールしています..."
        Invoke-RestMethod -Uri "https://astral.sh/uv/install.ps1" | Invoke-Expression
        Refresh-UvPath
    }

    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        throw "uv のインストールに失敗しました。インターネット接続を確認してください。"
    }

    Write-Host "▶ Python 環境と必要なライブラリを自動準備しています..."
    Push-Location $RootDir
    try {
        & uv sync --no-dev
        if ($LASTEXITCODE -ne 0) {
            throw "依存ライブラリのインストール (uv sync) に失敗しました。"
        }
    }
    finally {
        Pop-Location
    }
    Write-Host "✅ 初回セットアップが完了しました！"
}

function Invoke-Start {
    if (-not (Test-Path $DataDir)) {
        New-Item -ItemType Directory -Path $DataDir -Force | Out-Null
    }

    if (Test-ServerHealthy) {
        Write-Host "すでに起動中です。ブラウザを開きます ($Url)"
        Start-Process $Url
        return
    }

    Invoke-EnsureSetup

    Write-Host "▶ LoL Counter Coach を起動しています..."
    $proc = Start-Process `
        -FilePath $VenvPython `
        -ArgumentList "-m", "app.server" `
        -WorkingDirectory $RootDir `
        -WindowStyle Hidden `
        -RedirectStandardOutput $LogOut `
        -RedirectStandardError $LogErr `
        -PassThru

    Set-Content -Path $PidFile -Value $proc.Id -Encoding ASCII

    for ($i = 0; $i -lt 30; $i++) {
        if (Test-ServerHealthy) {
            Write-Host "✅ 起動しました！ブラウザを開きます ($Url)"
            Start-Process $Url
            return
        }
        if ($proc.HasExited) {
            Write-Host "❌ サーバー起動に失敗しました。エラーログ:"
            if (Test-Path $LogErr) {
                Get-Content -Path $LogErr -Tail 20
            }
            throw "サーバープロセスが終了しました (終了コード: $($proc.ExitCode))"
        }
        Start-Sleep -Milliseconds 500
    }

    throw "起動確認がタイムアウトしました。ログを確認してください: $LogErr"
}

function Invoke-Stop {
    $stopped = $false

    if (Test-ServerHealthy) {
        try {
            Invoke-WebRequest -Uri "${Url}/api/server/shutdown" -Method Post -UseBasicParsing -TimeoutSec 2 | Out-Null
            $stopped = $true
        }
        catch {}

        for ($i = 0; $i -lt 16; $i++) {
            if (-not (Test-ServerHealthy)) { break }
            Start-Sleep -Milliseconds 250
        }
    }

    $runningPid = Get-RunningPid
    if ($runningPid) {
        try {
            Stop-Process -Id $runningPid -Force -ErrorAction SilentlyContinue
            $stopped = $true
        }
        catch {}
    }

    if (Test-Path $PidFile) {
        Remove-Item -Path $PidFile -Force -ErrorAction SilentlyContinue
    }

    if ($stopped) {
        Write-Host "✅ LoL Counter Coach サーバーを停止しました。"
    }
    else {
        Write-Host "ℹ️ サーバーはすでに停止しています。"
    }
}

function Invoke-Status {
    if (Test-ServerHealthy) {
        $runningPid = Get-RunningPid
        $pidLabel = if ($runningPid) { $runningPid } else { "unknown" }
        Write-Host "RUNNING (PID=${pidLabel}, URL=${Url})"
    }
    else {
        Write-Host "STOPPED (${Url})"
        exit 1
    }
}

try {
    switch ($Action) {
        "setup"  { Invoke-EnsureSetup }
        "start"  { Invoke-Start }
        "stop"   { Invoke-Stop }
        "status" { Invoke-Status }
        "toggle" {
            if ((Test-ServerHealthy) -or (Get-RunningPid)) {
                Invoke-Stop
            }
            else {
                Invoke-Start
            }
        }
    }
}
catch {
    Write-Host ""
    Write-Host "エラー: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
