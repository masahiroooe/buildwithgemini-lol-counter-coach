#!/usr/bin/env bash
# LoL Counter Coach ローカルサーバー制御スクリプト（初回自動セットアップ付き）
# Usage: coach_ctl.sh {start|stop|status|toggle|setup}
set -euo pipefail

export PATH="${HOME}/.local/bin:${HOME}/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:${PATH}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
DATA_DIR="${LOL_COACH_DATA_DIR:-${ROOT_DIR}/data}"
PID_FILE="${DATA_DIR}/server.pid"
LOG_FILE="${DATA_DIR}/server.log"

# .env から HOST / PORT を読み込み（任意）
HOST="127.0.0.1"
PORT="8080"
if [[ -f "${ROOT_DIR}/.env" ]]; then
  env_host="$(grep -E '^HOST=' "${ROOT_DIR}/.env" | tail -n 1 | cut -d '=' -f2- | tr -d '"\r ' || true)"
  env_port="$(grep -E '^PORT=' "${ROOT_DIR}/.env" | tail -n 1 | cut -d '=' -f2- | tr -d '"\r ' || true)"
  [[ -n "${env_host}" ]] && HOST="${env_host}"
  [[ -n "${env_port}" ]] && PORT="${env_port}"
fi

URL="http://${HOST}:${PORT}"
HEALTH_URL="${URL}/api/health"

notify() {
  local msg="$1"
  echo "${msg}"
  if command -v osascript >/dev/null 2>&1; then
    osascript -e "display notification \"${msg}\" with title \"LoL Counter Coach\"" >/dev/null 2>&1 || true
  fi
}

is_healthy() {
  curl -fsS --max-time 1 "${HEALTH_URL}" >/dev/null 2>&1
}

is_pid_running() {
  [[ -f "${PID_FILE}" ]] || return 1
  local pid
  pid="$(cat "${PID_FILE}" 2>/dev/null || true)"
  [[ -n "${pid}" ]] && kill -0 "${pid}" >/dev/null 2>&1
}

open_browser() {
  if command -v open >/dev/null 2>&1; then
    open "${URL}" >/dev/null 2>&1 || true
  elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "${URL}" >/dev/null 2>&1 || true
  fi
}

is_env_ready() {
  [[ -x "${ROOT_DIR}/.venv/bin/python" ]] || return 1
  "${ROOT_DIR}/.venv/bin/python" -c "import fastapi, uvicorn, google.genai, pydantic, dotenv" >/dev/null 2>&1
}

ensure_setup() {
  if is_env_ready; then
    return 0
  fi

  echo "============================================================"
  echo "初回セットアップを自動で実行します（通常 1〜2 分ほどかかります）"
  echo "終わると自動でブラウザが開きますので、そのままお待ちください..."
  echo "============================================================"

  if ! command -v uv >/dev/null 2>&1; then
    echo "▶ 必要なツール (uv) を自動インストールしています..."
    if ! command -v curl >/dev/null 2>&1; then
      notify "エラー: curl が見つかりません。インターネット接続を確認してください。"
      return 1
    fi
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="${HOME}/.local/bin:${HOME}/.cargo/bin:${PATH}"
  fi

  if ! command -v uv >/dev/null 2>&1; then
    notify "エラー: uv のインストールに失敗しました。ネットワーク環境を確認してください。"
    return 1
  fi

  echo "▶ Python 環境と必要なライブラリを自動準備しています..."
  cd "${ROOT_DIR}"
  uv sync --no-dev
  echo "✅ 初回セットアップが完了しました！"
}

cmd_start() {
  mkdir -p "${DATA_DIR}"

  if is_healthy; then
    notify "すでに起動中です。ブラウザを開きます (${URL})"
    open_browser
    return 0
  fi

  ensure_setup

  cd "${ROOT_DIR}"
  nohup "${ROOT_DIR}/.venv/bin/python" -m app.server >"${LOG_FILE}" 2>&1 </dev/null &
  local launched_pid=$!
  echo "${launched_pid}" > "${PID_FILE}"

  # 起動完了まで最大15秒待機
  for _ in $(seq 1 30); do
    if is_healthy; then
      notify "起動しました！ブラウザを開きます (${URL})"
      open_browser
      return 0
    fi
    if ! kill -0 "${launched_pid}" >/dev/null 2>&1; then
      notify "起動に失敗しました。ログを確認してください: ${LOG_FILE}"
      tail -n 20 "${LOG_FILE}" || true
      return 1
    fi
    sleep 0.5
  done

  notify "起動確認がタイムアウトしました。ログ: ${LOG_FILE}"
  return 1
}

cmd_stop() {
  local stopped=false

  if is_healthy; then
    curl -fsS --max-time 2 -X POST "${URL}/api/server/shutdown" >/dev/null 2>&1 || true
    stopped=true
    for _ in $(seq 1 16); do
      if ! is_healthy; then
        break
      fi
      sleep 0.25
    done
  fi

  if is_pid_running; then
    local pid
    pid="$(cat "${PID_FILE}")"
    kill "${pid}" >/dev/null 2>&1 || true
    stopped=true
    for _ in $(seq 1 12); do
      if ! kill -0 "${pid}" >/dev/null 2>&1; then
        break
      fi
      sleep 0.25
    done
    if kill -0 "${pid}" >/dev/null 2>&1; then
      kill -9 "${pid}" >/dev/null 2>&1 || true
    fi
  fi

  rm -f "${PID_FILE}"

  # PIDファイルがない場合でもポート上で動く本アプリを安全に検出して停止
  if command -v lsof >/dev/null 2>&1; then
    local listen_pids
    listen_pids="$(lsof -tiTCP:"${PORT}" -sTCP:LISTEN 2>/dev/null || true)"
    for lpid in ${listen_pids}; do
      local cmdline
      cmdline="$(ps -p "${lpid}" -o command= 2>/dev/null || true)"
      if [[ "${cmdline}" == *"app.server"* ]]; then
        kill "${lpid}" >/dev/null 2>&1 || true
        stopped=true
      fi
    done
  fi

  if [[ "${stopped}" == "true" ]]; then
    notify "サーバーを停止しました。"
  else
    notify "サーバーはすでに停止しています。"
  fi
}

cmd_status() {
  if is_healthy; then
    local pid="unknown"
    [[ -f "${PID_FILE}" ]] && pid="$(cat "${PID_FILE}")"
    echo "RUNNING (PID=${pid}, URL=${URL})"
  else
    echo "STOPPED (${URL})"
    return 1
  fi
}

cmd_toggle() {
  if is_healthy || is_pid_running; then
    cmd_stop
  else
    cmd_start
  fi
}

ACTION="${1:-status}"
case "${ACTION}" in
  setup)  ensure_setup ;;
  start)  cmd_start ;;
  stop)   cmd_stop ;;
  status) cmd_status ;;
  toggle) cmd_toggle ;;
  *)
    echo "Usage: $0 {setup|start|stop|status|toggle}"
    exit 1
    ;;
esac
