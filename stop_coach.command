#!/usr/bin/env bash
# Finder からダブルクリックで LoL Counter Coach サーバーを停止します
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
"${ROOT_DIR}/scripts/coach_ctl.sh" stop
