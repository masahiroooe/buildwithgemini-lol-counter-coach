#!/usr/bin/env bash
# Finder からダブルクリックで LoL Counter Coach を起動し、自動でブラウザを開きます
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
"${ROOT_DIR}/scripts/coach_ctl.sh" start
