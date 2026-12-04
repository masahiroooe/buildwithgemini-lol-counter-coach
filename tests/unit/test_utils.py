"""共通ユーティリティ（app/utils.py）の単体テスト。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.utils import is_expired, mask_secret, read_json_file, to_json_str, write_json_file


def test_is_expired_handles_valid_expired_and_invalid_timestamps() -> None:
    now = datetime.now(UTC)
    recent = (now - timedelta(hours=1)).isoformat()
    old = (now - timedelta(hours=24)).isoformat()

    assert is_expired(recent, timedelta(hours=12)) is False
    assert is_expired(old, timedelta(hours=12)) is True
    assert is_expired(None, timedelta(hours=12)) is True
    assert is_expired("not-a-date", timedelta(hours=12)) is True


def test_json_file_roundtrip_and_corrupted_fallback(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "sample.json"
    assert read_json_file(target, default={"empty": True}) == {"empty": True}

    payload = {"name": "ヤスオ", "counters": ["Vex", "Malphite"]}
    write_json_file(target, payload, indent=2)
    assert read_json_file(target) == payload
    assert "ヤスオ" in to_json_str(payload)

    # 破損JSONファイルでも例外を出さずデフォルトを返す
    target.write_text("{broken json", encoding="utf-8")
    assert read_json_file(target, default={}) == {}


def test_mask_secret_masks_various_lengths() -> None:
    assert mask_secret(None) == ""
    assert mask_secret("   ") == ""
    assert mask_secret("123456") == "12••••"
    assert mask_secret("demo-token-1234567890") == "demo••••••7890"
