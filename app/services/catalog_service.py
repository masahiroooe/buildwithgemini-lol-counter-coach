"""チャンピオンカタログ・Data Dragonキャッシュ・パッチ確認サービス。"""

from __future__ import annotations

from app.config import AppConfig
from app.data.ddragon import DataDragonClient
from app.data.store import LocalStore
from app.models import PatchCheckResponse


class CatalogService:
    """全チャンピオン一覧・パッチ確認・名前解決を担う独立サービス。"""

    def __init__(
        self,
        *,
        config: AppConfig,
        ddragon: DataDragonClient,
        store: LocalStore,
    ) -> None:
        self.config = config
        self.ddragon = ddragon
        self.store = store

    def list_champions_payload(self) -> dict:
        champions = self.ddragon.list_champions()
        registered_ids = {m.champion_id for m in self.store.list_matchups()}
        active_key, _, _, _ = self.store.resolve_active_api_key(
            env_key=self.config.gemini_api_key
        )
        return {
            "latest_patch": self.ddragon.latest_patch,
            "previous_patch": self.ddragon.previous_patch,
            "last_checked_at": self.ddragon.last_checked_at,
            "ai_configured": bool(active_key),
            "registered_matchup_ids": sorted(registered_ids),
            "champions": [c.model_dump() for c in champions],
        }

    def check_patch(self) -> PatchCheckResponse:
        return self.ddragon.check_patch(force=True)
