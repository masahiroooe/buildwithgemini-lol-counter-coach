#!/usr/bin/env bash
# Finder からダブルクリックで起動・停止を切り替えます（起動中なら停止、停止中なら起動）
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
"${ROOT_DIR}/scripts/coach_ctl.sh" toggle
