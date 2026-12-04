"""ローカル実行向けのアプリケーション設定を一元管理するモジュール。"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

ROLES: tuple[str, ...] = ("TOP", "JG", "MID", "BOT", "SUP")
DEFAULT_FALLBACK_PATCH = "16.19.1"


@dataclass(frozen=True)
class AppConfig:
    """アプリケーション設定。環境変数またはテスト用引数で上書き可能。"""

    base_dir: Path = BASE_DIR
    data_dir: Path = Path(os.environ.get("LOL_COACH_DATA_DIR", str(BASE_DIR / "data")))
    frontend_static_dir: Path = BASE_DIR / "frontend" / "static"
    gemini_model: str = os.environ.get("GEMINI_MODEL", "gemini-3-flash-preview")
    patch_check_ttl_hours: int = int(os.environ.get("PATCH_CHECK_TTL_HOURS", "12"))
    ai_cache_ttl_days: int = int(os.environ.get("AI_CACHE_TTL_DAYS", "14"))
    ddragon_timeout_sec: float = float(os.environ.get("DDRAGON_TIMEOUT_SEC", "6.0"))
    host: str = os.environ.get("HOST", "127.0.0.1")
    port: int = int(os.environ.get("PORT", "8080"))
    # 分離起動モード用（未設定なら同一プロセス内で直接呼び出し）
    catalog_service_url: str | None = os.environ.get("CATALOG_SERVICE_URL") or None
    profile_service_url: str | None = os.environ.get("PROFILE_SERVICE_URL") or None
    draft_service_url: str | None = os.environ.get("DRAFT_SERVICE_URL") or None
    coach_service_url: str | None = os.environ.get("COACH_SERVICE_URL") or None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "lol_coach.db"

    @property
    def ddragon_cache_dir(self) -> Path:
        return self.data_dir / "ddragon_cache"

    @property
    def gemini_api_key(self) -> str | None:
        return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")


def load_config() -> AppConfig:
    """現在の環境変数から AppConfig を生成する。"""
    return AppConfig(
        data_dir=Path(os.environ.get("LOL_COACH_DATA_DIR", str(BASE_DIR / "data"))),
        gemini_model=os.environ.get("GEMINI_MODEL", "gemini-3-flash-preview"),
        patch_check_ttl_hours=int(os.environ.get("PATCH_CHECK_TTL_HOURS", "12")),
        ai_cache_ttl_days=int(os.environ.get("AI_CACHE_TTL_DAYS", "14")),
        ddragon_timeout_sec=float(os.environ.get("DDRAGON_TIMEOUT_SEC", "6.0")),
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8080")),
        catalog_service_url=os.environ.get("CATALOG_SERVICE_URL") or None,
        profile_service_url=os.environ.get("PROFILE_SERVICE_URL") or None,
        draft_service_url=os.environ.get("DRAFT_SERVICE_URL") or None,
        coach_service_url=os.environ.get("COACH_SERVICE_URL") or None,
    )
