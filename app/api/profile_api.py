"""Profile & Settings サービス API（単体起動可: python -m app.api.profile_api）。"""

from __future__ import annotations

import os

from fastapi import APIRouter, FastAPI

from app.api import install_error_handlers
from app.config import AppConfig, load_config
from app.data.champion_resolver import ChampionResolver
from app.data.ddragon import DataDragonClient
from app.data.store import LocalStore
from app.models import (
    ApiKeyCreateRequest,
    ApiKeyListResponse,
    ApiKeyModeRequest,
    OpponentPresetRequest,
    TokenStatusResponse,
    TokenUsageSummary,
    UserProfile,
    UserProfileUpdate,
)
from app.services.profile_service import ProfileService

PROFILE_ROUTES: list[tuple[str, list[str]]] = [
    ("/api/profile", ["GET", "PUT"]),
    ("/api/profile/opponents/presets", ["POST"]),
    ("/api/usage", ["GET"]),
    ("/api/settings/status", ["GET"]),
    ("/api/tokens", ["GET", "POST"]),
    ("/api/tokens/mode", ["POST"]),
    ("/api/tokens/{key_id}/activate", ["POST"]),
    ("/api/tokens/{key_id}", ["DELETE"]),
    ("/api/cache/purge", ["POST"]),
    ("/api/cache", ["DELETE"]),
]


def build_profile_router(service: ProfileService) -> APIRouter:
    router = APIRouter(tags=["profile"])

    @router.get("/api/profile", response_model=UserProfile)
    def get_profile() -> UserProfile:
        return service.get_profile()

    @router.put("/api/profile", response_model=UserProfile)
    def update_profile(payload: UserProfileUpdate) -> UserProfile:
        return service.update_profile(payload)

    @router.post("/api/profile/opponents/presets", response_model=UserProfile)
    def apply_opponent_presets(payload: OpponentPresetRequest) -> UserProfile:
        return service.apply_opponent_presets(payload)

    @router.get("/api/usage", response_model=TokenUsageSummary)
    def get_usage() -> TokenUsageSummary:
        return service.get_usage()

    @router.get("/api/settings/status", response_model=TokenStatusResponse)
    def get_settings_status() -> TokenStatusResponse:
        return service.get_settings_status()

    @router.get("/api/tokens", response_model=ApiKeyListResponse)
    def list_tokens() -> ApiKeyListResponse:
        return service.list_tokens()

    @router.post("/api/tokens", response_model=ApiKeyListResponse)
    def add_token(payload: ApiKeyCreateRequest) -> ApiKeyListResponse:
        return service.add_token(payload)

    @router.post("/api/tokens/{key_id}/activate", response_model=ApiKeyListResponse)
    def activate_token(key_id: str) -> ApiKeyListResponse:
        return service.activate_token(key_id)

    @router.post("/api/tokens/mode", response_model=ApiKeyListResponse)
    def set_token_mode(payload: ApiKeyModeRequest) -> ApiKeyListResponse:
        return service.set_token_mode(payload)

    @router.delete("/api/tokens/{key_id}", response_model=ApiKeyListResponse)
    def delete_token(key_id: str) -> ApiKeyListResponse:
        return service.delete_token(key_id)

    @router.post("/api/cache/purge")
    def purge_cache() -> dict[str, int]:
        return service.purge_cache()

    @router.delete("/api/cache")
    def clear_cache() -> dict[str, int]:
        return service.clear_cache()

    return router


def create_profile_app(
    *,
    config: AppConfig | None = None,
    store: LocalStore | None = None,
    resolver: ChampionResolver | None = None,
) -> FastAPI:
    cfg = config or load_config()
    st = store or LocalStore(db_path=cfg.db_path, ai_cache_ttl_days=cfg.ai_cache_ttl_days)
    res = resolver or DataDragonClient(cache_dir=cfg.ddragon_cache_dir).resolver
    svc = ProfileService(config=cfg, store=st, resolver=res)

    app = FastAPI(title="LoL Counter Coach - Profile Service", version="0.3.0")
    install_error_handlers(app)
    app.include_router(build_profile_router(svc))
    return app


if __name__ == "__main__":
    import uvicorn

    cfg = load_config()
    port = int(os.environ.get("PROFILE_SERVICE_PORT", "8082"))
    uvicorn.run(create_profile_app(config=cfg), host=cfg.host, port=port)
