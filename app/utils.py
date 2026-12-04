"""バックエンド全体で共有する軽量ユーティリティ（日時・期限判定・JSON読み書き・マスク）。"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    """現在UTC時刻をISO8601文字列で返す。"""
    return datetime.now(UTC).isoformat()


def utc_today_prefix() -> str:
    """UTC基準の当日日付プレフィックス（YYYY-MM-DD）を返す。"""
    return datetime.now(UTC).strftime("%Y-%m-%d")


def is_expired(iso_timestamp: str | None, ttl: timedelta) -> bool:
    """ISO8601タイムスタンプが指定TTLを超過しているか判定する。"""
    if not iso_timestamp:
        return True
    try:
        recorded = datetime.fromisoformat(iso_timestamp)
        return datetime.now(UTC) - recorded >= ttl
    except ValueError:
        return True


def to_json_str(data: Any, *, indent: int | None = None) -> str:
    """日本語をエスケープせずにJSON文字列へシリアライズする。"""
    return json.dumps(data, ensure_ascii=False, indent=indent)


def read_json_file(path: Path, default: Any = None) -> Any:
    """JSONファイルを安全に読み込む。存在しない・破損時は default を返す。"""
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json_file(path: Path, data: Any, *, indent: int | None = None) -> None:
    """親ディレクトリを自動作成してJSONファイルをUTF-8で保存する。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(to_json_str(data, indent=indent), encoding="utf-8")


def mask_secret(raw_value: str | None) -> str:
    """APIキー等の秘密文字列を画面表示用に安全にマスクする（例: demo••••••1111）。"""
    val = (raw_value or "").strip()
    if not val:
        return ""
    if len(val) <= 8:
        return val[:2] + "•" * max(2, len(val) - 2)
    return f"{val[:4]}••••••{val[-4:]}"
